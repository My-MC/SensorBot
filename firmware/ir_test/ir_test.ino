/*
  Waveshare 赤外線反射センサー bring-up test (仕様書 Phase 2)

  DOUT(D4) と AOUT(A0) を連続表示し、DOUT の論理極性を実機で確定する。
  ここで決めた極性を key_sensor/config.h の IR_ACTIVE_LEVEL へ反映する。

  配線:
    Waveshare VCC -> 5V, GND -> GND, DOUT -> D4, AOUT -> A0

  確認項目（仕様書 §8）:
    鍵なし / 鍵あり / 手を通過させる / 鍵を中途半端に置く / 周囲照明変化

  Serial コマンド（115200bps）:
    c : AOUT の min/max をリセット
    r : 集計（HIGH/LOW カウントと AOUT min/max）を表示
*/

const uint8_t IR_DIGITAL_PIN = 4;
const uint8_t IR_ANALOG_PIN = A0;

const uint32_t SERIAL_BAUD = 115200;
const uint32_t SAMPLE_INTERVAL_MS = 100;

uint32_t last_sample_ms = 0;

int analog_min = 1023;
int analog_max = 0;
uint32_t high_count = 0;
uint32_t low_count = 0;

void resetStats() {
  analog_min = 1023;
  analog_max = 0;
  high_count = 0;
  low_count = 0;
}

void printStats() {
  Serial.println();
  Serial.println("=== IR report ===");
  Serial.print("digital HIGH count = ");
  Serial.println(high_count);
  Serial.print("digital LOW  count = ");
  Serial.println(low_count);
  Serial.print("AOUT min = ");
  Serial.println(analog_min);
  Serial.print("AOUT max = ");
  Serial.println(analog_max);
  Serial.println("鍵なし/ありで digital が変化しない場合は、モジュールの potentiometer を調整してください");
  Serial.println("key_sensor/config.h の IR_ACTIVE_LEVEL を観測結果に合わせて設定してください");
  Serial.println("=== end report ===");
  Serial.println();
}

void setup() {
  Serial.begin(SERIAL_BAUD);
  while (!Serial) {
    ;
  }

  pinMode(IR_DIGITAL_PIN, INPUT);
  pinMode(IR_ANALOG_PIN, INPUT);

  Serial.println("IR bring-up test");
  Serial.println("commands: c=AOUT集計リセット / r=レポート");
}

void loop() {
  if (Serial.available() > 0) {
    switch (Serial.read()) {
      case 'c':
        resetStats();
        Serial.println("集計をリセットしました");
        break;
      case 'r':
        printStats();
        break;
      case '\r':
      case '\n':
        break;
      default:
        break;
    }
  }

  if (millis() - last_sample_ms < SAMPLE_INTERVAL_MS) {
    return;
  }
  last_sample_ms = millis();

  const int level = digitalRead(IR_DIGITAL_PIN);
  const int analog = analogRead(IR_ANALOG_PIN);

  if (level == HIGH) {
    high_count++;
  } else {
    low_count++;
  }
  if (analog < analog_min) {
    analog_min = analog;
  }
  if (analog > analog_max) {
    analog_max = analog;
  }

  Serial.print("ir_digital=");
  Serial.print(level == HIGH ? "HIGH" : "LOW");
  Serial.print(" (IR_ACTIVE_LEVEL=HIGH なら検出=");
  Serial.print(level == HIGH ? "true" : "false");
  Serial.print(", IR_ACTIVE_LEVEL=LOW なら検出=");
  Serial.print(level == LOW ? "true" : "false");
  Serial.print(")");
  Serial.print(" ir_analog=");
  Serial.print(analog);
  Serial.print(" aout_min=");
  Serial.print(analog_min);
  Serial.print(" aout_max=");
  Serial.println(analog_max);
}
