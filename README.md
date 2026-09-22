# SensorBot

鍵の物理的な有無を Arduino（ロードセル HX711 + 赤外線反射センサー）で検出し、Discord へ通知する Bot。
鍵の貸出・車両の使用は「申告状態」として Discord UI から登録し、センサーの「物理状態」とは独立に管理する。

Discord 側の操作はすべて**スラッシュコマンドと Discord UI（Select / Button / ChannelSelect）**で完結する。
プレフィックスコマンド・リアクション・メッセージ本文の解析は使用しない（メッセージ内容 Intent も要求しない）。

## 主な機能

- 鍵の貸出・返却を部屋ごとに登録（申告）し、通知チャンネルへ記録する
- 車両の鍵の使用開始・終了を登録（申告）する
- Arduino が検出した鍵の物理的な有無（置かれた / 持ち出された）を通知する
- 申告と物理状態が食い違う場合は警告する（例: 使用開始が未登録のまま鍵が持ち出された）
- 赤外線と荷重の判定が食い違う場合（不一致）、heartbeat が途絶えた場合（stale）、復旧した場合を通知する
- 投稿済みパネルはセンサー状態の変化に追随して自動で描き直される

## アーキテクチャ

```text
Arduino UNO R4 WiFi (firmware/key_sensor)
    │  HTTP POST /api/v1/sensor-events
    │  X-Device-ID + X-API-Key
    ▼
FastAPI (sensor/api.py) ── sensor/service.py ──┬─→ KeyCog / CarCog を更新
    │                                          └─→ 通知チャンネルへ送信
    │  config.json の sensor_api.enabled が true のとき、uvicorn が親プロセスとなり
    │  lifespan から Discord Bot をタスク起動する（同一プロセス・同一イベントループ）
    ▼
Discord Bot (main.py + cogs/)
    └─→ スラッシュコマンド / Discord UI コンポーネント
```

- Bot と FastAPI は `core/state.py` の `StateStore`（共有 `asyncio.Lock`）を通してのみ状態を更新する
- **申告状態**（`locked` / `owner` / `used_buttons`）は利用者が所有し、センサーからは変更しない
- **物理状態**（`physical_present` / `physical_key_present` / `sensor_status`）はセンサーが所有し、
  センサーイベントから利用者情報（`user_id` / `user_name`）を生成しない

## ファイル構成

```text
.
├── main.py                 # 起動エントリポイント（Bot + センサー API）
├── consts.py               # 色・絵文字・ボタンスタイル
├── core/
│   ├── config.py           # config.json の読み書き（/setup から更新）
│   ├── state.py            # state.json の永続化（排他制御つき）
│   ├── panel.py            # パネル位置の記録と再描画
│   ├── labels.py           # センサー状態の表示文言
│   └── utils.py            # 日時・JSON I/O・通知送信
├── sensor/
│   ├── models.py           # Pydantic モデル
│   ├── service.py          # 認証・重複排除・Cog への反映・stale 監視
│   └── api.py              # FastAPI アプリ
├── cogs/
│   ├── key_cog.py          # /key panel, /key status
│   ├── car_cog.py          # /car panel, /car status
│   ├── setup_cog.py        # /setup
│   └── sensor_cog.py       # /sensor status
├── firmware/               # Arduino スケッチ（詳細は firmware/README.md）
├── tests/                  # pytest
├── config.json.example
├── docker-compose.yaml
└── pyproject.toml / uv.lock
```

## セットアップ

### 1. 依存関係のインストール

```bash
uv sync
```

### 2. 環境変数

`.env.example` を `.env` にコピーして設定する（`.env` はコミットしない）。

| 変数 | 説明 |
| --- | --- |
| `BOT_TOKEN` | Discord Bot のトークン（必須） |
| `DISCORD_GUILD_ID` | 設定するとそのギルドへスラッシュコマンドを即時同期（開発用。未設定ならグローバル同期） |
| `SENSOR_*_TOKEN` | センサー API キー。`config.json` の `sensor_api.devices[*].api_key_env` と同じ名前で定義する |
| `STATE_FILE` | state の保存先（既定: `data/state.json`） |
| `CONFIG_FILE` | config の保存先（既定: `./config.json`） |

### 3. config.json

```bash
cp config.json.example config.json
```

- `channels.key` / `channels.car` は **Discord の `/setup` から設定する**（ファイルを直接編集してもよい）
- `key_rooms` / `cars` は管理する部屋・車両の定義（キーは `state.json` の識別子）
- `sensor_api.devices` は装置ごとの `target_type`（`key` / `car`）と `target_name`（部屋名・車名）を定義する
- **API キーは config.json に書かない**（環境変数のみ。`api_key_env` には変数名だけを書く）

### 4. 起動

```bash
uv run python main.py run
```

`sensor_api.enabled` が `true` のときは FastAPI（uvicorn）が親プロセスとして起動し、
同じイベントループで Discord Bot をタスク起動する。`false`（既定）のときは Discord Bot のみ起動する。

## Discord UI の使い方

### 初期設定: `/setup`（Manage Guild 権限）

セレクトメニューから通知チャンネルを選ぶと、その場で `config.json` に保存される。

- 🔑 鍵の通知チャンネル … 鍵の貸出・返却、センサー通知の送信先
- 🚗 車両の通知チャンネル … 車両の使用開始・終了、センサー通知の送信先

チャンネル未設定の間は通知が標準出力へ出るだけで、Bot は動作を続ける。

### 鍵: `/key panel`（Manage Guild 権限） / `/key status`

`/key panel` はコマンドを実行したチャンネルに**常設パネル**を設置する。
パネルのセレクトメニューから部屋を選ぶと、エフェメラル（自分のみ表示）の操作メニューが開く。

