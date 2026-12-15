# Perform lint check after modification

run `ruff check` to check if the code is right.
Also run `ruff format --check` (or `uv run ruff format .`) because CI checks formatting.

# Run tests after modification

run `uv run pytest`.

# Always use `uv` instead of `python3`, `pip3` or `pip`

See `uv --help` for help.

# Arduino firmware

When `firmware/` is modified, always verify the compile succeeds (no hardware needed):

```bash
arduino-cli compile --fqbn arduino:renesas_uno:unor4wifi firmware/key_sensor
arduino-cli compile --fqbn arduino:renesas_uno:unor4wifi firmware/hx711_test
arduino-cli compile --fqbn arduino:renesas_uno:unor4wifi firmware/ir_test
```

Do not invent hardware measurements. Values listed as 要実機調整 in `firmware/key_sensor/config.h`
(load cell raw values, thresholds, IR polarity, stable times, Wi-Fi credentials, API host, API key)
must be measured on the real device and kept as placeholders until then.

# Architecture

- `cogs/` contains only `discord.ext.commands.Cog` extensions (each file must define `setup()`).
  Shared display helpers live in `core/` because every file in `cogs/` is loaded as an extension.
- All user facing operations are slash commands and Discord UI components (Select / Button /
  ChannelSelect). Do not add prefix commands, reactions or message-content parsing; the bot
  intentionally runs without the message content intent.
- Declared state (locked / owner / used_buttons, owned by users) and physical state
  (physical_present / sensor_status, owned by the sensor) must stay separate. Never derive user
  information from sensor events.
- Sensor events and Discord UI share `core.state.StateStore`; always persist through it so the
  asyncio lock serialises concurrent updates.

# Configuration Standards

Always modify `config.json.example` when the configuration scheme changes so documentation stays
in sync with implementation.
`config.json` / `.env` must never be committed (see `.gitignore`). API keys are read from
environment variables only.


## 開発標準 v1.0.0 — Personal

[固定版](https://github.com/My-MC/development-standards/tree/9376e72605ff892c4ed0a896f897b03c81121d19)

リポジトリ固有の CONTRIBUTING.md と既存の指示を優先し、矛盾があれば報告する。既存のテストやレビュー条件を緩めない。

## GitHub Flow

1. 既存の Issue とコメント、作業ツリーを確認する。着手前に重複を避けて Issue を立て、目的・原因・対応範囲・完了条件・検証方法を記載する。別の問題は別 Issue にする。
2. 最新の既定ブランチから `fix/123-session` のように種類と短い英語名で分岐する。既定ブランチへの直接 push・履歴の書き換えは禁止。
3. 一つの変更が単独で説明・検証できた時点で差分を確認し、対象だけをコミットする。整形・移動・内部整理・機能変更は分け、各段階でビルドと該当テストを通す。最後にまとめたり `wip` だけで済ませたりしない。長時間作業は節目ごと、原則当日中に作業ブランチへ push。中断時は残件を Draft PR に記録し、stash だけに残さない。秘密情報は含めない。
4. 原則一目的一PR。既定ブランチを base にし、変更点・検証結果・残件と、完了なら `Closes #123`、一部なら `Refs #123` を記載する。
5. 最新の先頭コミットで CI とレビューを確認する。Team は原則第三者1名以上、Personal は自己レビュー可。マージ後は既定ブランチの CI と Issue を確認し、依存するPRのない作業ブランチを削除する。

## Conventional Commits

コミットとPRの題は `type(scope): 日本語の説明`。例: `fix(auth): 期限切れのセッションを拒否する`。範囲は必要に応じて指定する。

|種類|用途|
|---|---|
|feat / fix|機能追加 / 不具合修正|
|docs / style|文書 / 整形|
|refactor / perf|内部整理 / 高速化|
|test / build / ci|テスト / ビルド・依存関係 / CI|
|chore / revert|保守 / 取り消し|

破壊的変更は `feat(api)!: 応答形式を変更する` とし、本文に `BREAKING CHANGE:` と移行方法を書く。

## マージとAI

小さな修正・依存更新など途中の履歴が不要なら Squash Merge。段階を後から追う機能追加・統合は Merge Commit。Rebase Merge は使わない。AI は明示的な許可なくマージ・他PRの取り込み・設定変更をしない。サブエージェントにも同じ条件を渡し、終了時にブランチ・コミット・PR・検証結果・未完了事項を報告する。
