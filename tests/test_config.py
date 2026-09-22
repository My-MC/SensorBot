"""ConfigStore のテスト（/setup から更新される設定の正規化と保存）。"""

import json

import core.config
from core.config import (
    DEFAULT_CARS,
    DEFAULT_KEY_ROOMS,
    ConfigStore,
    create_config_store,
)


def test_missing_file_falls_back_to_defaults(tmp_path):
    store = ConfigStore(tmp_path / "config.json")

    config = store.load()

    assert config["channels"] == {"key": 0, "car": 0}
    assert config["key_rooms"] == DEFAULT_KEY_ROOMS
    assert config["cars"] == DEFAULT_CARS
    assert config["sensor_api"]["devices"] == {}


def test_corrupted_file_falls_back_to_defaults(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{not json")

    assert ConfigStore(path).load()["key_rooms"] == DEFAULT_KEY_ROOMS


def test_unknown_keys_are_preserved(tmp_path):
    store = ConfigStore(tmp_path / "config.json")
    store.save({"sensor_api": {"devices": {"dev-1": {"target_name": "新2クラ"}}}})

    config = store.load()

    assert config["sensor_api"]["devices"]["dev-1"]["target_name"] == "新2クラ"


def test_broken_values_are_normalized(tmp_path):
    store = ConfigStore(tmp_path / "config.json")
    store.save(
        {
            "channels": {"key": "abc", "car": None},
            "key_rooms": [],
            "cars": {},
        }
    )

    config = store.load()

    assert config["channels"] == {"key": 0, "car": 0}
    assert config["key_rooms"] == DEFAULT_KEY_ROOMS
    assert config["cars"] == DEFAULT_CARS


def test_key_rooms_and_cars_can_be_overridden(tmp_path):
    store = ConfigStore(tmp_path / "config.json")
    store.save({"key_rooms": ["部室", "倉庫"], "cars": {"clipper": "クリッパー2"}})

    config = store.load()

    assert config["key_rooms"] == ["部室", "倉庫"]
    assert config["cars"] == {"clipper": "クリッパー2"}


async def test_set_channel_persists_only_that_channel(tmp_path):
    store = ConfigStore(tmp_path / "config.json")
    await store.set_channel("key", 123)
    await store.set_channel("car", 456)

    assert store.get_channel_id("key") == 123
    assert store.get_channel_id("car") == 456
    saved = json.loads(store.path.read_text())
    assert saved["channels"]["key"] == 123


async def test_update_keeps_sensor_devices(tmp_path):
    store = ConfigStore(tmp_path / "config.json")
    store.save({"sensor_api": {"devices": {"dev-1": {"target_name": "新2クラ"}}}})

    await store.set_channel("key", 1)

    assert store.load()["sensor_api"]["devices"]["dev-1"]["target_name"] == "新2クラ"


def test_create_config_store_uses_env(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_FILE", str(tmp_path / "custom.json"))

    store = create_config_store()

    assert store.path == tmp_path / "custom.json"


def test_create_config_store_defaults_to_cwd(monkeypatch):
    monkeypatch.delenv("CONFIG_FILE", raising=False)

    store = create_config_store()

    assert store.path == core.config.DEFAULT_CONFIG_PATH
    assert str(store.path) == "config.json"
