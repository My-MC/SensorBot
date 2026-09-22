"""鍵の申告状態と物理センサー状態を管理する Cog。

スラッシュコマンドで設置する常設パネル（セレクトメニュー）から部屋を選び、
エフェメラルのボタンで借用・返却を登録する。
"""

import discord
from discord import app_commands
from discord.ext import commands

from consts import (
    BLUE,
    COLOR_OK,
    COLOR_WARNING,
    EMOJI_KEY,
    EMOJI_LOCKED,
    EMOJI_OK,
    EMOJI_UNLOCKED,
    GREEN,
)
from core.labels import physical_summary, present_label, status_label
from core.panel import refresh_panel, remember_panel
from core.utils import get_datetime_now, send_log_message
from sensor.models import SensorApplyResult

PANEL_KEY = "key"

# 物理センサー由来のフィールド。locked / owner（Bot 上の申告状態）とは独立に管理する。
SENSOR_DEFAULTS = {
    "physical_present": None,
    "sensor_status": "unknown",
    "last_sensor_at": None,
}


class KeyCog(commands.Cog):
    """鍵の貸出（申告）と、鍵の物理的な有無（センサー）を扱う。"""

    def __init__(self, bot):
        self.bot = bot
        state = self.bot.state_store.load().get("key_state")
        self.key_state: dict[str, dict] = state if isinstance(state, dict) else {}
        self.sync_rooms()

    # ------------------------------------------------------------------ 状態
    @property
    def rooms(self) -> list[str]:
        """config.json で定義された部屋一覧。"""
        return self.bot.config.get_key_rooms()

    def sync_rooms(self) -> None:
        """config.json の部屋を過不足なく用意する（既存の状態は消さない）。"""
        for room in self.rooms:
            room_state = self.key_state.setdefault(room, {})
            room_state.setdefault("locked", True)
            room_state.setdefault("owner", None)
            for field, value in SENSOR_DEFAULTS.items():
                room_state.setdefault(field, value)

    async def save_key_state(self) -> None:
        """申告状態と物理状態をまとめて永続化する。"""
        await self.bot.state_store.write_section("key_state", self.key_state)

    def has_target(self, target_name: str) -> bool:
        return target_name in self.key_state

    async def notify(self, message: str) -> bool:
        """センサー由来のメッセージを通知チャンネルへ送る。"""
        return await send_log_message(
            self.bot, self.bot.config.get_channel_id("key"), message
        )

    def notify_channel_label(self) -> str:
        channel = self.bot.get_channel(self.bot.config.get_channel_id("key"))
        return channel.mention if channel else "未設定（`/setup` で設定してください）"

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
        locked / owner は Bot 上の申告状態であり、センサーからは変更しない。
        """
        room_state = self.key_state.get(target_name)
        if room_state is None:
            return SensorApplyResult(target_found=False)

        room_state["sensor_status"] = status
        room_state["last_sensor_at"] = at

        previous = room_state["physical_present"]
        if present is None or previous == present:
            await self.save_key_state()
            await self.refresh_panel()
            return SensorApplyResult(target_found=True, previous_present=previous)

        room_state["physical_present"] = present
        await self.save_key_state()
        await self.refresh_panel()

        if previous is None:
            # 初回観測（設置直後・state.json 消失後）は通知せず採用する
            return SensorApplyResult(
                target_found=True, changed=True, first_observation=True
            )

        notified = await self.notify(
            self.build_sensor_message(target_name, present, room_state.get("owner"))
        )
        return SensorApplyResult(
            target_found=True,
            changed=True,
            notified=notified,
            previous_present=previous,
        )

    @staticmethod
    def build_sensor_message(target_name: str, present: bool, owner: str | None) -> str:
        action = "置かれました" if present else "持ち出されました"
        message = f"🔑 {target_name}の鍵が{action}"
        if owner:
            message += f"\n申告上の利用者: {owner}"
        return f"{message} {get_datetime_now()}"

    # ------------------------------------------------------------------ 申告操作
    async def register_action(
        self, interaction: discord.Interaction, room: str, *, locked_after: bool
    ) -> None:
        """パネルからの借用・返却を反映する（申告状態のみを変更する）。"""
        if room not in self.key_state:
            await interaction.response.send_message(
                "この部屋は現在の設定にありません。パネルを設置し直してください。",
                ephemeral=True,
            )
            return

        user = interaction.user
        owner = None if locked_after else user.display_name
        # 応答を待たせないよう、先にメモリ上の状態を更新してから描き直す
        self.key_state[room].update({"locked": locked_after, "owner": owner})
        await interaction.response.edit_message(
            embed=self.build_room_embed(room), view=KeyActionView(self, room)
        )
        await self.save_key_state()
        await self.refresh_panel()
        await self.send_key_message(user.mention, room, locked_after)

    async def send_key_message(
        self, mention: str, room_name: str, is_returned: bool
    ) -> bool:
        """借用・返却を通知チャンネルへ記録する。"""
        dt_now = get_datetime_now()
        action = "戻しました" if is_returned else "借りました"
        return await send_log_message(
            self.bot,
            self.bot.config.get_channel_id("key"),
            f"{mention} が {room_name} を{action} {dt_now}",
        )

    # ------------------------------------------------------------------ 表示
    def build_panel_embed(self) -> discord.Embed:
        return self._build_embed(
            "下のメニューから部屋を選ぶと、借用・返却を登録できます。"
        )

    def build_status_embed(self) -> discord.Embed:
        return self._build_embed("現在の申告状態と、センサーが検知した物理状態です。")

    def _build_embed(self, description: str) -> discord.Embed:
        self.sync_rooms()
        borrowed = [room for room in self.rooms if not self.key_state[room]["locked"]]
        embed = discord.Embed(
            title=f"{EMOJI_KEY} 鍵の管理",
            description=description,
            color=COLOR_WARNING if borrowed else COLOR_OK,
        )
        for room in self.rooms:
            embed.add_field(
                name=f"{self.room_emoji(room)} {room}",
                value=self.room_summary(room),
                inline=False,
            )
        return embed

    def build_room_embed(self, room: str) -> discord.Embed:
        """選択した部屋の操作メニューに添える説明。"""
        state = self.key_state[room]
        locked = state["locked"]
        embed = discord.Embed(
            title=f"{EMOJI_KEY} {room}",
            color=COLOR_OK if locked else COLOR_WARNING,
        )
        embed.add_field(
            name="申告",
            value="未使用（返却済み）" if locked else f"{state['owner']} が使用中",
            inline=False,
        )
        embed.add_field(
            name="物理（センサー）",
            value=self.sensor_summary(room),
            inline=False,
        )
        return embed

    def room_emoji(self, room: str) -> str:
        return EMOJI_LOCKED if self.key_state[room]["locked"] else EMOJI_UNLOCKED

    def room_summary(self, room: str) -> str:
        state = self.key_state[room]
        return f"申告: {state['owner'] or '未使用'} ・ {self.sensor_summary(room)}"

    def sensor_summary(self, room: str) -> str:
        return physical_summary(self.key_state[room])

    def option_description(self, room: str) -> str:
        state = self.key_state[room]
        if not state["locked"]:
            return f"使用中: {state['owner']}"
        return (
            f"未使用 ・ 物理: {present_label(state['physical_present'])}"
            f" / {status_label(state['sensor_status'])}"
        )

    async def refresh_panel(self) -> bool:
        """投稿済みパネルを最新状態へ描き直す。"""
        return await refresh_panel(
            self.bot,
            PANEL_KEY,
            embed=self.build_panel_embed(),
            view=self.create_panel_view(),
        )

    def create_panel_view(self) -> "KeyPanelView":
        """常設パネル用の View を作る（再起動後の再登録にも使う）。"""
        return KeyPanelView(self)

    # ------------------------------------------------------------------ コマンド
    group = app_commands.Group(name="key", description="鍵の管理")

    @group.command(
        name="panel", description="鍵の操作パネルをこのチャンネルに設置します"
    )
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def key_panel(self, interaction: discord.Interaction) -> None:
        self.sync_rooms()
        await interaction.response.send_message(
            embed=self.build_panel_embed(), view=KeyPanelView(self)
        )
        message = await interaction.original_response()
        await remember_panel(self.bot, PANEL_KEY, message)
        await interaction.followup.send(
            f"{EMOJI_OK} パネルを設置しました。通知先: {self.notify_channel_label()}",
            ephemeral=True,
        )

    @group.command(name="status", description="鍵の申告状態とセンサー状態を確認します")
    @app_commands.guild_only()
    async def key_status(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(
            embed=self.build_status_embed(), ephemeral=True
        )


class RoomSelect(discord.ui.Select):
    """パネルに常設する部屋選択メニュー。"""

    def __init__(self, cog: KeyCog):
        self.cog = cog
        options = [
            discord.SelectOption(
                label=room,
                value=room,
                emoji=cog.room_emoji(room),
                description=cog.option_description(room),
            )
            for room in cog.rooms
        ]
        super().__init__(
            placeholder="部屋を選択して借用・返却を登録",
            custom_id="key_panel:room",
            options=options,
            min_values=1,
            max_values=1,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        room = self.values[0]
        if room not in self.cog.key_state:
            await interaction.response.send_message(
                "この部屋は現在の設定にありません。パネルを設置し直してください。",
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            embed=self.cog.build_room_embed(room),
            view=KeyActionView(self.cog, room),
            ephemeral=True,
        )


class KeyPanelView(discord.ui.View):
    """常設パネル（再起動後も Bot に再登録される）。"""

    def __init__(self, cog: KeyCog):
        super().__init__(timeout=None)
        self.add_item(RoomSelect(cog))


class KeyActionView(discord.ui.View):
    """選択した部屋の借用・返却ボタン。"""

    def __init__(self, cog: KeyCog, room: str):
        super().__init__(timeout=300)
        self.cog = cog
        self.room = room

        if cog.key_state[room]["locked"]:
            self.add_item(
                KeyActionButton(cog, room, locked_after=False, label="借りる")
            )
        else:
            self.add_item(
                KeyActionButton(cog, room, locked_after=True, label="返却する")
            )


class KeyActionButton(discord.ui.Button):
    """借用（locked=False）または返却（locked=True）を実行する。"""

    def __init__(self, cog: KeyCog, room: str, *, locked_after: bool, label: str):
        self.cog = cog
        self.room = room
        self.locked_after = locked_after
        super().__init__(
            label=label,
            emoji=EMOJI_LOCKED if locked_after else EMOJI_UNLOCKED,
            style=BLUE if locked_after else GREEN,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        await self.cog.register_action(
            interaction, self.room, locked_after=self.locked_after
        )


async def setup(bot):
    await bot.add_cog(KeyCog(bot))
