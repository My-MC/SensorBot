#!/usr/bin/env python3
"""SensorBot の起動エントリポイント。

- Discord Bot: スラッシュコマンドと Discord UI（Select / Button / ChannelSelect）
- センサー API: `sensor_api.enabled` が true のとき、FastAPI(uvicorn) を親プロセスとし
  同一イベントループで Bot をタスク起動する（既定は false）。
"""

import argparse
import asyncio
import os
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

from core.config import ConfigStore, create_config_store
from core.state import StateStore, create_state_store
from core.utils import get_datetime_now

# 環境変数を読み込む（システム環境変数を優先する）
load_dotenv(override=False)
BOT_TOKEN = os.getenv("BOT_TOKEN")
GUILD_ID = os.getenv("DISCORD_GUILD_ID")

COGS_DIR = Path("cogs")
PANEL_COGS = ("KeyCog", "CarCog")


def discover_cogs() -> list[str]:
    """cogs/ 配下の拡張をすべて読み込む対象にする。"""
    return sorted(
        f"cogs.{path.stem}"
        for path in COGS_DIR.glob("*.py")
        if not path.stem.startswith("__")
    )


class CommandTree(app_commands.CommandTree):
    """コマンド実行時の例外をログに残し、利用者にも結果を返す。"""

    async def on_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        print(f"[{get_datetime_now()}] コマンド実行に失敗しました: {error!r}")
        message = "コマンドの実行に失敗しました。時間をおいて試してください。"
        if isinstance(error, app_commands.MissingPermissions):
            message = "このコマンドを実行する権限がありません。"

        try:
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
        except discord.HTTPException as e:
            print(f"[{get_datetime_now()}] エラー応答の送信に失敗しました: {e}")


class SensorBot(commands.Bot):
    """Discord Bot 本体。設定と状態の store を Cog と Sensor API で共有する。"""

    def __init__(self, config: ConfigStore, state_store: StateStore):
        # すべてスラッシュコマンドと UI コンポーネントで完結するため
        # メッセージ内容の Intent は要求しない（最小権限）
        intents = discord.Intents.default()
        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=intents,
            tree_cls=CommandTree,
        )
        self.config = config
        self.state_store = state_store
        self._panels_refreshed = False

    async def setup_hook(self) -> None:
        """Cog のロード・常設 View の再登録・コマンド同期。"""
        for extension in discover_cogs():
            await self.load_extension(extension)
            print(f"Loaded extension: {extension}")

        for cog_name in PANEL_COGS:
            cog = self.get_cog(cog_name)
            if cog is not None:
                self.add_view(cog.create_panel_view())
                print(f"Registered persistent view: {cog_name}")

        await self.sync_commands()

    async def sync_commands(self) -> None:
        """DISCORD_GUILD_ID があればそのギルドへ即時同期、無ければグローバル同期。"""
        if GUILD_ID:
            guild = discord.Object(id=int(GUILD_ID))
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
            print(f"Synced slash commands to guild {GUILD_ID}")
        else:
            await self.tree.sync()
            print("Synced slash commands globally.")

    async def on_ready(self) -> None:
        print(f"ログインしました: {self.user} (ID: {self.user.id})")
        if not self._panels_refreshed:
            self._panels_refreshed = True
            await self.refresh_panels()

    async def refresh_panels(self) -> None:
        """再起動中に変化した状態を、投稿済みパネルへ反映する。"""
        for cog_name in PANEL_COGS:
            cog = self.get_cog(cog_name)
            if cog is not None and await cog.refresh_panel():
                print(f"Refreshed panel: {cog_name}")


async def start_bot(config: ConfigStore, state_store: StateStore) -> None:
    bot = SensorBot(config, state_store)
    async with bot:
        await bot.start(BOT_TOKEN)


async def start_bot_with_sensor_api(
    config: ConfigStore, state_store: StateStore
) -> None:
    """uvicorn を親プロセスとして起動し、lifespan から Bot をタスク起動する。"""
    from sensor.api import create_app, run_uvicorn
    from sensor.models import SensorApiSettings

    settings = SensorApiSettings.model_validate(config.sensor_api_config())
    bot = SensorBot(config, state_store)

    async def bot_startup() -> None:
        async with bot:
            await bot.start(BOT_TOKEN)

    async def bot_shutdown() -> None:
        await bot.close()

    app = create_app(bot, settings, bot_startup=bot_startup, bot_shutdown=bot_shutdown)
    print(f"Sensor API listening on {settings.host}:{settings.port}")
    await run_uvicorn(app, settings.host, settings.port)


def run_bot(config: ConfigStore) -> None:
    """Bot を起動する（センサー API が有効なら同一プロセスで待ち受ける）。"""
    state_store = create_state_store()
    if config.sensor_api_config().get("enabled"):
        asyncio.run(start_bot_with_sensor_api(config, state_store))
    else:
        asyncio.run(start_bot(config, state_store))


def main() -> None:
    parser = argparse.ArgumentParser(description="SensorBot")
    parser.add_argument(
        "command", nargs="?", choices=["run"], default="run", help="実行するコマンド"
    )
    parser.add_argument(
        "--config",
        default=None,
        help="config.json のパス（既定: $CONFIG_FILE または ./config.json）",
    )
    args = parser.parse_args()

    config = ConfigStore(args.config) if args.config else create_config_store()
    if not config.path.exists():
        print(
            f"{config.path} がありません。config.json.example をコピーして作成してください"
            "（既定値で起動し、/setup でチャンネルを設定できます）。"
        )

    if not BOT_TOKEN:
        print("BOT_TOKEN が未設定です。.env.example を参考に .env を作成してください。")
        return

    try:
        run_bot(config)
    except KeyboardInterrupt:
        print("\n停止します...")
    except discord.LoginFailure as e:
        print(
            f"Discord へのログインに失敗しました（BOT_TOKEN を確認してください）: {e}"
        )


if __name__ == "__main__":
    main()
