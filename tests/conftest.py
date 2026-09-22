"""共有フィクスチャ: 隔離した state/config、実 Cog を載せた Bot の代役、ASGI クライアント。"""

import datetime
from contextlib import asynccontextmanager
from pathlib import Path

import discord
import httpx
import pytest

from cogs.car_cog import CarCog
from cogs.key_cog import KeyCog
from core.config import ConfigStore
from core.state import StateStore
from sensor.api import create_app
from sensor.models import SensorApiSettings

# テストで使う識別子は実運用の config.json.example と同じ形にする
KEY_DEVICE_ID = "key-new2-01"
CAR_DEVICE_ID = "key-clipper-01"
KEY_ROOM = "新2クラ"
CAR_NAME = "クリッパー"
KEY_TOKEN = "test-key-token"
CAR_TOKEN = "test-car-token"

KEY_CHANNEL_ID = 1
CAR_CHANNEL_ID = 2
ORIGINAL_RESPONSE_ID = 5000

SENSOR_CONFIG = {
    "enabled": True,
    "stale_timeout_sec": 300,
    "devices": {
        KEY_DEVICE_ID: {
            "target_type": "key",
            "target_name": KEY_ROOM,
            "api_key_env": "SENSOR_KEY_NEW2_TOKEN",
        },
        CAR_DEVICE_ID: {
            "target_type": "car",
            "target_name": CAR_NAME,
            "api_key_env": "SENSOR_CLIPPER_TOKEN",
        },
    },
}


class FakeHTTPResponse:
    """discord.HTTPException に渡すレスポンスの代役。"""

    def __init__(self, status: int = 500, reason: str = "Internal Server Error"):
        self.status = status
        self.reason = reason


class FakeMessage:
    """送信されたメッセージ（パネル位置の記録用に id と channel を持つ）。"""

    def __init__(
        self,
        channel: "RecordingChannel",
        message_id: int,
        content: str | None = None,
        embed: discord.Embed | None = None,
        view: discord.ui.View | None = None,
    ):
        self.channel = channel
        self.id = message_id
        self.content = content
        self.embed = embed
        self.view = view


class FakePartialMessage:
    """channel.get_partial_message() の戻り値（edit のみ記録する）。"""

    def __init__(self, channel: "RecordingChannel", message_id: int):
        self.channel = channel
        self.id = message_id

    async def edit(self, *, content=None, embed=None, view=None):
        if self.channel.fail:
            raise discord.HTTPException(FakeHTTPResponse(), "panel edit failure")
        self.channel.edits.append(
            {"message_id": self.id, "content": content, "embed": embed, "view": view}
        )


class ChannelLog:
    """チャンネルをまたいで送信内容を集約するログ（テストの検証対象）。"""

    def __init__(self):
        self.messages: list[str | None] = []
        self.sent: list[FakeMessage] = []
        self.edits: list[dict] = []
        self.fail = False
        self._next_id = 1000

    def allocate_id(self) -> int:
        self._next_id += 1
        return self._next_id


class RecordingChannel:
    """Discord チャンネルの代役。送信内容は共有ログへ記録し、失敗を注入できる。"""

    def __init__(self, channel_id: int = KEY_CHANNEL_ID, log: ChannelLog | None = None):
        self.id = channel_id
        self.mention = f"<#{channel_id}>"
        self.log = log or ChannelLog()

    @property
    def messages(self) -> list[str | None]:
        return self.log.messages

    @property
    def sent(self) -> list[FakeMessage]:
        return self.log.sent

    @property
    def edits(self) -> list[dict]:
        return self.log.edits

    @property
    def fail(self) -> bool:
        return self.log.fail

    @fail.setter
    def fail(self, value: bool) -> None:
        self.log.fail = value

    async def send(self, content=None, **kwargs):
        if self.log.fail:
            raise discord.HTTPException(FakeHTTPResponse(), "sensor send failure")
        message = FakeMessage(self, self.log.allocate_id(), content, **kwargs)
        self.log.messages.append(content)
        self.log.sent.append(message)
        return message

    def get_partial_message(self, message_id: int) -> FakePartialMessage:
        return FakePartialMessage(self, message_id)


class FakeBot:
    """実 Cog を載せた Bot の代役（Discord へは接続しない）。

    Cog が bot に要求するのは config / state_store / get_cog / get_channel
    のみなので、ここだけを実物と同じ形で提供する。
    """

    def __init__(self, state_store: StateStore, config: ConfigStore, channel):
        self.state_store = state_store
        self.config = config
        self.channel = channel
        self.channels: dict[int, RecordingChannel] = {
            KEY_CHANNEL_ID: channel,
            CAR_CHANNEL_ID: RecordingChannel(CAR_CHANNEL_ID, channel.log),
        }
        self._cogs: dict[str, object] = {}

    def register_cog(self, cog) -> None:
        self._cogs[type(cog).__name__] = cog

    def get_cog(self, name: str):
        return self._cogs.get(name)

    def get_channel(self, channel_id: int | None):
        return self.channels.get(channel_id) if channel_id else None

    def is_ready(self) -> bool:
        return True


