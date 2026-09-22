"""Sensor API のテスト（認証・検証・重複排除・障害時挙動）。"""

import asyncio
import json

import httpx
import pytest
from conftest import (
    CAR_DEVICE_ID,
    CAR_TOKEN,
    KEY_DEVICE_ID,
    KEY_TOKEN,
    SENSOR_CONFIG,
    backdate_last_seen,
    build_bot,
    event_payload,
    post_event,
    sensor_headers,
)

from core.state import StateStore
from sensor.api import create_app
from sensor.models import SensorApiSettings


def _client_for(app) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    )


async def test_healthz(client):
    response = await client.get("/healthz")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["bot_ready"] is True
    assert body["devices"] == 2


async def test_first_observation_is_adopted_without_notification(client, channel):
    response = await post_event(client, state="present")

    assert response.status_code == 200
    assert response.json() == {
        "ok": True,
        "changed": True,
        "discord_notified": False,
        "reason": "first_observation",
    }
    assert channel.messages == []


async def test_state_change_notifies_once_and_duplicates_are_suppressed(
    client, channel
):
    await post_event(client, state="present")  # 初回観測（無通知）

    taken = await post_event(client, state="absent")
    assert taken.status_code == 200
    assert taken.json() == {"ok": True, "changed": True, "discord_notified": True}
    assert len(channel.messages) == 1
    assert "新2クラの鍵が持ち出されました" in channel.messages[0]

    duplicate = await post_event(client, state="absent")
    assert duplicate.json() == {
        "ok": True,
        "changed": False,
        "reason": "state_unchanged",
    }
    assert len(channel.messages) == 1

    returned = await post_event(client, state="present")
    assert returned.json() == {"ok": True, "changed": True, "discord_notified": True}
    assert len(channel.messages) == 2
    assert "新2クラの鍵が置かれました" in channel.messages[1]


async def test_invalid_api_key_is_rejected(client, channel):
    response = await post_event(client, state="present", api_key="wrong-token")

    assert response.status_code == 401
    assert response.json()["detail"] == "invalid_api_key"
    assert channel.messages == []


async def test_missing_api_key_is_rejected(client):
    response = await client.post(
        "/api/v1/sensor-events",
        json=event_payload(),
        headers={"X-Device-ID": KEY_DEVICE_ID},
    )

    assert response.status_code == 401


async def test_unknown_device_is_rejected(client):
    response = await post_event(client, state="present", device_id="unknown-device")

    assert response.status_code == 404
    assert response.json()["detail"] == "unknown_device"


async def test_unconfigured_api_key_env_never_authenticates(client, monkeypatch):
    monkeypatch.delenv("SENSOR_KEY_NEW2_TOKEN")

    # 空の API キーで認証が通ってしまわないこと
    response = await post_event(client, state="present", api_key="")

    assert response.status_code == 401


async def test_unknown_target_name_is_rejected(bot, make_client):
    config = {
        **SENSOR_CONFIG,
        "devices": {
            KEY_DEVICE_ID: {
                "target_type": "key",
                "target_name": "存在しない部屋",
                "api_key_env": "SENSOR_KEY_NEW2_TOKEN",
            }
        },
    }
    async with make_client(bot, config) as http_client:
        response = await post_event(http_client, state="present")

    assert response.status_code == 404
    assert response.json()["detail"] == "unknown_target"


async def test_malformed_json_is_rejected(client):
    response = await client.post(
        "/api/v1/sensor-events",
        content=b"{not json",
        headers={**sensor_headers(), "Content-Type": "application/json"},
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    "payload",
    [
        {"event": "state_change"},  # state 欠落
        {"event": "bogus", "state": "present"},  # event が不正
        {"event": "state_change", "state": "bogus"},  # state が不正
        {"event": "state_change", "state": "present", "loadcell": {"raw": "abc"}},
    ],
)
async def test_invalid_body_is_rejected(client, payload):
    response = await client.post(
        "/api/v1/sensor-events", json=payload, headers=sensor_headers()
    )

    assert response.status_code == 422


