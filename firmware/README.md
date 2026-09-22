# key_sensor ファームウェア

Arduino UNO R4 WiFi で鍵の物理的な有無（赤外線反射センサー + TAL220/HX711）を検出し、
LAN 上の FastAPI (`POST /api/v1/sensor-events`) へ送信するファームウェア。

開発環境は **Arduino CLI 前提**とする（Arduino IDE の個人設定に依存しない）。
すべてのコマンドはリポジトリルートから実行する。

## スケッチ一覧

| ディレクトリ | 用途 | 対応 Phase |
|---|---|---|
| `firmware/hx711_test` | HX711 + TAL220 の単体確認（raw / ノイズ / S-N 判定） | Phase 1 |
| `firmware/ir_test` | 赤外線センサーの単体確認（DOUT 極性 / AOUT 範囲） | Phase 2 |
| `firmware/key_sensor` | 本番ファームウェア（状態機械 + Wi-Fi + REST 送信） | Phase 3〜4 |

## 1. 必要な環境

| 項目 | 値 |
|---|---|
| Arduino CLI | 1.5.1 で動作確認（`arduino-cli version`） |
| Core | `arduino:renesas_uno`（1.6.0 で動作確認） |
| FQBN | `arduino:renesas_uno:unor4wifi` |

### セットアップ

```bash
arduino-cli version
arduino-cli core update-index
arduino-cli core install arduino:renesas_uno
arduino-cli core list
arduino-cli board listall "UNO R4 WiFi"     # arduino:renesas_uno:unor4wifi を確認
```

### 依存ライブラリ

| ライブラリ | 名前（ライブラリマネージャ） | 確認バージョン |
|---|---|---|
| ArduinoHttpClient | `ArduinoHttpClient` | 0.6.1 |
| ArduinoJson | `ArduinoJson` | 7.4.3 |
| HX711（**RobTillaart 版**） | `HX711` | 0.6.5 |

`WiFiS3` は Core (`arduino:renesas_uno`) に同梱されている。

```bash
arduino-cli lib search HX711
arduino-cli lib search ArduinoHttpClient
arduino-cli lib install ArduinoHttpClient
arduino-cli lib install ArduinoJson
arduino-cli lib install HX711
arduino-cli lib list
```

> **注意 1**: HX711 は作者が複数ある。本プロジェクトは **RobTillaart 版（ライブラリ名 `HX711`）** を使う。
> 参考までに、`bogde` 版はライブラリ名が `HX711 Arduino Library` で、`HX711.h` を提供する点が同じため
> 併存させると意図しないヘッダが使われる可能性がある。`arduino-cli lib list` で
> `HX711`（RobTillaart 版）のみが入っていることを確認すること。
>
> **注意 2**: Arduino CLI 1.5 では `--git-url` / `--zip-path` によるインストールが
> 既定で無効化されている。本手順はライブラリマネージャ経由でインストールするため
> 追加設定は不要。

### コンパイル（ファームウェア変更時は必ず実行する）

```bash
arduino-cli compile --fqbn arduino:renesas_uno:unor4wifi firmware/key_sensor
arduino-cli compile --fqbn arduino:renesas_uno:unor4wifi firmware/hx711_test
arduino-cli compile --fqbn arduino:renesas_uno:unor4wifi firmware/ir_test
```

`arduino_secrets.h` が無くてもコンパイルは成功する（その場合ネットワーク送信は無効化され、
センサー監視のみ動作する）。未校正のまま（`LOADCELL_CALIBRATED 0`）の場合は
荷重閾値が暫定値である旨の `#warning` が出る。

### 書き込み（アップロード）

ポート名はコードやスクリプトへ固定しない。必ず実際のポートを確認して指定する。

```bash
arduino-cli board list       # 例: /dev/ttyACM0
arduino-cli upload --port /dev/ttyACM0 --fqbn arduino:renesas_uno:unor4wifi firmware/key_sensor
```

コンパイルと書き込みを一括で行う場合:

```bash
arduino-cli compile --upload --port /dev/ttyACM0 \
  --fqbn arduino:renesas_uno:unor4wifi firmware/key_sensor
```