class FakeResponse:
    """interaction.response の代役。"""

    def __init__(self):
        self.messages: list[dict] = []
        self.edits: list[dict] = []
        self._done = False

    def is_done(self) -> bool:
        return self._done

    async def send_message(self, content=None, *, embed=None, view=None, **kwargs):
        self._done = True
        self.messages.append(
            {"content": content, "embed": embed, "view": view, **kwargs}
        )

    async def edit_message(self, *, content=None, embed=None, view=None, **kwargs):
        self._done = True
        self.edits.append({"content": content, "embed": embed, "view": view, **kwargs})


class FakeFollowup:
    """interaction.followup の代役。"""

    def __init__(self):
        self.messages: list[dict] = []

    async def send(self, content=None, **kwargs):
        self.messages.append({"content": content, **kwargs})


class FakeUser:
    def __init__(
        self, user_id: int = 1, name: str = "Tester", administrator: bool = False
    ):
        self.id = user_id
        self.display_name = name
        self.mention = f"<@{user_id}>"
        self.guild_permissions = discord.Permissions(administrator=administrator)


class FakeInteraction:
    def __init__(
        self,
        user: FakeUser | None = None,
        channel: RecordingChannel | None = None,
    ):
        self.user = user or FakeUser()
        self.channel = channel or RecordingChannel()
        self.response = FakeResponse()
        self.followup = FakeFollowup()
        self.message = None

    async def original_response(self) -> FakeMessage:
        return FakeMessage(self.channel, ORIGINAL_RESPONSE_ID)


def build_bot(
    state_store: StateStore,
    config: ConfigStore,
    channel,
    *,
    with_key: bool = True,
    with_car: bool = True,
) -> FakeBot:
    """必要な Cog だけを載せた Bot の代役を作る。"""
    bot = FakeBot(state_store, config, channel)
    if with_key:
        bot.register_cog(KeyCog(bot))
    if with_car:
        bot.register_cog(CarCog(bot))
    return bot


async def run_cog_command(command, cog, interaction) -> None:
    """Cog のスラッシュコマンド本体を実行する。

    discord.py はコマンドを Cog インスタンスへ束縛してから呼び出すため、
    テストでも同じ形（binding を第 1 引数に渡す）で呼ぶ。
    """
    await command.callback(cog, interaction)


def set_select_values(select, values: list) -> None:
    """セレクトメニューの選択値を差し込む（実際は Discord から渡される値）。"""
    select._values = values


@pytest.fixture
def state_store(tmp_path: Path) -> StateStore:
    return StateStore(tmp_path / "data" / "state.json")


@pytest.fixture
def config_store(tmp_path: Path) -> ConfigStore:
    store = ConfigStore(tmp_path / "config.json")
    store.save({"channels": {"key": KEY_CHANNEL_ID, "car": CAR_CHANNEL_ID}})
    return store


@pytest.fixture
def channel() -> RecordingChannel:
    return RecordingChannel()


@pytest.fixture
def bot(state_store, config_store, channel) -> FakeBot:
    fake_bot = build_bot(state_store, config_store, channel)
    assert fake_bot.get_cog("KeyCog") is not None
    assert fake_bot.get_cog("CarCog") is not None
    return fake_bot


@pytest.fixture
def api_keys(monkeypatch):
    monkeypatch.setenv("SENSOR_KEY_NEW2_TOKEN", KEY_TOKEN)
    monkeypatch.setenv("SENSOR_CLIPPER_TOKEN", CAR_TOKEN)


@pytest.fixture
def make_client(api_keys):
    """任意の bot に対して ASGI クライアントを生成する（lifespan は実行しない）。"""

    @asynccontextmanager
    async def _factory(bot, config: dict | None = None):
        settings = SensorApiSettings.model_validate(config or SENSOR_CONFIG)
        app = create_app(bot, settings)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as http_client:
            yield http_client

    return _factory


@pytest.fixture
async def client(bot, make_client):
    async with make_client(bot) as http_client:
        yield http_client


async def backdate_last_seen(
    state_store: StateStore, minutes: int = 10, device_id: str = KEY_DEVICE_ID
) -> None:
    """stale 監視のテスト用に最終受信時刻を過去へずらす。"""
    backdated = (
        datetime.datetime.now(tz=datetime.UTC) - datetime.timedelta(minutes=minutes)
    ).isoformat(timespec="seconds")

    def _mutate(state: dict) -> None:
        state["sensor_devices"][device_id]["last_seen_at"] = backdated

    await state_store.update(_mutate)


def sensor_headers(
    device_id: str = KEY_DEVICE_ID, api_key: str = KEY_TOKEN
) -> dict[str, str]:
    return {"X-Device-ID": device_id, "X-API-Key": api_key}


def event_payload(
    state: str = "present", *, event: str = "state_change", **extra
) -> dict:
    payload = {
        "event": event,
        "state": state,
        "sequence": 1,
        "uptime_ms": 1000,
        "ir": {"detected": state == "present", "raw": 91},
        "loadcell": {"raw": -847152, "delta": 318},
        "rssi_dbm": -57,
        "firmware": "1.0.0",
    }
    payload.update(extra)
    return payload


async def post_event(
    client: httpx.AsyncClient,
    *,
    state: str = "present",
    event: str = "state_change",
    device_id: str = KEY_DEVICE_ID,
    api_key: str = KEY_TOKEN,
    **extra,
):
    return await client.post(
        "/api/v1/sensor-events",
        json=event_payload(state, event=event, **extra),
        headers=sensor_headers(device_id, api_key),
    )