```text
/key panel → 部屋を選択（🔒 新2クラ / 🔓 旧2クラ …）
           → エフェメラル: [借りる] または [返却する]
```

- 借用すると `locked=False` / `owner=実行者`、返却すると `locked=True` / `owner=None` になる
- 申告の変更は通知チャンネルへ記録され、パネル本体も即座に描き直される
- `/key status` は申告状態と物理状態（あり / なし / 未観測、センサー状態、最終受信）を表示する
- パネルは再起動後も有効（常設 View として再登録され、起動時に最新状態へ更新される）

### 車両: `/car panel`（Manage Guild 権限） / `/car status`

車両ごとのボタンで使用開始・終了を切り替える。使用中の車両を他の人が戻そうとした場合は
権限エラーを表示する（実行者本人または管理者のみ）。

- 使用開始: `💨 クリッパー(UserA)`
- 使用終了: `🚗 クリッパー`

### センサー: `/sensor status`

装置ごとの最終受信時刻・判定状態・RSSI・ファームウェアを表示する。
API キーの環境変数が未設定の装置、`stale` / `uncertain` の装置がある場合は警告色になる。

## センサー API

```http
POST /api/v1/sensor-events
Content-Type: application/json
X-Device-ID: key-new2-01
X-API-Key: <secret>
```

```json
{
  "event": "state_change",
  "state": "absent",
  "sequence": 152,
  "uptime_ms": 581249,
  "ir": { "detected": false, "raw": 91 },
  "loadcell": { "raw": -847152, "delta": 318 },
  "rssi_dbm": -57,
  "firmware": "1.0.0"
}
```

- `event`: `state_change` / `heartbeat` / `sensor_disagreement`
- `state`: `present` / `absent` / `uncertain` / `unknown`

レスポンス:

```json
{ "ok": true, "changed": true, "discord_notified": true }
```

```json
{ "ok": true, "changed": false, "reason": "state_unchanged" }
```

`reason` には `first_observation` / `state_unchanged` / `uncertain` / `sensor_disagreement` /
`heartbeat` が入る。

HTTP ステータス:

| status | 意味 |
| --- | --- |
| 200 | 成功（Discord 送信に失敗しても状態は保存済みで 200 + `discord_notified: false`） |
| 401 | API キー不一致、または `api_key_env` が未設定 |
| 404 | 未登録の装置 / 存在しない `target_name` |
| 422 | ボディ不正（バリデーションエラー） |
| 503 | Bot または Cog が未ロード（このときイベント由来の状態は書き込まない） |

`GET /healthz` は `{"status": "ok", "bot_ready": bool, "devices": int}` を返す。

## 状態管理と冪等性

- **重複排除**: Arduino は送信失敗時に同じ状態を再送してよい。サーバーは現在の
  `physical_present` と比較し、同一状態なら Discord 通知を行わない（`sequence` は診断用）
- **初回観測**: あるデバイスの物理状態が未観測（`null`）のときは、状態を採用するだけで通知しない
  （設置直後・state.json 消失後の誤通知を防ぐ）
- **heartbeat**: 通常は通知しないが、取りこぼした状態変化を運んできた場合は収束させる
- **stale 監視**: `stale_timeout_sec`（`0` で無効）を超えて受信がない装置を `stale` にし、
  1 エピソードにつき 1 回だけ通知する。受信が再開すると復旧通知を 1 回送る
- **`uncertain` / `sensor_disagreement`**: 診断扱い。物理状態は変更しない
- **排他制御**: Discord UI と Sensor API は `StateStore` の共有 `asyncio.Lock` を通して更新する
- **永続化**: `data/state.json` に `key_state` / `car_state` / `car_sensor_state` /
  `sensor_devices` / `panels` を保存する。書き込みは一時ファイル経由のアトミック更新

## ファームウェア

`firmware/README.md` を参照（arduino-cli の導入手順、FQBN、配線、校正手順）。

```bash
arduino-cli compile --fqbn arduino:renesas_uno:unor4wifi firmware/key_sensor
arduino-cli compile --fqbn arduino:renesas_uno:unor4wifi firmware/hx711_test
arduino-cli compile --fqbn arduino:renesas_uno:unor4wifi firmware/ir_test
```

`firmware/key_sensor/config.h` の荷重閾値・IR 極性・安定時間などは **要実機調整** の
placeholder のままです。実測値（`LOADCELL_EMPTY_RAW` / `LOADCELL_KEY_RAW` / `IR_ACTIVE_LEVEL` 等）を
`hx711_test` / `ir_test` で測定してから設定してください。

## Docker

```bash
cp config.json.example config.json
mkdir -p data
docker compose up -d --build
```

- 環境変数は `.env` から展開される（`BOT_TOKEN` / `TZ` / `SENSOR_*_TOKEN` / `SENSOR_API_PORT`）
- `./config.json` は `/setup` から保存するため**書き込み可能**でマウントする
- `./data` に state を永続化する
- センサー API のポートは `SENSOR_API_PORT`（既定 8080）で公開する。部室 LAN からのみ到達させ、
  インターネットへ直接公開しないこと

## 開発

```bash
uv run ruff check .        # lint
uv run ruff format --check .  # format
uv run pytest              # テスト
```

## セキュリティ

- API キーは環境変数のみで管理し、リポジトリへコミットしない
- FastAPI をインターネットへ直接公開しない（閉域 LAN 前提。MVP では HTTP のため API キーは暗号化されない）
- 信頼できない経路を通す場合は HTTPS（UNO R4 WiFi では `WiFiSSLClient`）へ移行する
