"""CarCog のセンサー連携テスト（申告状態との分離・通知文言）。"""

from conftest import CAR_DEVICE_ID, CAR_NAME, CAR_TOKEN, post_event

from core.utils import get_iso_now


async def test_take_out_without_declaration_warns(client, channel):
    await post_event(
        client, state="present", device_id=CAR_DEVICE_ID, api_key=CAR_TOKEN
    )  # 初回観測（無通知）

    response = await post_event(
        client, state="absent", device_id=CAR_DEVICE_ID, api_key=CAR_TOKEN
    )

    assert response.json()["changed"] is True
    assert len(channel.messages) == 1
    assert channel.messages[0].startswith(
        f"⚠️ {CAR_NAME}の鍵が持ち出されましたが、Bot上では使用開始が登録されていません。"
    )


async def test_take_out_with_declared_user_includes_name(client, bot, channel):
    cog = bot.get_cog("CarCog")
    cog.used_buttons["clipper"] = {"user_id": 1, "user_name": "UserA"}
    await cog.save_car_state()

    await post_event(
        client, state="present", device_id=CAR_DEVICE_ID, api_key=CAR_TOKEN
    )
    await post_event(client, state="absent", device_id=CAR_DEVICE_ID, api_key=CAR_TOKEN)

    assert channel.messages[0].startswith(f"🚗 {CAR_NAME}の鍵が持ち出されました")
    assert "申告上の利用者: UserA" in channel.messages[0]


async def test_return_while_still_in_use_warns(client, bot, channel):
    cog = bot.get_cog("CarCog")
    cog.used_buttons["clipper"] = {"user_id": 1, "user_name": "UserA"}
    await cog.save_car_state()

    await post_event(
        client, state="present", device_id=CAR_DEVICE_ID, api_key=CAR_TOKEN
    )
    await post_event(client, state="absent", device_id=CAR_DEVICE_ID, api_key=CAR_TOKEN)
    await post_event(
        client, state="present", device_id=CAR_DEVICE_ID, api_key=CAR_TOKEN
    )

    assert channel.messages[1].startswith(
        f"⚠️ {CAR_NAME}の鍵が置かれましたが、Bot上では使用終了が登録されていません。"
    )
    assert "申告上の利用者: UserA" in channel.messages[1]


async def test_sensor_never_creates_user_information(client, bot, state_store):
    await post_event(
        client, state="present", device_id=CAR_DEVICE_ID, api_key=CAR_TOKEN
    )
    await post_event(client, state="absent", device_id=CAR_DEVICE_ID, api_key=CAR_TOKEN)
    await post_event(
        client, state="present", device_id=CAR_DEVICE_ID, api_key=CAR_TOKEN
    )

    data = state_store.load()
    # 申告状態（used_buttons）はセンサーイベントで変化しない
    cog = bot.get_cog("CarCog")
    assert cog.used_buttons == {"clipper": None, "caravan": None}
    assert "car_state" not in data  # 申告が無いのでまだ永続化されていない

    # 物理状態から利用者情報を生成しない
    sensor_state = data["car_sensor_state"]["clipper"]
    assert sensor_state["physical_key_present"] is True
    assert sensor_state["sensor_status"] == "ok"
    assert "user_id" not in sensor_state
    assert "user_name" not in sensor_state


async def test_physical_state_is_separate_from_used_buttons(client, bot, state_store):
    cog = bot.get_cog("CarCog")
    cog.used_buttons["caravan"] = {"user_id": 7, "user_name": "UserC"}
    await cog.save_car_state()

    await post_event(
        client, state="present", device_id=CAR_DEVICE_ID, api_key=CAR_TOKEN
    )
    await post_event(client, state="absent", device_id=CAR_DEVICE_ID, api_key=CAR_TOKEN)

    data = state_store.load()
    # 物理状態はクリッパーのみ更新され、キャラバンは未観測のまま
    assert data["car_sensor_state"]["clipper"]["physical_key_present"] is False
    assert data["car_sensor_state"]["caravan"]["physical_key_present"] is None
    # 申告状態は影響を受けない
    assert data["car_state"]["caravan"] == {
        "user_id": 7,
        "user_name": "UserC",
    }
    assert data["car_state"]["clipper"] is None


async def test_apply_sensor_state_reports_unknown_target(bot):
    cog = bot.get_cog("CarCog")

    result = await cog.apply_sensor_state(
        "存在しない車", present=True, status="ok", at=get_iso_now()
    )

    assert result.target_found is False


async def test_has_target_matches_declared_car_names(bot):
    cog = bot.get_cog("CarCog")

    assert cog.has_target(CAR_NAME) is True
    assert cog.has_target("キャラバン") is True
    assert cog.has_target("クリッパー2") is False