async def test_missing_device_id_header_is_rejected(client):
    response = await client.post(
        "/api/v1/sensor-events",
        json=event_payload(),
        headers={"X-API-Key": KEY_TOKEN},
    )

    assert response.status_code == 422


async def test_key_cog_unavailable_returns_503_and_keeps_state(
    tmp_path, channel, config_store, api_keys
):
    state_store = StateStore(tmp_path / "data" / "state.json")
    bot = build_bot(state_store, config_store, channel, with_key=False)
    app = create_app(bot, SensorApiSettings.model_validate(SENSOR_CONFIG))

    async with _client_for(app) as http_client:
        response = await post_event(http_client, state="present")

    assert response.status_code == 503
    assert response.json()["detail"] == "cog_unavailable"
    assert channel.messages == []
    # 503 のときはイベント由来の状態を書き込まない（Arduino の再送で収束させる）
    assert state_store.load().get("sensor_devices", {}) == {}


async def test_car_cog_unavailable_returns_503(
    tmp_path, channel, config_store, api_keys
):
    state_store = StateStore(tmp_path / "data" / "state.json")
    bot = build_bot(state_store, config_store, channel, with_car=False)
    app = create_app(bot, SensorApiSettings.model_validate(SENSOR_CONFIG))

    async with _client_for(app) as http_client:
        response = await post_event(
            http_client,
            state="present",
            device_id=CAR_DEVICE_ID,
            api_key=CAR_TOKEN,
        )

    assert response.status_code == 503


async def test_discord_send_failure_still_persists_state(client, bot, channel):
    await post_event(client, state="present")  # 初回観測
    channel.fail = True

    response = await post_event(client, state="absent")

    assert response.status_code == 200
    assert response.json() == {"ok": True, "changed": True, "discord_notified": False}
    # 送信に失敗しても物理状態は保存される（同じ状態の再送では通知が重複しない）
    key_state = bot.state_store.load()["key_state"]["新2クラ"]
    assert key_state["physical_present"] is False


async def test_concurrent_duplicate_posts_notify_once(client, channel):
    await post_event(client, state="present")  # 初回観測

    responses = await asyncio.gather(
        post_event(client, state="absent"),
        post_event(client, state="absent"),
    )

    changed = [r.json() for r in responses if r.json()["changed"]]
    assert len(changed) == 1
    assert len(channel.messages) == 1


async def test_state_restored_after_restart(
    state_store, config_store, channel, make_client
):
    async with make_client(
        build_bot(state_store, config_store, channel)
    ) as http_client:
        await post_event(http_client, state="present")
        await post_event(http_client, state="absent")
    assert len(channel.messages) == 1

    # 再起動相当: 同じ state ファイルから新しい Cog / サービスを作る
    restarted = build_bot(StateStore(state_store.path), config_store, channel)
    async with make_client(restarted) as http_client:
        response = await post_event(http_client, state="absent")

    assert response.json() == {
        "ok": True,
        "changed": False,
        "reason": "state_unchanged",
    }
    assert len(channel.messages) == 1


async def test_uncertain_keeps_physical_state_and_stays_quiet(client, bot, channel):
    await post_event(client, state="present")
    await post_event(client, state="absent")  # 通知 1 件

    response = await post_event(client, state="uncertain")

    assert response.json() == {"ok": True, "changed": False, "reason": "uncertain"}
    assert len(channel.messages) == 1
    key_state = bot.state_store.load()["key_state"]["新2クラ"]
    assert key_state["physical_present"] is False
    assert key_state["sensor_status"] == "uncertain"

    # 物理状態は変わっていないので、同じ absent を再送しても通知しない
    again = await post_event(client, state="absent")
    assert again.json()["changed"] is False


