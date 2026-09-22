"""車両の鍵の使用状況（申告）と物理センサー状態を管理する Cog。"""

import discord
from discord import app_commands
from discord.ext import commands

from consts import (
    COLOR_OK,
    COLOR_WARNING,
    EMOJI_CAR,
    EMOJI_DASHING_AWAY,
    EMOJI_OK,
    GREEN,
    RED,
)
from core.labels import physical_summary
from core.panel import refresh_panel, remember_panel
from core.utils import get_datetime_now, send_log_message
from sensor.models import SensorApplyResult

PANEL_KEY = "car"

# 物理センサー由来のフィールド。used_buttons（申告状態）とは分離して管理する。
CAR_SENSOR_DEFAULTS = {
    "physical_key_present": None,
    "sensor_status": "unknown",
    "last_sensor_at": None,
}


class CarCog(commands.Cog):
    """車両の鍵の使用開始・終了（申告）と、鍵の物理的な有無を扱う。"""

    def __init__(self, bot):
        self.bot = bot
        state = self.bot.state_store.load()
        declared = state.get("car_state")
        self.used_buttons: dict[str, dict | None] = (
            declared if isinstance(declared, dict) else {}
        )
        sensor = state.get("car_sensor_state")
        self.car_sensor_state: dict[str, dict] = (
            sensor if isinstance(sensor, dict) else {}
        )
        self.sync_cars()

    # ------------------------------------------------------------------ 状態
    @property
    def cars(self) -> dict[str, str]:
        """config.json で定義された車両（キーは state.json の識別子）。"""
        return self.bot.config.get_cars()

    def sync_cars(self) -> None:
        """config.json の車両を過不足なく用意する（既存の状態は消さない）。"""
        for car_id in self.cars:
            self.used_buttons.setdefault(car_id, None)
            sensor_state = self.car_sensor_state.setdefault(car_id, {})
            for field, value in CAR_SENSOR_DEFAULTS.items():
                sensor_state.setdefault(field, value)

    def car_name(self, car_id: str) -> str:
        return self.cars.get(car_id, car_id)

    def car_id_for(self, target_name: str) -> str | None:
        for car_id, name in self.cars.items():
            if name == target_name:
                return car_id
        return None

    def has_target(self, target_name: str) -> bool:
        return self.car_id_for(target_name) is not None

    async def save_car_state(self) -> None:
        """申告状態（誰が使っているか）を永続化する。"""
        await self.bot.state_store.write_section("car_state", self.used_buttons)

    async def save_car_sensor_state(self) -> None:
        """物理状態を永続化する。"""
        await self.bot.state_store.write_section(
            "car_sensor_state", self.car_sensor_state
        )

    async def notify(self, message: str) -> bool:
        return await send_log_message(
            self.bot, self.bot.config.get_channel_id("car"), message
        )

    def notify_channel_label(self) -> str:
        channel = self.bot.get_channel(self.bot.config.get_channel_id("car"))
        return channel.mention if channel else "未設定（`/setup` で設定してください）"

    def declared_user(self, car_id: str) -> str | None:
        """Bot 上で申告されている利用者名（センサーからは生成しない）。"""
        used = self.used_buttons.get(car_id)
        return used["user_name"] if used else None

    # ------------------------------------------------------------------ センサー
    async def apply_sensor_state(
        self,
        target_name: str,
        *,
        present: bool | None,
        status: str,
        at: str,
    ) -> SensorApplyResult:
        """センサーが検出した物理状態を反映する。

        present=None は sensor_status のみ更新する（uncertain / stale など）。
        used_buttons（誰が使っているかの申告）は変更せず、センサーから
        利用者情報（user_id / user_name）を生成しない。
        """
        car_id = self.car_id_for(target_name)
        if car_id is None:
            return SensorApplyResult(target_found=False)

        sensor_state = self.car_sensor_state[car_id]
        sensor_state["sensor_status"] = status
        sensor_state["last_sensor_at"] = at

        previous = sensor_state["physical_key_present"]
        if present is None or previous == present:
            await self.save_car_sensor_state()
            await self.refresh_panel()
            return SensorApplyResult(target_found=True, previous_present=previous)

        sensor_state["physical_key_present"] = present
        await self.save_car_sensor_state()
        await self.refresh_panel()

        if previous is None:
            # 初回観測（設置直後・state.json 消失後）は通知せず採用する
            return SensorApplyResult(
                target_found=True, changed=True, first_observation=True
            )

        notified = await self.notify(
            self.build_sensor_message(target_name, present, self.declared_user(car_id))
        )
        return SensorApplyResult(
            target_found=True,
            changed=True,
            notified=notified,
            previous_present=previous,
        )

    @staticmethod
    def build_sensor_message(
        target_name: str, present: bool, declared_user: str | None
    ) -> str:
        dt_now = get_datetime_now()
        if present:
            if declared_user:
                return (
                    f"⚠️ {target_name}の鍵が置かれましたが、"
                    "Bot上では使用終了が登録されていません。\n"
                    f"申告上の利用者: {declared_user} {dt_now}"
                )
            return f"🚗 {target_name}の鍵が置かれました {dt_now}"

        if declared_user:
            return (
                f"🚗 {target_name}の鍵が持ち出されました\n"
                f"申告上の利用者: {declared_user} {dt_now}"
            )
        return (
            f"⚠️ {target_name}の鍵が持ち出されましたが、"
            f"Bot上では使用開始が登録されていません。 {dt_now}"
        )

    # ------------------------------------------------------------------ 申告操作
    async def toggle_usage(self, interaction: discord.Interaction, car_id: str) -> None:
        """パネルのボタンから使用開始・使用終了を登録する。"""
        if car_id not in self.used_buttons:
            await interaction.response.send_message(
                "この車両は現在の設定にありません。パネルを設置し直してください。",
                ephemeral=True,
            )
            return

        user = interaction.user
        used = self.used_buttons.get(car_id)
        if (
            used is not None
            and used["user_id"] != user.id
            and not user.guild_permissions.administrator
        ):
            await interaction.response.send_message(
                "あなたにはこのボタンを操作する権限がありません。", ephemeral=True
            )
            return

        if used is None:
            self.used_buttons[car_id] = {
                "user_id": user.id,
                "user_name": user.display_name,
            }
            action = "使用中"
        else:
            self.used_buttons[car_id] = None
            action = "戻しました"

        # 応答を待たせないよう、先にメモリ上の状態を更新してから描き直す
        await interaction.response.edit_message(
            embed=self.build_panel_embed(), view=CarPanelView(self)
        )
        await self.save_car_state()
        await send_log_message(
            self.bot,
            self.bot.config.get_channel_id("car"),
            f"{user.mention} が{self.car_name(car_id)}を{action} {get_datetime_now()}",
        )

    # ------------------------------------------------------------------ 表示
    def build_panel_embed(self) -> discord.Embed:
        return self._build_embed("ボタンで使用開始・使用終了を登録できます。")

    def build_status_embed(self) -> discord.Embed:
        return self._build_embed("現在の申告状態と、センサーが検知した物理状態です。")

    def _build_embed(self, description: str) -> discord.Embed:
        self.sync_cars()
        in_use = [car_id for car_id in self.cars if self.used_buttons.get(car_id)]
        embed = discord.Embed(
            title=f"{EMOJI_CAR} 車両の鍵",
            description=description,
            color=COLOR_WARNING if in_use else COLOR_OK,
        )
        for car_id, name in self.cars.items():
            emoji = EMOJI_DASHING_AWAY if self.used_buttons.get(car_id) else EMOJI_CAR
            embed.add_field(
                name=f"{emoji} {name}",
                value=self.car_summary(car_id),
                inline=False,
            )
        return embed

    def car_summary(self, car_id: str) -> str:
        declared = self.declared_user(car_id) or "未使用"
        sensor_state = self.car_sensor_state.get(car_id, {})
        return (
            f"申告: {declared} ・ "
            f"{physical_summary(sensor_state, 'physical_key_present')}"
        )

    def button_label(self, car_id: str) -> str:
        used = self.used_buttons.get(car_id)
        name = self.car_name(car_id)
        if used:
            return f"{EMOJI_DASHING_AWAY} {name}({used['user_name']})"
        return f"{EMOJI_CAR} {name}"

    async def refresh_panel(self) -> bool:
        """投稿済みパネルを最新状態へ描き直す。"""
        return await refresh_panel(
            self.bot,
            PANEL_KEY,
            embed=self.build_panel_embed(),
            view=self.create_panel_view(),
        )

    def create_panel_view(self) -> "CarPanelView":
        """常設パネル用の View を作る（再起動後の再登録にも使う）。"""
        return CarPanelView(self)

    # ------------------------------------------------------------------ コマンド
    group = app_commands.Group(name="car", description="車両の鍵の管理")

    @group.command(
        name="panel", description="車両の鍵の操作パネルをこのチャンネルに設置します"
    )
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def car_panel(self, interaction: discord.Interaction) -> None:
        self.sync_cars()
        await interaction.response.send_message(
            embed=self.build_panel_embed(), view=CarPanelView(self)
        )
        message = await interaction.original_response()
        await remember_panel(self.bot, PANEL_KEY, message)
        await interaction.followup.send(
            f"{EMOJI_OK} パネルを設置しました。通知先: {self.notify_channel_label()}",
            ephemeral=True,
        )

    @group.command(
        name="status", description="車両の鍵の申告状態とセンサー状態を確認します"
    )
    @app_commands.guild_only()
    async def car_status(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(
            embed=self.build_status_embed(), ephemeral=True
        )


class CarPanelView(discord.ui.View):
    """車両ごとの使用開始・終了ボタンを持つ常設パネル。"""

    def __init__(self, cog: CarCog):
        super().__init__(timeout=None)
        for car_id in cog.cars:
            used = cog.used_buttons.get(car_id)
            self.add_item(
                CarButton(
                    cog,
                    car_id,
                    label=cog.button_label(car_id),
                    style=RED if used else GREEN,
                )
            )


class CarButton(discord.ui.Button):
    def __init__(self, cog: CarCog, car_id: str, *, label: str, style):
        self.cog = cog
        self.car_id = car_id
        super().__init__(label=label, style=style, custom_id=f"car_panel:{car_id}")

    async def callback(self, interaction: discord.Interaction) -> None:
        await self.cog.toggle_usage(interaction, self.car_id)


async def setup(bot):
    await bot.add_cog(CarCog(bot))
