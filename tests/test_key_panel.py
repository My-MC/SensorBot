"""鍵パネル（セレクトメニュー + ボタン）のテスト。"""

from conftest import (
    KEY_CHANNEL_ID,
    KEY_ROOM,
    ORIGINAL_RESPONSE_ID,
    FakeInteraction,
    FakeUser,
    run_cog_command,
    set_select_values,
)

from cogs.key_cog import KeyActionView, KeyPanelView


def panel_select(view: KeyPanelView):
    return next(item for item in view.children if item.custom_id == "key_panel:room")


def action_button(view: KeyActionView):
    return view.children[0]


def test_panel_select_lists_configured_rooms(bot):
    cog = bot.get_cog("KeyCog")

    select = panel_select(cog.create_panel_view())

    assert [option.label for option in select.options] == cog.rooms
    assert [option.value for option in select.options] == cog.rooms
    assert select.custom_id == "key_panel:room"


def test_panel_select_shows_declared_and_physical_state(bot):
    cog = bot.get_cog("KeyCog")
    cog.key_state[KEY_ROOM]["owner"] = "UserA"
    cog.key_state[KEY_ROOM]["locked"] = False
    cog.key_state["旧2クラ"]["physical_present"] = True
    cog.key_state["旧2クラ"]["sensor_status"] = "ok"

    options = {
        option.value: option for option in panel_select(cog.create_panel_view()).options
    }

    assert options[KEY_ROOM].description == "使用中: UserA"
    assert "物理: あり" in options["旧2クラ"].description


async def test_select_opens_ephemeral_action_view(bot, channel):
    cog = bot.get_cog("KeyCog")
    select = panel_select(cog.create_panel_view())
    set_select_values(select, [KEY_ROOM])
    interaction = FakeInteraction(channel=channel)

    await select.callback(interaction)

    sent = interaction.response.messages[0]
    assert sent["ephemeral"] is True
    assert KEY_ROOM in sent["embed"].title
    assert isinstance(sent["view"], KeyActionView)
    assert action_button(sent["view"]).label == "借りる"


async def test_borrow_button_updates_declared_state(bot, channel, state_store):
    cog = bot.get_cog("KeyCog")
    view = KeyActionView(cog, KEY_ROOM)
    interaction = FakeInteraction(FakeUser(user_id=7, name="UserA"), channel)

    await action_button(view).callback(interaction)

    room = cog.key_state[KEY_ROOM]
    assert room["locked"] is False
    assert room["owner"] == "UserA"
    assert "が 新2クラ を借りました" in channel.messages[0]
    assert state_store.load()["key_state"][KEY_ROOM]["locked"] is False
    # エフェメラルメッセージが返却ボタンへ切り替わる
    assert action_button(interaction.response.edits[0]["view"]).label == "返却する"


async def test_return_button_clears_owner(bot, channel):
    cog = bot.get_cog("KeyCog")
    cog.key_state[KEY_ROOM].update({"locked": False, "owner": "UserA"})
    view = KeyActionView(cog, KEY_ROOM)
    interaction = FakeInteraction(FakeUser(user_id=7, name="UserA"), channel)

    await action_button(view).callback(interaction)

    room = cog.key_state[KEY_ROOM]
    assert room["locked"] is True
    assert room["owner"] is None
    assert "が 新2クラ を戻しました" in channel.messages[0]


async def test_button_press_keeps_sensor_fields(bot, channel):
    cog = bot.get_cog("KeyCog")
    cog.key_state[KEY_ROOM].update(
        {
            "physical_present": False,
            "sensor_status": "ok",
            "last_sensor_at": "2026-09-22T12:00:00+09:00",
        }
    )
    await cog.save_key_state()

    view = KeyActionView(cog, KEY_ROOM)
    await action_button(view).callback(FakeInteraction(FakeUser(name="UserA"), channel))

    room = cog.key_state[KEY_ROOM]
    assert room["locked"] is False
    assert room["owner"] == "UserA"
    # 辞書を置換しないため、センサー由来のフィールドが消えない
    assert room["physical_present"] is False
    assert room["sensor_status"] == "ok"
    assert room["last_sensor_at"] == "2026-09-22T12:00:00+09:00"


async def test_button_and_sensor_updates_do_not_clobber_each_other(
    bot, channel, state_store
):
    cog = bot.get_cog("KeyCog")

    # 申告（ボタン）と物理状態（センサー）を交互に更新する
    await action_button(KeyActionView(cog, KEY_ROOM)).callback(
        FakeInteraction(FakeUser(name="UserB"), channel)
    )
    result = await cog.apply_sensor_state(
        KEY_ROOM, present=False, status="ok", at="2026-09-22T12:00:00+09:00"
    )
    await action_button(KeyActionView(cog, KEY_ROOM)).callback(
        FakeInteraction(FakeUser(name="UserB"), channel)
    )

    saved = state_store.load()["key_state"][KEY_ROOM]
    assert result.changed is True
    assert result.first_observation is True
    assert saved["physical_present"] is False
    assert saved["locked"] is True
    assert saved["owner"] is None
    assert saved["sensor_status"] == "ok"


async def test_stale_room_selection_is_rejected(bot, channel):
    cog = bot.get_cog("KeyCog")
    select = panel_select(cog.create_panel_view())
    set_select_values(select, ["存在しない部屋"])
    interaction = FakeInteraction(channel=channel)

    await select.callback(interaction)

    assert "現在の設定にありません" in interaction.response.messages[0]["content"]


async def test_panel_command_stores_reference_and_posts_panel(
    bot, channel, state_store
):
    cog = bot.get_cog("KeyCog")
    interaction = FakeInteraction(channel=channel)

    await run_cog_command(cog.key_panel, cog, interaction)

    sent = interaction.response.messages[0]
    assert isinstance(sent["view"], KeyPanelView)
    # 投稿したパネルの位置を state.json に記録し、再起動後も更新できるようにする
    assert state_store.load()["panels"]["key"] == {
        "channel_id": KEY_CHANNEL_ID,
        "message_id": ORIGINAL_RESPONSE_ID,
    }
    assert "パネルを設置しました" in interaction.followup.messages[0]["content"]


async def test_status_command_is_ephemeral(bot, channel):
    cog = bot.get_cog("KeyCog")
    interaction = FakeInteraction(channel=channel)

    await run_cog_command(cog.key_status, cog, interaction)

    sent = interaction.response.messages[0]
    assert sent["ephemeral"] is True
    assert "鍵の管理" in sent["embed"].title
