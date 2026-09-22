"""KeyCog のセンサー連携テスト（申告状態との分離・通知文言）。"""

from conftest import KEY_ROOM, post_event

from core.utils import get_iso_now


async def test_take_out_includes_declared_owner(client, bot, channel):
    cog = bot.get_cog("KeyCog")
    cog.key_state[KEY_ROOM]["owner"] = "UserA"
    await cog.save_key_state()

    await post_event(client, state="present")  # 初回観測
    await post_event(client, state="absent")

    assert len(channel.messages) == 1
    assert channel.messages[0].startswith(f"🔑 {KEY_ROOM}の鍵が持ち出されました")
    assert "申告上の利用者: UserA" in channel.messages[0]


async def test_put_back_message_has_no_owner_line(client, channel):
    await post_event(client, state="present")  # 初回観測
    await post_event(client, state="absent")
    await post_event(client, state="present")

    assert "🔑 新2クラの鍵が置かれました" in channel.messages[1]
    assert "申告上の利用者" not in channel.messages[1]


async def test_sensor_never_changes_locked_or_owner(client, bot):
    cog = bot.get_cog("KeyCog")
    before = dict(cog.key_state[KEY_ROOM])

    await post_event(client, state="present")
    await post_event(client, state="absent")
    await post_event(client, event="sensor_disagreement", state="uncertain")

    after = cog.key_state[KEY_ROOM]
    assert after["locked"] == before["locked"]
    assert after["owner"] == before["owner"]


async def test_physical_state_is_persisted_per_room(client, state_store):
    await post_event(client, state="present")
    await post_event(client, state="absent")

    data = state_store.load()
    room = data["key_state"][KEY_ROOM]
    assert room["physical_present"] is False
    assert room["sensor_status"] == "ok"
    assert room["last_sensor_at"] is not None

    # 他室は未観測のままで、既存の部屋が消えていないこと
    assert data["key_state"]["旧2クラ"]["physical_present"] is None
    assert data["key_state"]["旧2クラ"]["sensor_status"] == "unknown"
    assert set(data["key_state"]) >= {
        "新2クラ",
        "旧2クラ",
        "1クラ",
        "共用倉庫",
        "共同倉庫",
    }


async def test_apply_sensor_state_reports_unknown_target(bot):
    cog = bot.get_cog("KeyCog")

    result = await cog.apply_sensor_state(
        "存在しない部屋", present=True, status="ok", at=get_iso_now()
    )

    assert result.target_found is False
    assert result.changed is False


async def test_apply_sensor_state_keeps_state_on_status_only_update(bot):
    cog = bot.get_cog("KeyCog")
    await cog.apply_sensor_state(KEY_ROOM, present=True, status="ok", at=get_iso_now())

    result = await cog.apply_sensor_state(
        KEY_ROOM, present=None, status="uncertain", at=get_iso_now()
    )

    room = cog.key_state[KEY_ROOM]
    assert result.changed is False
    assert room["physical_present"] is True
    assert room["sensor_status"] == "uncertain"


async def test_rooms_come_from_config(bot, state_store, tmp_path):
    """config.json の key_rooms を変えると、対象部屋もそれに従う。"""
    bot.config.save({"key_rooms": ["部室"], "channels": {"key": 1, "car": 2}})
    cog = bot.get_cog("KeyCog")

    cog.sync_rooms()
    result = await cog.apply_sensor_state(
        "部室", present=True, status="ok", at=get_iso_now()
    )

    assert result.target_found is True
    # パネルの選択肢は config.json の部屋だけになる（既存データは消さない）
    assert cog.rooms == ["部室"]
