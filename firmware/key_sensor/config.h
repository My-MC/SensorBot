/*
  key_sensor 設定（秘密ではない値のみ）

  秘密情報（SSID / パスワード / API キー）は arduino_secrets.h に置く。
  arduino_secrets.h が無い場合でもコンパイルできるようにし、その場合は
  ネットワーク送信を無効化する（受入条件: arduino-cli compile が成功すること）。

  「要実機調整」と書かれた値は未測定である。
  Phase 1（hx711_test）と Phase 2（ir_test）の実測結果で置き換えること。
  実測していない値を実測値として書かないこと。
*/

#pragma once

#if __has_include("arduino_secrets.h")
#include "arduino_secrets.h"
#define SECRETS_AVAILABLE 1
#else
#define SECRETS_AVAILABLE 0
#define SECRET_SSID "CHANGE_ME"
#define SECRET_PASS "CHANGE_ME"
#define API_KEY "CHANGE_ME"
#endif

#define FIRMWARE_VERSION "1.0.0"

// ---- デバイス / 接続先（要実機調整） ----
#define DEVICE_ID "key-new2-01"   // config.json の sensor_api.devices のキーと一致させる
#define API_HOST "192.168.1.100"  // 要実機調整: FastAPI を動かすホストの IP
#define API_PORT 8080
#define API_PATH "/api/v1/sensor-events"

// ---- ピン配線（仕様書 §3） ----
#define HX711_DOUT_PIN 2
#define HX711_SCK_PIN 3
#define IR_DIGITAL_PIN 4
#define IR_ANALOG_PIN A0

// ---- HX711 ----
// UNO R4 WiFi は 48MHz のため fastProcessor を有効にする
// （値が倍/符号がおかしい場合は false を試す）
#define HX711_FAST_PROCESSOR true
#define HX711_MEDIAN_SAMPLES 5       // ノイズ除去に使う中央値サンプル数（3..15）
#define HX711_READY_TIMEOUT_MS 2000  // これを超えて ready にならなければ切断とみなす

// ---- 荷重判定（要実機調整: Phase 1 の実測値で置き換える） ----
#define LOADCELL_CALIBRATED 0  // 実測値を入れたら 1 にする（未校正の警告を消す）

// Phase 1 で測定する「鍵なし」「鍵あり」の中央値（生カウント）。
// 以下は暫定値であり実測値ではない（delta = 10000 相当）。
#define LOADCELL_EMPTY_RAW 0
#define LOADCELL_KEY_RAW -10000

// 閾値は delta に対する割合(%)で指定し、ヒステリシスを作る
#define LOADCELL_ON_PERCENT 50   // ON  閾値 = delta × 50%
#define LOADCELL_OFF_PERCENT 30  // OFF 閾値 = delta × 30%

#define LOADCELL_DELTA                          \
  ((LOADCELL_EMPTY_RAW) > (LOADCELL_KEY_RAW)    \
       ? (LOADCELL_EMPTY_RAW) - (LOADCELL_KEY_RAW) \
       : (LOADCELL_KEY_RAW) - (LOADCELL_EMPTY_RAW))

#define LOADCELL_ON_THRESHOLD \
  ((float)LOADCELL_DELTA * (LOADCELL_ON_PERCENT / 100.0f))
#define LOADCELL_OFF_THRESHOLD \
  ((float)LOADCELL_DELTA * (LOADCELL_OFF_PERCENT / 100.0f))

// ---- 赤外線センサー（要実機調整: Phase 2 で DOUT の極性を決定する） ----
// 既定は「検出時に LOW」の想定。実測して HIGH / LOW を決めること。
#define IR_ACTIVE_LEVEL LOW

// ---- 状態機械（仕様書 §6 / §9） ----
#define PRESENT_STABLE_MS 1000        // 要実機調整（500〜2000ms 程度）
#define ABSENT_STABLE_MS 1000         // 要実機調整
#define UNCERTAIN_STABLE_MS 1000      // 要実機調整
#define DISAGREEMENT_REPORT_MS 10000  // 不一致が継続したら診断イベントを送る

// ---- 通信 ----
#define HEARTBEAT_INTERVAL_MS 60000
#define SAMPLE_INTERVAL_MS 100  // HX711 は 10SPS
#define SERIAL_INTERVAL_MS 1000
#define SERIAL_BAUD 115200
#define HTTP_RESPONSE_TIMEOUT_MS 5000

// WiFi / API 障害時の再接続 backoff（仕様書 §18）
const uint32_t WIFI_BACKOFF_MS[] = {2000, 5000, 10000, 30000};
const uint8_t WIFI_BACKOFF_STEPS =
    sizeof(WIFI_BACKOFF_MS) / sizeof(WIFI_BACKOFF_MS[0]);

// ---- 設定ミスの検出（#if では整数のみ扱えるため % 指定にしている） ----
#if LOADCELL_DELTA <= 0
#error \
    "LOADCELL_EMPTY_RAW と LOADCELL_KEY_RAW が同じ値です。Phase 1 の実測値を設定してください。"
#endif
#if LOADCELL_ON_PERCENT <= 0 || LOADCELL_OFF_PERCENT <= 0
#error "LOADCELL_ON_PERCENT / LOADCELL_OFF_PERCENT は 0 より大きい必要があります。"
#endif
#if LOADCELL_OFF_PERCENT >= LOADCELL_ON_PERCENT
#error \
    "ヒステリシスが不正です。LOADCELL_OFF_PERCENT < LOADCELL_ON_PERCENT としてください。"
#endif
#if !LOADCELL_CALIBRATED
#warning \
    "key_sensor: 荷重閾値は暫定値です。Phase 1 の実測値を config.h に設定してください（要実機調整）。"
#endif