async def test_disagreement_notifies_once_per_episode(client, channel):
    await post_event(client, state="present")  # 初回観測（無通知）

    first = await post_event(client, event="sensor_disagreement", state="uncertain")
    assert first.json() == {
        "ok": True,
        "changed": False,
        "discord_notified": True,
        "reason": "sensor_disagreement",
    }
    second = await post_event(client, event="sensor_disagreement", state="uncertain")
    assert second.json()["discord_notified"] is False
    assert len(channel.messages) == 1
    assert "不一致状態" in channel.messages[0]

    # 通常状態へ収束すると、次のエピソードは再び通知される
    await post_event(client, state="present")
    third = await post_event(client, event="sensor_disagreement", state="uncertain")
    assert third.json()["discord_notified"] is True
    assert len(channel.messages) == 2


async def test_heartbeat_does_not_notify_when_unchanged(client, bot, channel):
    await post_event(client, state="present")

    response = await post_event(client, event="heartbeat", state="present")

    assert response.json() == {"ok": True, "changed": False, "reason": "heartbeat"}
    assert channel.messages == []
    record = bot.state_store.load()["sensor_devices"][KEY_DEVICE_ID]
    assert record["last_event"] == "heartbeat"
    assert record["last_seen_at"] is not None


async def test_heartbeat_reconciles_missed_state_change(client, channel):
    await post_event(client, state="present")
    await post_event(client, state="absent")  # 通知 1 件

    # state_change を取りこぼした想定で heartbeat が新しい状態を運んでくる
    response = await post_event(client, event="heartbeat", state="present")

    assert response.json() == {
        "ok": True,
        "changed": True,
        "discord_notified": True,
        "reason": "heartbeat",
    }
    assert len(channel.messages) == 2


async def test_stale_watchdog_notifies_once_and_recovers(
    bot, channel, state_store, api_keys
):
    settings = SensorApiSettings.model_validate(
        {**SENSOR_CONFIG, "stale_timeout_sec": 60}
    )
    app = create_app(bot, settings)
    service = app.state.service

    async with _client_for(app) as http_client:
        await post_event(http_client, state="present")  # 初回観測（無通知）
        await backdate_last_seen(state_store)

        assert await service.check_stale_devices() == [KEY_DEVICE_ID]
        assert len(channel.messages) == 1
        assert "応答がありません" in channel.messages[0]

        # 2 回目のチェックでは通知しない
        assert await service.check_stale_devices() == []
        assert len(channel.messages) == 1

        # 受信が再開したら復旧通知が 1 回だけ出る
        await post_event(http_client, event="heartbeat", state="present")
        assert len(channel.messages) == 2
        assert "復旧しました" in channel.messages[1]

    key_state = state_store.load()["key_state"]["新2クラ"]
    assert key_state["sensor_status"] == "ok"
    # stale にしても物理状態は保持される
    assert key_state["physical_present"] is True


async def test_stale_watchdog_disabled(bot, channel, state_store):
    settings = SensorApiSettings.model_validate(
        {**SENSOR_CONFIG, "stale_timeout_sec": 0}
    )
    app = create_app(bot, settings)

    def _mutate(state: dict) -> None:
        state["sensor_devices"] = {
            KEY_DEVICE_ID: {"last_seen_at": "2000-01-01T00:00:00+09:00"}
        }

    await state_store.update(_mutate)

    assert await app.state.service.check_stale_devices() == []
    assert channel.messages == []


async def test_state_file_is_valid_json_after_events(client, state_store):
    await post_event(client, state="present")
    await post_event(client, state="absent")
    await post_event(client, event="sensor_disagreement", state="uncertain")

    data = json.loads(state_store.path.read_text())

    # KeyCog のセクションとデバイス記録が書かれている（car_* は車のイベントでのみ書かれる）
    assert set(data) >= {"key_state", "sensor_devices"}
    assert data["sensor_devices"][KEY_DEVICE_ID]["state"] == "uncertain"
