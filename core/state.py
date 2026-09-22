"""state.json の永続化。

Discord UI（ボタン・セレクト）と Sensor API の両方がこの store を通して
状態を更新することで、同時更新による取りこぼしを防ぐ。
"""

import asyncio
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.utils import get_datetime_now, read_json, write_json

DEFAULT_STATE_PATH = Path("data/state.json")
LEGACY_STATE_PATH = Path("state.json")


class StateStore:
    """JSON ファイルを 1 つの asyncio.Lock で直列化する store。

    lock はインスタンス固有なので、テストごとに新しい store を作れば
    イベントループの束縛が衝突しない。ファイル I/O はイベントループを
    塞がないよう別スレッドで実行する。
    """

    def __init__(self, path: str | os.PathLike[str] = DEFAULT_STATE_PATH):
        self.path = Path(path)
        self._lock = asyncio.Lock()

    def load(self) -> dict:
        """state を読み込む（以前の既定パス ./state.json があれば一度だけ移行する）。"""
        if not self.path.exists():
            if self.path != LEGACY_STATE_PATH and LEGACY_STATE_PATH.exists():
                legacy_data = read_json(LEGACY_STATE_PATH)
                if legacy_data is not None:
                    print(
                        f"[{get_datetime_now()}] {LEGACY_STATE_PATH} を "
                        f"{self.path} へ移行します"
                    )
                    self.save(legacy_data)
                    return legacy_data
            return {}

        return read_json(self.path) or {}

    def save(self, data: dict) -> None:
        """state をアトミックに書き込む。"""
        write_json(self.path, data)

    async def update(self, mutator: Callable[[dict], Any]) -> dict:
        """lock を取って mutator を適用し、保存後の state を返す。"""
        async with self._lock:
            state = await asyncio.to_thread(self.load)
            mutator(state)
            await asyncio.to_thread(self.save, state)
            return state

    async def write_section(self, section: str, value: Any) -> dict:
        """指定セクションだけを置き換える。"""

        def _set(state: dict) -> None:
            state[section] = value

        return await self.update(_set)

    async def update_section(
        self, section: str, mutator: Callable[[dict], Any]
    ) -> dict:
        """指定セクションの中身を lock 内で更新する（他セクションは保持）。"""

        def _set(state: dict) -> None:
            mutator(state.setdefault(section, {}))

        return await self.update(_set)


def create_state_store() -> StateStore:
    """$STATE_FILE（既定: data/state.json）で store を作る。"""
    return StateStore(os.getenv("STATE_FILE") or DEFAULT_STATE_PATH)
