"""JSON ファイル I/O・日時フォーマット・チャンネル送信の共通ヘルパー。"""

import datetime
import json
import os
from pathlib import Path

import discord


def get_datetime_now() -> str:
    """現在日時を日本語表記で返す。"""
    return (
        datetime.datetime.now(tz=datetime.UTC)
        .astimezone()
        .strftime("%Y年%m月%d日 %H:%M:%S")
    )


def get_iso_now() -> str:
    """現在日時をタイムゾーン付き ISO 8601 で返す。"""
    return (
        datetime.datetime.now(tz=datetime.UTC)
        .astimezone()
        .isoformat(timespec="seconds")
    )


def parse_iso(value: str | None) -> datetime.datetime | None:
    """state に保存された ISO 8601 文字列を datetime に戻す。"""
    if not value:
        return None
    try:
        return datetime.datetime.fromisoformat(value)
    except ValueError:
        return None


def format_relative(value: str | None, fallback: str = "未受信") -> str:
    """Discord の相対タイムスタンプ（例: 3分前）として表示する。"""
    parsed = parse_iso(value)
    if parsed is None:
        return fallback
    return discord.utils.format_dt(parsed, "R")


def read_json(path: Path) -> dict | None:
    """JSON ファイルを読む（存在しない・壊れている場合は None）。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, json.JSONDecodeError) as e:
        print(f"[{get_datetime_now()}] {path} の読み込みに失敗しました: {e}")
        return None
    return data if isinstance(data, dict) else None


def write_json(path: Path, data: dict) -> None:
    """一時ファイル経由でアトミックに書き込む。"""
    tmp_file = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)
        os.replace(tmp_file, path)
    except OSError as e:
        print(f"[{get_datetime_now()}] {path} の保存に失敗しました: {e}")


async def send_log_message(bot, channel_id: int | None, message: str) -> bool:
    """ログチャンネルへ送信し、送信できたかどうかを返す。

    チャンネル未設定・送信失敗でも例外にせず、標準出力へ残して false を返す。
    """
    log_channel = bot.get_channel(channel_id) if channel_id else None
    if log_channel is None:
        print(f"[{get_datetime_now()}] 通知先が未設定のため出力のみ: {message}")
        return False

    try:
        await log_channel.send(message)
    except discord.HTTPException as e:
        print(
            f"[{get_datetime_now()}] 通知の送信に失敗しました (channel {channel_id}): {e}"
        )
        return False
    return True
