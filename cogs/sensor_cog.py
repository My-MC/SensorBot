"""センサー装置の状態を Discord UI から確認する Cog。"""

import os

import discord
from discord import app_commands
from discord.ext import commands

from consts import COLOR_OK, COLOR_WARNING
from core.labels import status_label
from core.utils import format_relative
from sensor.models import SensorApiSettings

STATE_LABELS = {
    "present": "鍵あり",
    "absent": "鍵なし",
    "uncertain": "判定不能",
    "unknown": "不明",
}


class SensorCog(commands.Cog):
    """`/sensor status` で装置ごとの最終受信・判定状態を表示する。"""

    def __init__(self, bot):
        self.bot = bot

    @staticmethod
    def build_device_summary(device, record: dict) -> str:
        lines = [
            (
                f"状態: {STATE_LABELS.get(record.get('state'), '未観測')}"
                f"（{status_label(record.get('status'))}）"
            ),
            f"最終受信: {format_relative(record.get('last_seen_at'))}",
        ]
        details = []
        if record.get("rssi_dbm") is not None:
            details.append(f"RSSI: {record['rssi_dbm']} dBm")
        if record.get("firmware"):
            details.append(f"FW: {record['firmware']}")
        if details:
            lines.append(" / ".join(details))
        if not os.getenv(device.api_key_env, ""):
            lines.append(f"⚠️ 環境変数 {device.api_key_env} が未設定です")
        return "\n".join(lines)

    def build_embed(self) -> discord.Embed:
        settings = SensorApiSettings.model_validate(self.bot.config.sensor_api_config())
        records = self.bot.state_store.load().get("sensor_devices", {})
        if not isinstance(records, dict):
            records = {}

        description = (
            "センサー API は有効です。"
            if settings.enabled
            else "⚠️ センサー API は無効です（`config.json` の `sensor_api.enabled`）。"
        )
        if not settings.devices:
            description += "\n装置が未登録です（`sensor_api.devices`）。"

        problems = [
            device_id
            for device_id, device in settings.devices.items()
            if not os.getenv(device.api_key_env, "")
            or records.get(device_id, {}).get("status") in ("stale", "uncertain")
        ]
        embed = discord.Embed(
            title="📡 センサー装置の状態",
            description=description,
            color=COLOR_WARNING if problems else COLOR_OK,
        )
        for device_id, device in settings.devices.items():
            record = records.get(device_id, {})
            embed.add_field(
                name=f"{device_id} → {device.target_name}",
                value=self.build_device_summary(device, record),
                inline=True,
            )
        return embed

    group = app_commands.Group(name="sensor", description="鍵センサーの状態")

    @group.command(name="status", description="センサー装置の状態を確認します")
    @app_commands.guild_only()
    async def sensor_status(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(
            embed=self.build_embed(), ephemeral=True
        )


async def setup(bot):
    await bot.add_cog(SensorCog(bot))
