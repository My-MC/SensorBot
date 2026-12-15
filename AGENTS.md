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

## 開発方針

- GitHub Flow で作業し、既定ブランチに直接 push しない。機能・不具合は先に Issue を確認し、なければ作成する。
- コミットと PR 題は日本語の Conventional Commits。変更を検証できたら論理単位でコミットし、節目で push する。
- PR 前に検証し、無断でマージしない。小さな変更は Squash、履歴を残す変更は Merge Commit。Rebase Merge は使わない。