### シリアルモニタ

ボーレートはファームウェア側に合わせて **115200 bps**。

```bash
arduino-cli monitor --port /dev/ttyACM0 --describe
arduino-cli monitor --port /dev/ttyACM0 --config baudrate=115200
```

## 2. 配線

| UNO R4 WiFi | 接続先 |
|---|---|
| 5V | Waveshare VCC |
| GND | Waveshare GND |
| D4 | Waveshare DOUT |
| A0 | Waveshare AOUT |
| 5V | HX711 VCC |
| GND | HX711 GND |
| D2 | HX711 DOUT |
| D3 | HX711 CLK |

| TAL220 | HX711 |
|---|---|
| Red | E+ |
| Black | E- |
| Green | A+ |
| White | A- |

ピン番号は `firmware/key_sensor/config.h` に集約されている。変更する場合は同ファイルを編集する。

## 3. 秘密情報（arduino_secrets.h）

```bash
cp firmware/key_sensor/arduino_secrets.h.example firmware/key_sensor/arduino_secrets.h
# SECRET_SSID / SECRET_PASS / API_KEY を記入する
```

`arduino_secrets.h` は Git 管理対象外（`.gitignore` 済み）。**絶対にコミットしないこと。**
`API_KEY` は `config.json` の `sensor_api.devices.<device_id>.api_key_env` が指す環境変数の値と一致させる。

## 4. 校正手順（実測値を必ず取得する）

`config.h` の `LOADCELL_*` と `IR_ACTIVE_LEVEL` は **実測前の暫定値**である。
以下を実機で実施し、実測値で置き換えること。**実測していない値は書かない。**

### Phase 1: HX711 単体

```bash
arduino-cli compile --upload --port /dev/ttyACM0 \
  --fqbn arduino:renesas_uno:unor4wifi firmware/hx711_test
arduino-cli monitor --port /dev/ttyACM0 --config baudrate=115200
```

1. 鍵なしの状態で `e` を押し `empty_raw` を記録
2. 鍵を置いた状態で `k` を押し `key_raw` を記録
3. `r` で `delta` / ノイズ幅 / 推奨閾値 / S-N 判定を表示

受入条件: `delta > ノイズ幅 × 5`。
満たさない場合は先へ進まず、ロードセルの取付方法（固定方法・加重方向・外来振動）を見直す。

記録した値は `firmware/key_sensor/config.h` の以下へ反映する。

```cpp
#define LOADCELL_EMPTY_RAW <実測値>
#define LOADCELL_KEY_RAW   <実測値>
#define LOADCELL_CALIBRATED 1
```

### Phase 2: 赤外線センサー単体

```bash
arduino-cli compile --upload --port /dev/ttyACM0 \
  --fqbn arduino:renesas_uno:unor4wifi firmware/ir_test
arduino-cli monitor --port /dev/ttyACM0 --config baudrate=115200
```

以下の条件で DOUT の論理極性を確認する。

- 鍵なし
- 鍵あり
- 手を一瞬通過させる
- 鍵を中途半端に置く
- 周囲照明を変化させる（外光・室内灯）

結果に応じて `config.h` の `IR_ACTIVE_LEVEL` を `HIGH` / `LOW` に設定する（極性はハードコードしない）。

### Phase 3: センサーフュージョン（ネットワークなし）

```bash
arduino-cli compile --upload --port /dev/ttyACM0 \
  --fqbn arduino:renesas_uno:unor4wifi firmware/key_sensor
arduino-cli monitor --port /dev/ttyACM0 --config baudrate=115200
```

`arduino_secrets.h` を置かなければネットワーク送信は無効化され、
状態機械のみを検証できる（`api_status=disabled`）。

受入:

- 置く / 持ち出すを最低 20 回行い、二重イベント・取りこぼしがない
- 手を一瞬通過させても誤検出しない
- 鍵を中途半端に置いた場合は `uncertain` になる

必要に応じて `PRESENT_STABLE_MS` / `ABSENT_STABLE_MS` を 500〜2000ms の範囲で調整する。

