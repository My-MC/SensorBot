"""車両パネル（ボタン）のテスト。"""

from conftest import (
    CAR_CHANNEL_ID,
    ORIGINAL_RESPONSE_ID,
    FakeInteraction,
    FakeUser,
    run_cog_command,
)

from cogs.car_cog import CarPanelView


def car_button(view: CarPanelView, car_id: str):
    return next(
        item for item in view.children if item.custom_id == f"car_panel:{car_id}"
    )


def test_panel_has_button_per_car(bot):
    cog = bot.get_cog("CarCog")

    view = cog.create_panel_view()

    assert [item.custom_id for item in view.children] == [
        "car_panel:clipper",
        "car_panel:caravan",
    ]
    assert "クリッパー" in car_button(view, "clipper").label


async def test_clicking_starts_and_ends_usage(bot, channel, state_store):
    cog = bot.get_cog("CarCog")
    interaction = FakeInteraction(FakeUser(user_id=7, name="UserA"), channel)

    await car_button(cog.create_panel_view(), "clipper").callback(interaction)

    assert cog.used_buttons["clipper"] == {"user_id": 7, "user_name": "UserA"}
    assert "がクリッパーを使用中" in channel.messages[0]
    assert state_store.load()["car_state"]["clipper"]["user_name"] == "UserA"
    # パネル本体が使用中の表示へ書き換わる
    edited = interaction.response.edits[0]["view"]
    assert car_button(edited, "clipper").label.startswith("💨")
    assert car_button(edited, "caravan").label.startswith("🚗")

    await car_button(cog.create_panel_view(), "clipper").callback(interaction)

    assert cog.used_buttons["clipper"] is None
    assert "がクリッパーを戻しました" in channel.messages[1]


async def test_other_member_cannot_end_usage(bot, channel):
    cog = bot.get_cog("CarCog")
    cog.used_buttons["clipper"] = {"user_id": 7, "user_name": "UserA"}
    await cog.save_car_state()
    interaction = FakeInteraction(FakeUser(user_id=8, name="UserB"), channel)

    await car_button(cog.create_panel_view(), "clipper").callback(interaction)

    assert cog.used_buttons["clipper"]["user_name"] == "UserA"
    assert "権限がありません" in interaction.response.messages[0]["content"]
    assert channel.messages == []


async def test_administrator_can_end_usage(bot, channel):
    cog = bot.get_cog("CarCog")
    cog.used_buttons["clipper"] = {"user_id": 7, "user_name": "UserA"}
    await cog.save_car_state()
    interaction = FakeInteraction(
        FakeUser(user_id=8, name="Admin", administrator=True), channel
    )

    await car_button(cog.create_panel_view(), "clipper").callback(interaction)

    assert cog.used_buttons["clipper"] is None


async def test_panel_command_stores_reference(bot, state_store):
    cog = bot.get_cog("CarCog")
    interaction = FakeInteraction(channel=bot.get_channel(CAR_CHANNEL_ID))

    await run_cog_command(cog.car_panel, cog, interaction)

    assert state_store.load()["panels"]["car"] == {
        "channel_id": CAR_CHANNEL_ID,
        "message_id": ORIGINAL_RESPONSE_ID,
    }


async def test_status_embed_shows_declared_and_physical_state(bot):
    cog = bot.get_cog("CarCog")
    cog.used_buttons["clipper"] = {"user_id": 7, "user_name": "UserA"}
    cog.car_sensor_state["clipper"].update(
        {"physical_key_present": False, "sensor_status": "ok"}
    )

    embed = cog.build_status_embed()

    clipper_field = next(field for field in embed.fields if "クリッパー" in field.name)
    assert "申告: UserA" in clipper_field.value
    assert "物理: なし" in clipper_field.value
