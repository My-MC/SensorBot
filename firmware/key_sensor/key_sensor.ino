/*
  key_sensor: 鍵の物理的な有無を検出して FastAPI へ送るファームウェア

  構成（仕様書 §18）:
    sensor sampling → state machine → network sender
  Wi-Fi / API が落ちてもセンサー監視は止めない。復旧後は現在の確定状態を
  必ず再送してサーバーと収束させる。

  実装上の注意:
    ArduinoHttpClient は同期 API のため、送信中は数秒ブロックしうる。
    送信契機を「状態変化」「heartbeat」「復旧時 resync」に限定し、
    HTTP レスポンスタイムアウトで上限を設けることで影響を最小化している
    （即時性が不要な対象のため許容。真の非同期化は将来課題）。

  実機確認は firmware/README.md の Phase 1〜4 手順に従うこと。
*/

#include <ArduinoHttpClient.h>
#include <ArduinoJson.h>

#include "HX711.h"
#include "WiFiS3.h"
#include "config.h"

enum KeyState : uint8_t { ST_UNKNOWN, ST_PRESENT, ST_ABSENT, ST_UNCERTAIN };

const char *stateName(KeyState state) {
  switch (state) {
    case ST_PRESENT:
      return "present";
    case ST_ABSENT:
      return "absent";
    case ST_UNCERTAIN:
      return "uncertain";
    default:
      return "unknown";
  }
}

// ---------------------------------------------------------------- センサー
HX711 scale;

float medianWindow[HX711_MEDIAN_SAMPLES] = {0};
uint8_t medianCount = 0;
uint8_t medianIndex = 0;

float lastRaw = 0;
float lastMedian = 0;
float lastDelta = 0;
bool lastLoad = false;
bool lastIrDetected = false;
int lastIrAnalog = 0;
bool loadcellValid = false;
uint32_t loadcellNotReadySinceMs = 0;

uint32_t lastSampleMs = 0;
uint32_t lastSerialMs = 0;

// ---------------------------------------------------------------- 状態機械
KeyState confirmedState = ST_UNKNOWN;
KeyState candidateState = ST_UNKNOWN;
uint32_t candidateSinceMs = 0;
uint32_t disagreementSinceMs = 0;
bool disagreementReported = false;

// ---------------------------------------------------------------- 送信
bool stateChangePending = false;
bool disagreementPending = false;
uint32_t sequence = 0;
uint32_t lastSendMs = 0;
int lastHttpStatus = 0;
String lastApiStatus = "idle";

// ---------------------------------------------------------------- Wi-Fi
const bool netEnabled = SECRETS_AVAILABLE;
bool wifiConnected = false;
bool resyncPending = false;
uint8_t wifiBackoffIndex = 0;
uint32_t nextWifiAttemptMs = 0;
uint8_t sendBackoffIndex = 0;
uint32_t nextSendAttemptMs = 0;

// ---------------------------------------------------------------- ユーティリティ
void pushMedian(float value) {
  medianWindow[medianIndex] = value;
  medianIndex = (medianIndex + 1) % HX711_MEDIAN_SAMPLES;
  if (medianCount < HX711_MEDIAN_SAMPLES) {
    medianCount++;
  }
}

float medianOfWindow() {
  float sorted[HX711_MEDIAN_SAMPLES];
  for (uint8_t i = 0; i < medianCount; i++) {
    sorted[i] = medianWindow[i];
  }
  for (uint8_t i = 1; i < medianCount; i++) {
    const float value = sorted[i];
    int8_t j = i - 1;
    while (j >= 0 && sorted[j] > value) {
      sorted[j + 1] = sorted[j];
      j--;
    }
    sorted[j + 1] = value;
  }
  return sorted[medianCount / 2];
}

uint32_t stableMsFor(KeyState state) {
  switch (state) {
    case ST_PRESENT:
      return PRESENT_STABLE_MS;
    case ST_ABSENT:
      return ABSENT_STABLE_MS;
    default:
      return UNCERTAIN_STABLE_MS;
  }
}

