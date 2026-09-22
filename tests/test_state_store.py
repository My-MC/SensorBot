"""StateStore のテスト（排他制御と永続化）。"""

import asyncio
import json

import pytest

import core.state
from core.state import StateStore, create_state_store


def test_save_creates_parent_directory(tmp_path):
    store = StateStore(tmp_path / "data" / "state.json")

    store.save({"key_state": {}})

    assert store.path.exists()
    assert json.loads(store.path.read_text()) == {"key_state": {}}


def test_load_returns_empty_dict_when_missing(tmp_path):
    store = StateStore(tmp_path / "nothing" / "state.json")

    assert store.load() == {}


def test_corrupted_state_file_falls_back_to_empty(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{not json")

    assert StateStore(path).load() == {}


def test_legacy_state_file_is_migrated(tmp_path, monkeypatch):
    legacy = tmp_path / "legacy" / "state.json"
    legacy.parent.mkdir(parents=True)
    legacy.write_text(
        json.dumps({"key_state": {"新2クラ": {"locked": False, "owner": "UserA"}}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(core.state, "LEGACY_STATE_PATH", legacy)
    store = StateStore(tmp_path / "data" / "state.json")

    data = store.load()

    assert data["key_state"]["新2クラ"]["owner"] == "UserA"
    # 移行後のファイルが新パスに作られる
    assert (
        json.loads(store.path.read_text())["key_state"]["新2クラ"]["owner"] == "UserA"
    )


def test_legacy_migration_is_skipped_when_new_path_is_the_legacy_path(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(core.state, "LEGACY_STATE_PATH", tmp_path / "state.json")
    store = StateStore(tmp_path / "state.json")

    assert store.load() == {}


async def test_update_applies_mutator_and_persists(tmp_path):
    store = StateStore(tmp_path / "state.json")

    def _mutate(state):
        state.setdefault("counter", 0)
        state["counter"] += 1

    await store.update(_mutate)
    state = await store.update(_mutate)

    assert state["counter"] == 2
    assert json.loads(store.path.read_text())["counter"] == 2


async def test_write_section_replaces_only_that_section(tmp_path):
    store = StateStore(tmp_path / "state.json")
    await store.update(lambda state: state.update({"a": 1, "b": 2}))

    await store.write_section("a", 99)

    assert store.load() == {"a": 99, "b": 2}


async def test_update_section_merges_within_the_section(tmp_path):
    store = StateStore(tmp_path / "state.json")
    await store.update(lambda state: state.update({"panels": {"key": {"id": 1}}}))

    def _mutate(panels):
        panels["car"] = {"id": 2}

    await store.update_section("panels", _mutate)

    assert store.load() == {"panels": {"key": {"id": 1}, "car": {"id": 2}}}


async def test_concurrent_updates_do_not_corrupt_the_file(tmp_path):
    store = StateStore(tmp_path / "state.json")

    def _mutate(state):
        state.setdefault("keys", [])
        state["keys"].append(len(state["keys"]))

    await asyncio.gather(*(store.update(_mutate) for _ in range(20)))

    state = json.loads(store.path.read_text())
    # 読み込み→書き込みが lock で直列化されるため、全ての更新が失われずに残る
    assert state["keys"] == list(range(20))


def test_create_state_store_uses_env(tmp_path, monkeypatch):
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "custom.json"))

    store = create_state_store()

    assert store.path == tmp_path / "custom.json"


def test_create_state_store_defaults_to_data_dir(monkeypatch):
    monkeypatch.delenv("STATE_FILE", raising=False)

    store = create_state_store()

    assert store.path == core.state.DEFAULT_STATE_PATH
    assert str(store.path) == "data/state.json"


@pytest.mark.parametrize("path", ["/app/data/state.json", "data/state.json"])
def test_store_accepts_posix_paths(path):
    assert str(StateStore(path).path) == path
