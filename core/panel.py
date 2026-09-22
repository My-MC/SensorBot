"""Bot が投稿したパネルメッセージの記録と再描画。

パネルの位置を state.json に保存しておくことで、再起動後やセンサー
イベント発生時にも、投稿済みパネルを最新状態へ更新できる。
"""

import discord

from core.utils import get_datetime_now

PANEL_SECTION = "panels"


async def remember_panel(bot, key: str, message) -> None:
    """投稿したパネルの位置を記録する。"""

    def _mutate(panels: dict) -> None:
        panels[key] = {
            "channel_id": message.channel.id,
            "message_id": message.id,
        }

    await bot.state_store.update_section(PANEL_SECTION, _mutate)


def panel_reference(bot, key: str) -> tuple[int, int] | None:
    """保存済みパネルの (channel_id, message_id) を返す。"""
    reference = bot.state_store.load().get(PANEL_SECTION, {}).get(key)
    if not isinstance(reference, dict):
        return None

    channel_id = reference.get("channel_id")
    message_id = reference.get("message_id")
    if not isinstance(channel_id, int) or not isinstance(message_id, int):
        return None
    return channel_id, message_id


async def refresh_panel(bot, key: str, *, embed, view) -> bool:
    """保存済みパネルを最新の内容へ描き直す。

    パネルが削除済み・権限喪失などの場合は例外にせず false を返す
    （センサー処理を止めないことを優先する）。
    """
    reference = panel_reference(bot, key)
    if reference is None:
        return False

    channel = bot.get_channel(reference[0])
    if channel is None:
        return False

    try:
        message = channel.get_partial_message(reference[1])
        await message.edit(embed=embed, view=view)
    except discord.HTTPException as e:
        print(f"[{get_datetime_now()}] パネル {key} の更新に失敗しました: {e}")
        return False
    return True