// ---------------------------------------------------------------- sampling
void sampleSensors() {
  lastIrDetected = (digitalRead(IR_DIGITAL_PIN) == IR_ACTIVE_LEVEL);
  lastIrAnalog = analogRead(IR_ANALOG_PIN);

  if (scale.is_ready()) {
    loadcellValid = true;
    loadcellNotReadySinceMs = 0;

    lastRaw = scale.read();
    pushMedian(lastRaw);
    lastMedian = medianOfWindow();
    lastDelta = fabs(lastMedian - LOADCELL_EMPTY_RAW);

    // ON / OFF 別閾値でヒステリシスを作る（仕様書 §7）
    if (!lastLoad && lastDelta >= LOADCELL_ON_THRESHOLD) {
      lastLoad = true;
    } else if (lastLoad && lastDelta <= LOADCELL_OFF_THRESHOLD) {
      lastLoad = false;
    }
    return;
  }

  if (loadcellNotReadySinceMs == 0) {
    loadcellNotReadySinceMs = millis();
  } else if (millis() - loadcellNotReadySinceMs > HX711_READY_TIMEOUT_MS) {
    loadcellValid = false;
  }
}

KeyState candidateFromSensors() {
  if (!loadcellValid) {
    return ST_UNCERTAIN;  // HX711 切断時は判定不能として扱う
  }
  if (lastIrDetected == lastLoad) {
    return lastLoad ? ST_PRESENT : ST_ABSENT;
  }
  return ST_UNCERTAIN;
}

void updateStateMachine() {
  const KeyState candidate = candidateFromSensors();

  if (candidate != candidateState) {
    candidateState = candidate;
    candidateSinceMs = millis();
  }

  // 候補が安定時間継続したときだけ確定状態を変更する（仕様書 §6）
  if (candidate != confirmedState &&
      millis() - candidateSinceMs >= stableMsFor(candidate)) {
    confirmedState = candidate;
    stateChangePending = true;
    Serial.print("[state] confirmed=");
    Serial.println(stateName(confirmedState));
  }

  // 不一致が続く場合は通常の持ち出し/返却として扱わず、診断イベントを
  // 1 エピソードにつき 1 回だけ送る（仕様書 §9）
  if (confirmedState == ST_UNCERTAIN) {
    if (disagreementSinceMs == 0) {
      disagreementSinceMs = millis();
    } else if (!disagreementReported &&
               millis() - disagreementSinceMs >= DISAGREEMENT_REPORT_MS) {
      disagreementReported = true;
      disagreementPending = true;
    }
  } else {
    disagreementSinceMs = 0;
    disagreementReported = false;
  }
}

// ---------------------------------------------------------------- network
void updateWifi() {
  if (WiFi.status() == WL_CONNECTED) {
    if (!wifiConnected) {
      wifiConnected = true;
      wifiBackoffIndex = 0;
      resyncPending = true;
      Serial.println("[net] wifi connected");
    }
    return;
  }

  if (wifiConnected) {
    wifiConnected = false;
    Serial.println("[net] wifi disconnected");
  }

  const uint32_t now = millis();
  if (now < nextWifiAttemptMs) {
    return;
  }

  Serial.println("[net] wifi connect attempt");
  WiFi.begin(SECRET_SSID, SECRET_PASS);
  nextWifiAttemptMs = now + WIFI_BACKOFF_MS[wifiBackoffIndex];
  if (wifiBackoffIndex < WIFI_BACKOFF_STEPS - 1) {
    wifiBackoffIndex++;
  }
}