### Phase 4: REST クライアント

`arduino_secrets.h` を配置して Wi-Fi / API を有効化する。

```bash
arduino-cli compile --upload --port /dev/ttyACM0 \
  --fqbn arduino:renesas_uno:unor4wifi firmware/key_sensor
arduino-cli monitor --port /dev/ttyACM0 --config baudrate=115200
```

確認する項目:

- Wi-Fi 接続（`wifi_status=connected` / `ip_address` / `rssi`）
- JSON 送信（`api_status=ok` / `sequence` が増える）
- API キー（不一致時は `api_status=http_401`）
- HTTP status（404 = device 未登録 / 422 = リクエスト不正）
- Wi-Fi 切断 / 復旧（復旧後に現在の確定状態が再送され `api_status=ok` に戻る）
- FastAPI 停止 / 復旧（`api_status=connect_failed` の後、復旧時に状態が収束する）

## 5. シリアル出力

診断は以下の項目を 1 秒ごとに出力する。

```text
wifi_status=connected ip_address=192.168.x.x rssi=-57dBm ir_digital=clear ir_analog=91 hx711_raw=-847152.0 hx711_delta=318.0 sensor_state=absent api_status=ok sequence=152
```

| 項目 | 意味 |
|---|---|
| `wifi_status` | Wi-Fi 接続状態 |
| `ip_address` | 取得した IP アドレス |
| `rssi` | 電波強度 |
| `ir_digital` | 赤外線センサーの判定（`IR_ACTIVE_LEVEL` 適用後） |
| `ir_analog` | AOUT の生値（診断用） |
| `hx711_raw` | 荷重の中央値（生カウント） |
| `hx711_delta` | `abs(raw - LOADCELL_EMPTY_RAW)` |
| `sensor_state` | 確定状態（`present` / `absent` / `uncertain` / `unknown`） |
| `api_status` | 送信結果（`ok` / `connect_failed` / `http_<code>` / `disabled` / `idle`） |
| `sequence` | 送信成功回数（診断用。冪等性の判定はサーバー側が行う） |

シリアルコマンド: `c` = 校正情報の表示、`s` = 診断情報の即時表示。

## 6. 動作仕様

- 状態機械: `UNKNOWN` / `PRESENT` / `ABSENT` / `UNCERTAIN`
  - IR あり + 荷重あり → `PRESENT` 候補
  - IR なし + 荷重なし → `ABSENT` 候補
  - 不一致 → `UNCERTAIN`（通常の持ち出し / 返却として扱わない）
  - 候補が安定時間継続したときのみ確定状態を変更する
- 荷重判定は g 換算せず、`delta` を ON / OFF 二閾値（ヒステリシス）で判定する
- 送信契機は「状態変化」「heartbeat（60 秒）」「Wi-Fi 復旧時の resync」のみ
- Wi-Fi / API 障害時は 2 → 5 → 10 → 30 秒の backoff で再接続し、監視は止めない
- 不一致が 10 秒続いた場合、`sensor_disagreement` を 1 エピソードにつき 1 回送信する
- HX711 が応答しない場合は切断とみなし `uncertain` として扱う（復旧後に再収束する）

## 7. 既知の制約・将来課題

- ArduinoHttpClient は同期 API のため、送信中は数秒ブロックしうる
  （`HTTP_RESPONSE_TIMEOUT_MS` で上限を設け、送信契機を限定して影響を最小化している）。
  真の非同期化は将来課題。
- RobTillaart/HX711 で UNO R4 に問題が出た場合のみ `bogde/HX711` への切替を検討する。
  切替時は `read()` の戻り値が `long` になる点に注意（`read_median()` は unsigned 扱い）。
- 10kg の TAL220 で鍵（数十 g）の S/N が不足する場合は、
  500g〜1kg 程度のロードセルへの変更を将来課題とする。
- 閉域 LAN 上の HTTP を前提としている。信頼できない経路を通す場合や外部公開する場合は
  `WiFiSSLClient` へ切り替え HTTPS を使用すること。
