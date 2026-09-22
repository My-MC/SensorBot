"""センサー状態表示（/sensor status）のテスト。"""

from conftest import (
    KEY_DEVICE_ID,
    SENSOR_CONFIG,
    FakeInteraction,
    run_cog_command,
)

from cogs.sensor_cog import SensorCog
from sensor.models import SensorApiSettings


def device(device_id: str = KEY_DEVICE_ID):
    return SensorApiSettings.model_validate(SENSOR_CONFIG).devices[device_id]


def test_embed_lists_devices_and_marks_missing_api_key(bot, monkeypatch):
    monkeypatch.delenv("SENSOR_KEY_NEW2_TOKEN", raising=False)
    bot.config.save({"sensor_api": SENSOR_CONFIG})
    cog = SensorCog(bot)

    embed = cog.build_embed()

    assert "⚠️ 環境変数 SENSOR_KEY_NEW2_TOKEN が未設定です" in embed.fields[0].value
    assert embed.fields[0].name.startswith(KEY_DEVICE_ID)


def test_embed_reports_last_seen_and_status(bot, monkeypatch, state_store):
    monkeypatch.setenv("SENSOR_KEY_NEW2_TOKEN", "test-key-token")
    monkeypatch.setenv("SENSOR_CLIPPER_TOKEN", "test-car-token")
    bot.config.save({"sensor_api": SENSOR_CONFIG})
    bot.state_store.save(
        {
            "sensor_devices": {
                KEY_DEVICE_ID: {
                    "state": "absent",
                    "status": "ok",
                    "last_seen_at": "2026-09-22T12:00:00+09:00",
                    "rssi_dbm": -57,
                    "firmware": "1.0.0",
                }
            }
        }
    )
    cog = SensorCog(bot)

    value = cog.build_embed().fields[0].value

    assert "状態: 鍵なし（正常）" in value
    assert "RSSI: -57 dBm" in value
    assert "FW: 1.0.0" in value


def test_embed_reports_disabled_api(bot):
    bot.config.save({"sensor_api": {"enabled": False, "devices": {}}})
    cog = SensorCog(bot)

    embed = cog.build_embed()

    assert "センサー API は無効です" in embed.description
    assert "装置が未登録です" in embed.description


async def test_status_command_is_ephemeral(bot, channel):
    bot.config.save({"sensor_api": SENSOR_CONFIG})
    cog = SensorCog(bot)
    interaction = FakeInteraction(channel=channel)

    await run_cog_command(cog.sensor_status, cog, interaction)

    assert interaction.response.messages[0]["ephemeral"] is True