bool sendEvent(const char *event, KeyState state) {
  String body;
  {
    JsonDocument doc;
    doc["event"] = event;
    doc["state"] = stateName(state);
    doc["sequence"] = sequence;
    doc["uptime_ms"] = millis();

    JsonObject ir = doc["ir"].to<JsonObject>();
    ir["detected"] = lastIrDetected;
    ir["raw"] = lastIrAnalog;

    JsonObject loadcell = doc["loadcell"].to<JsonObject>();
    loadcell["raw"] = (long)lroundf(lastMedian);
    loadcell["delta"] = (long)lroundf(lastDelta);

    doc["rssi_dbm"] = (int)WiFi.RSSI();
    doc["firmware"] = FIRMWARE_VERSION;

    serializeJson(doc, body);
  }

  WiFiClient wifi;
  HttpClient http(wifi, API_HOST, API_PORT);
  http.setHttpResponseTimeout(HTTP_RESPONSE_TIMEOUT_MS);

  if (http.post(API_PATH) != 0) {
    lastHttpStatus = 0;
    lastApiStatus = "connect_failed";
    return false;
  }

  http.sendHeader("X-Device-ID", DEVICE_ID);
  http.sendHeader("X-API-Key", API_KEY);
  http.sendHeader(HTTP_HEADER_CONTENT_TYPE, "application/json");
  http.sendHeader(HTTP_HEADER_CONTENT_LENGTH, body.length());
  http.beginBody();
  http.print(body);
  http.endRequest();

  lastHttpStatus = http.responseStatusCode();
  const String response = http.responseBody();
  http.stop();

  if (lastHttpStatus >= 200 && lastHttpStatus < 300) {
    sequence++;
    lastSendMs = millis();
    lastApiStatus = "ok";
    Serial.print("[net] sent ");
    Serial.print(event);
    Serial.print(" status=");
    Serial.print(lastHttpStatus);
    Serial.print(" sequence=");
    Serial.print(sequence);
    Serial.print(" body=");
    Serial.println(response);
    return true;
  }

  // 401 / 404 / 422 は設定ミス。再送しても成功しないが、オペレータが直すまで
  // backoff 付きで再試行する（診断しやすいよう api_status に残す）
  lastApiStatus = String("http_") + lastHttpStatus;
  Serial.print("[net] send failed status=");
  Serial.print(lastHttpStatus);
  Serial.print(" body=");
  Serial.println(response);
  return false;
}

void backoffNextSend() {
  const uint32_t now = millis();
  nextSendAttemptMs = now + WIFI_BACKOFF_MS[sendBackoffIndex];
  if (sendBackoffIndex < WIFI_BACKOFF_STEPS - 1) {
    sendBackoffIndex++;
  }
}

void serviceNetwork() {
  if (!netEnabled) {
    lastApiStatus = "disabled";
    return;
  }

  updateWifi();

  // 復旧後は現在の確定状態を必ず送信し、Arduino とサーバーを収束させる（§18）
  if (resyncPending && wifiConnected) {
    resyncPending = false;
    stateChangePending = true;
  }

  if (!wifiConnected) {
    return;
  }

  const uint32_t now = millis();
  if (now < nextSendAttemptMs) {
    return;
  }

  if (stateChangePending) {
    if (sendEvent("state_change", confirmedState)) {
      stateChangePending = false;
      sendBackoffIndex = 0;
    } else {
      backoffNextSend();
      return;
    }
  }

  if (disagreementPending) {
    if (sendEvent("sensor_disagreement", confirmedState)) {
      disagreementPending = false;
      sendBackoffIndex = 0;
    } else {
      backoffNextSend();
      return;
    }
  }

  if (millis() - lastSendMs >= HEARTBEAT_INTERVAL_MS) {
    if (sendEvent("heartbeat", confirmedState)) {
      sendBackoffIndex = 0;
    } else {
      backoffNextSend();
    }
  }
}

// ---------------------------------------------------------------- 診断出力
void printCalibrationHelp() {
  Serial.println();
  Serial.println("=== calibration help (実測値を config.h へ転記する) ===");
  Serial.print("LOADCELL_EMPTY_RAW  = ");
  Serial.println(LOADCELL_EMPTY_RAW);
  Serial.print("LOADCELL_KEY_RAW    = ");
  Serial.println(LOADCELL_KEY_RAW);
  Serial.print("LOADCELL_DELTA      = ");
  Serial.println(LOADCELL_DELTA);
  Serial.print("ON  閾値 (");
  Serial.print(LOADCELL_ON_PERCENT);
  Serial.print("%) = ");
  Serial.println(LOADCELL_ON_THRESHOLD, 1);
  Serial.print("OFF 閾値 (");
  Serial.print(LOADCELL_OFF_PERCENT);
  Serial.print("%) = ");
  Serial.println(LOADCELL_OFF_THRESHOLD, 1);
  Serial.print("現在の hx711_raw=");
  Serial.print(lastMedian, 1);
  Serial.print(" hx711_delta=");
  Serial.println(lastDelta, 1);
  if (!LOADCELL_CALIBRATED) {
    Serial.println("未校正です（要実機調整）。hx711_test で empty_raw / key_raw を実測してください。");
  }
  Serial.println("=== end ===");
  Serial.println();
}

