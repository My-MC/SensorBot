"""パネル位置の記録と再描画のテスト。"""

from conftest import (
    KEY_CHANNEL_ID,
    KEY_ROOM,
    ORIGINAL_RESPONSE_ID,
    FakeInteraction,
    FakeMessage,
    post_event,
    run_cog_command,
)

from cogs.key_cog import KeyPanelView
from core.panel import PANEL_SECTION, panel_reference, refresh_panel


async def test_refresh_without_reference_returns_false(bot):
    cog = bot.get_cog("KeyCog")

    assert await cog.refresh_panel() is False


async def test_sensor_event_refreshes_posted_panel(client, bot, channel):
    cog = bot.get_cog("KeyCog")
    await run_cog_command(cog.key_panel, cog, FakeInteraction(channel=channel))
    panel_id = panel_reference(bot, "key")[1]

    await post_event(client, state="present")

    assert panel_id == ORIGINAL_RESPONSE_ID
    assert channel.edits[-1]["message_id"] == panel_id
    assert isinstance(channel.edits[-1]["view"], KeyPanelView)

    await post_event(client, state="absent")

    embed = channel.edits[-1]["embed"]
    assert "鍵の管理" in embed.title
    room_field = next(field for field in embed.fields if KEY_ROOM in field.name)
    assert "物理: なし" in room_field.value


async def test_refresh_edits_stored_message(bot, channel):
    await bot.state_store.update_section(
        PANEL_SECTION,
        lambda panels: panels.update(
            {"key": {"channel_id": KEY_CHANNEL_ID, "message_id": 4321}}
        ),
    )
    cog = bot.get_cog("KeyCog")

    assert panel_reference(bot, "key") == (KEY_CHANNEL_ID, 4321)
    assert await cog.refresh_panel() is True
    assert channel.edits[-1]["message_id"] == 4321


async def test_refresh_ignores_broken_reference(bot, state_store):
    await state_store.write_section(PANEL_SECTION, {"key": {"channel_id": "x"}})

    assert panel_reference(bot, "key") is None
    assert await refresh_panel(bot, "key", embed=None, view=None) is False


async def test_refresh_returns_false_when_channel_is_gone(bot):
    await bot.state_store.update_section(
        PANEL_SECTION,
        lambda panels: panels.update({"key": {"channel_id": 999, "message_id": 2}}),
    )

    assert panel_reference(bot, "key") == (999, 2)
    assert await refresh_panel(bot, "key", embed=None, view=None) is False


async def test_refresh_failure_does_not_break_sensor_flow(client, bot, channel):
    cog = bot.get_cog("KeyCog")
    await run_cog_command(cog.key_panel, cog, FakeInteraction(channel=channel))
    channel.fail = True

    # パネル編集が失敗してもセンサー状態は保存され、通知も止まらない
    await post_event(client, state="present")
    response = await post_event(client, state="absent")

    assert response.status_code == 200
    assert response.json()["changed"] is True
    assert bot.state_store.load()["key_state"][KEY_ROOM]["physical_present"] is False


async def test_remember_panel_overwrites_previous_reference(bot, channel):
    from core.panel import remember_panel

    await remember_panel(bot, "key", FakeMessage(channel, 1))
    await remember_panel(bot, "key", FakeMessage(channel, 2))

    assert panel_reference(bot, "key") == (channel.id, 2)
