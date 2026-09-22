"""config.json の読み書き。

通知チャンネルなどは Discord UI（/setup）から更新する。
API キーは config.json には置かず、環境変数名だけを保持する。
"""

import asyncio
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.utils import read_json, write_json

DEFAULT_CONFIG_PATH = Path("config.json")

# 既定の鍵管理対象。config.json の key_rooms で変更できる。
DEFAULT_KEY_ROOMS = ["新2クラ", "旧2クラ", "1クラ", "共用倉庫", "共同倉庫"]
# 既定の車両。config.json の cars で変更できる（キーは state.json の識別子）。
DEFAULT_CARS = {"clipper": "クリッパー", "caravan": "キャラバン"}

# 通知先チャンネルの種類（/setup で設定する）
CHANNEL_KINDS = ("key", "car")


def default_config() -> dict:
    """既定の config.json（ファイルが無い場合に使う）。"""
    return {
        "channels": {kind: 0 for kind in CHANNEL_KINDS},
        "key_rooms": list(DEFAULT_KEY_ROOMS),
        "cars": dict(DEFAULT_CARS),
        "sensor_api": {
            "enabled": False,
            "host": "0.0.0.0",
            "port": 8080,
            "stale_timeout_sec": 300,
            "devices": {},
        },
    }


def _as_channel_id(value: Any) -> int:
    try:
        return max(int(value), 0)
    except (TypeError, ValueError):
        return 0


def _as_name_map(value: Any, fallback: dict[str, str]) -> dict[str, str]:
    if not isinstance(value, dict) or not value:
        return dict(fallback)
    return {str(key): str(name) for key, name in value.items()}


def normalize_config(data: dict) -> dict:
    """既定値を補い、壊れた値を安全な値へ直す（未知のキーは保持する）。"""
    config = dict(data)

    channels = config.get("channels")
    channels = channels if isinstance(channels, dict) else {}
    config["channels"] = {
        kind: _as_channel_id(channels.get(kind)) for kind in CHANNEL_KINDS
    }

    rooms = config.get("key_rooms")
    config["key_rooms"] = (
        [str(room) for room in rooms if str(room)]
        if isinstance(rooms, list) and rooms
        else list(DEFAULT_KEY_ROOMS)
    )

    config["cars"] = _as_name_map(config.get("cars"), DEFAULT_CARS)

    sensor_api = config.get("sensor_api")
    if not isinstance(sensor_api, dict):
        sensor_api = {}
    # 既定値（host / port / stale_timeout_sec / devices）を補う
    config["sensor_api"] = {**default_config()["sensor_api"], **sensor_api}

    return config


class ConfigStore:
    """config.json を読み書きする（書き込みはアトミック、I/O は別スレッド）。"""

    def __init__(self, path: str | os.PathLike[str] = DEFAULT_CONFIG_PATH):
        self.path = Path(path)
        self._lock = asyncio.Lock()

    def load(self) -> dict:
        return normalize_config(read_json(self.path) or {})

    def save(self, config: dict) -> None:
        write_json(self.path, config)

    async def update(self, mutator: Callable[[dict], Any]) -> dict:
        async with self._lock:
            config = self.load()
            mutator(config)
            await asyncio.to_thread(self.save, config)
            return config

    async def set_channel(self, kind: str, channel_id: int) -> dict:
        """通知先チャンネルを保存する（/setup の ChannelSelect から呼ぶ）。"""

        def _set(config: dict) -> None:
            config["channels"][kind] = int(channel_id)

        return await self.update(_set)

    def get_channel_id(self, kind: str) -> int:
        return self.load()["channels"].get(kind, 0)

    def get_key_rooms(self) -> list[str]:
        return self.load()["key_rooms"]

    def get_cars(self) -> dict[str, str]:
        return self.load()["cars"]

    def sensor_api_config(self) -> dict:
        return self.load()["sensor_api"]


def create_config_store() -> ConfigStore:
    """$CONFIG_FILE（既定: config.json）で store を作る。"""
    return ConfigStore(os.getenv("CONFIG_FILE") or DEFAULT_CONFIG_PATH)