void printDiagnostics() {
  Serial.print("wifi_status=");
  Serial.print(wifiConnected ? "connected" : "disconnected");
  Serial.print(" ip_address=");
  Serial.print(wifiConnected ? WiFi.localIP().toString() : String("-"));
  Serial.print(" rssi=");
  if (wifiConnected) {
    Serial.print((int)WiFi.RSSI());
    Serial.print("dBm");
  } else {
    Serial.print("-");
  }
  Serial.print(" ir_digital=");
  Serial.print(lastIrDetected ? "detected" : "clear");
  Serial.print(" ir_analog=");
  Serial.print(lastIrAnalog);
  Serial.print(" hx711_raw=");
  Serial.print(lastMedian, 1);
  Serial.print(" hx711_delta=");
  Serial.print(lastDelta, 1);
  Serial.print(" sensor_state=");
  Serial.print(stateName(confirmedState));
  Serial.print(" api_status=");
  Serial.print(lastApiStatus);
  Serial.print(" sequence=");
  Serial.println(sequence);
}

// ---------------------------------------------------------------- main
void setup() {
  Serial.begin(SERIAL_BAUD);
  // USB シリアル未接続でも起動を止めない（単独運転を想定）
  const uint32_t serialWaitStart = millis();
  while (!Serial && millis() - serialWaitStart < 3000) {
    ;
  }

  pinMode(IR_DIGITAL_PIN, INPUT);
  pinMode(IR_ANALOG_PIN, INPUT);

  Serial.println();
  Serial.print("key_sensor firmware ");
  Serial.println(FIRMWARE_VERSION);
  Serial.print("device_id=");
  Serial.println(DEVICE_ID);

  scale.begin(HX711_DOUT_PIN, HX711_SCK_PIN, HX711_FAST_PROCESSOR, true);

  Serial.print("loadcell: empty_raw=");
  Serial.print(LOADCELL_EMPTY_RAW);
  Serial.print(" key_raw=");
  Serial.print(LOADCELL_KEY_RAW);
  Serial.print(" delta=");
  Serial.print(LOADCELL_DELTA);
  Serial.print(" on=");
  Serial.print(LOADCELL_ON_THRESHOLD, 1);
  Serial.print(" off=");
  Serial.println(LOADCELL_OFF_THRESHOLD, 1);
  if (!LOADCELL_CALIBRATED) {
    Serial.println("WARNING: 荷重閾値は暫定値です（要実機調整）");
  }

  if (!netEnabled) {
    Serial.println(
        "[net] arduino_secrets.h が無いためネットワーク送信を無効化しました"
        "（センサー監視は継続します）");
  } else if (WiFi.status() == WL_NO_MODULE) {
    Serial.println("[net] WiFi モジュールが見つかりません");
  }

  // 初回サンプルを取ってから状態機械を動かす
  sampleSensors();
  updateStateMachine();
  lastSerialMs = millis();
}

void loop() {
  const uint32_t now = millis();

  if (now - lastSampleMs >= SAMPLE_INTERVAL_MS) {
    lastSampleMs = now;
    sampleSensors();
    updateStateMachine();
  }

  serviceNetwork();

  if (Serial.available() > 0) {
    switch (Serial.read()) {
      case 'c':
        printCalibrationHelp();
        break;
      case 's':
        printDiagnostics();
        break;
      case '\r':
      case '\n':
        break;
      default:
        Serial.println("commands: c=校正情報 / s=診断情報");
        break;
    }
  }

  if (now - lastSerialMs >= SERIAL_INTERVAL_MS) {
    lastSerialMs = now;
    printDiagnostics();
  }
}
