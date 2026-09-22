/*
  HX711 + TAL220 bring-up test (仕様書 Phase 1)

  TAL220 のみを接続し、生の raw 値とノイズ幅を確認する。
  ここで得た empty_raw / key_raw / ノイズ幅を key_sensor/config.h へ転記する。
  実測していない値をコードへ書かないこと。

  配線（key_sensor と同じ）:
    HX711 VCC -> 5V, GND -> GND, DOUT -> D2, CLK -> D3
    TAL220: Red->E+, Black->E-, Green->A+, White->A-

  Serial コマンド（115200bps）:
    e : 現在の値を「鍵なし」の中央値として記録
    k : 現在の値を「鍵あり」の中央値として記録
    r : 記録値から delta / 推奨閾値 / S/N 判定を表示
    c : ノイズ計測（min/max）をリセット
*/

#include "HX711.h"

const uint8_t HX711_DOUT_PIN = 2;
const uint8_t HX711_SCK_PIN = 3;

const uint32_t SERIAL_BAUD = 115200;
const uint32_t SAMPLE_INTERVAL_MS = 100;     // HX711 10SPS に合わせる
const uint8_t MEDIAN_WINDOW = 5;             // 中央値フィルタのサンプル数
const uint32_t NOT_READY_WARN_MS = 2000;

HX711 scale;

float window[MEDIAN_WINDOW] = {0};
uint8_t window_count = 0;
uint8_t window_index = 0;

uint32_t last_sample_ms = 0;
uint32_t not_ready_since_ms = 0;
bool not_ready_reported = false;

float noise_min = 0;
float noise_max = 0;
bool noise_valid = false;

float empty_raw = 0;
float key_raw = 0;
bool empty_recorded = false;
bool key_recorded = false;

float medianOfWindow() {
  float sorted[MEDIAN_WINDOW];
  for (uint8_t i = 0; i < window_count; i++) {
    sorted[i] = window[i];
  }
  for (uint8_t i = 1; i < window_count; i++) {
    float value = sorted[i];
    int8_t j = i - 1;
    while (j >= 0 && sorted[j] > value) {
      sorted[j + 1] = sorted[j];
      j--;
    }
    sorted[j + 1] = value;
  }
  return sorted[window_count / 2];
}

void pushSample(float value) {
  window[window_index] = value;
  window_index = (window_index + 1) % MEDIAN_WINDOW;
  if (window_count < MEDIAN_WINDOW) {
    window_count++;
  }
}

void resetNoise() {
  noise_valid = false;
  noise_min = 0;
  noise_max = 0;
}

void printReport() {
  Serial.println();
  Serial.println("=== calibration report ===");
  Serial.print("empty_raw = ");
  Serial.println(empty_raw, 1);
  Serial.print("key_raw   = ");
  Serial.println(key_raw, 1);

  if (!empty_recorded || !key_recorded) {
    Serial.println("判定不可: e と k の両方を記録してください");
    return;
  }

  const float delta = fabs(key_raw - empty_raw);
  const float noise = noise_max - noise_min;
  Serial.print("delta     = ");
  Serial.println(delta, 1);
  Serial.print("noise_min = ");
  Serial.println(noise_min, 1);
  Serial.print("noise_max = ");
  Serial.println(noise_max, 1);
  Serial.print("noise幅   = ");
  Serial.println(noise, 1);
  Serial.print("LOADCELL_ON_RATIO  = delta * 0.50 = ");
  Serial.println(delta * 0.50f, 1);
  Serial.print("LOADCELL_OFF_RATIO = delta * 0.30 = ");
  Serial.println(delta * 0.30f, 1);

  if (noise <= 0) {
    Serial.println("S/N 判定: ノイズ幅が 0 です。c でリセットして再計測してください");
  } else if (delta > noise * 5.0f) {
    Serial.println("S/N 判定: OK (delta > ノイズ幅×5)");
  } else {
    Serial.println("S/N 判定: NG (delta <= ノイズ幅×5) ロードセルの取付を見直してください");
  }
  Serial.println("=== end report ===");
  Serial.println();
}

void printHelp() {
  Serial.println("commands: e=鍵なしを記録 / k=鍵ありを記録 / r=レポート / c=ノイズリセット");
}

void setup() {
  Serial.begin(SERIAL_BAUD);
  while (!Serial) {
    ;
  }

  scale.begin(HX711_DOUT_PIN, HX711_SCK_PIN, true, true);

  Serial.println("HX711 bring-up test");
  Serial.println("実測値を key_sensor/config.h へ転記してください（値は自動転記されません）");

  if (!scale.wait_ready_timeout(2000, 10)) {
    Serial.println("WARNING: HX711 が ready になりません。配線 / 電源 / DOUT-CLK を確認してください");
  } else {
    // ライブラリの read_median() が UNO R4 で動作することをここで確認する（約 400ms ブロック）
    Serial.print("ライブラリ read_median(5) = ");
    Serial.println(scale.read_median(MEDIAN_WINDOW), 1);
  }

  printHelp();
}

void loop() {
  if (Serial.available() > 0) {
    switch (Serial.read()) {
      case 'e':
        empty_raw = window_count > 0 ? medianOfWindow() : 0;
        empty_recorded = true;
        Serial.print("empty_raw 記録: ");
        Serial.println(empty_raw, 1);
        break;
      case 'k':
        key_raw = window_count > 0 ? medianOfWindow() : 0;
        key_recorded = true;
        Serial.print("key_raw 記録: ");
        Serial.println(key_raw, 1);
        break;
      case 'r':
        printReport();
        break;
      case 'c':
        resetNoise();
        Serial.println("ノイズ計測をリセットしました");
        break;
      case '\r':
      case '\n':
        break;
      default:
        printHelp();
        break;
    }
  }

  if (millis() - last_sample_ms < SAMPLE_INTERVAL_MS) {
    return;
  }
  last_sample_ms = millis();

  if (!scale.is_ready()) {
    if (not_ready_since_ms == 0) {
      not_ready_since_ms = millis();
    } else if (!not_ready_reported && millis() - not_ready_since_ms > NOT_READY_WARN_MS) {
      not_ready_reported = true;
      Serial.println("WARNING: HX711 未応答（切断 / 配線 / 電源を確認）");
    }
    return;
  }
  not_ready_since_ms = 0;

  const float raw = scale.read();
  pushSample(raw);

  const float median = medianOfWindow();

  if (!noise_valid) {
    noise_min = median;
    noise_max = median;
    noise_valid = true;
  } else {
    if (median < noise_min) {
      noise_min = median;
    }
    if (median > noise_max) {
      noise_max = median;
    }
  }

  Serial.print("raw=");
  Serial.print(raw, 1);
  Serial.print(" median=");
  Serial.print(median, 1);
  Serial.print(" noise=");
  Serial.print(noise_max - noise_min, 1);
  if (empty_recorded) {
    Serial.print(" delta=");
    Serial.print(fabs(median - empty_raw), 1);
  }
  Serial.println();
}
