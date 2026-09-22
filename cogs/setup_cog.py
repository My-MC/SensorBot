"""Discord UI で通知チャンネルなどを設定する Cog。

`/setup` のセレクトメニュー（ChannelSelect）で通知チャンネルを選ぶと
config.json へ保存する。Cog は常に全ロードされ、チャンネルが未設定の間は
通知が標準出力へ出るだけになる。
"""

import discord
from discord import app_commands
from discord.ext import commands

from consts import COLOR_INFO, EMOJI_OK

CHANNEL_FIELDS = (
    ("key", "🔑 鍵の通知チャンネル"),
    ("car", "🚗 車両の通知チャンネル"),
)


class SetupCog(commands.Cog):
    """通知チャンネルと現在の設定内容を Discord UI で扱う。"""

    def __init__(self, bot):
        self.bot = bot

    def channel_label(self, kind: str) -> str:
        channel = self.bot.get_channel(self.bot.config.get_channel_id(kind))
        return channel.mention if channel else "未設定"

    def build_embed(self, note: str | None = None) -> discord.Embed:
        config = self.bot.config.load()
        embed = discord.Embed(
            title="⚙️ 設定",
            description="メニューから通知チャンネルを選ぶと、その場で保存されます。",
            color=COLOR_INFO,
        )
        for kind, label in CHANNEL_FIELDS:
            embed.add_field(name=label, value=self.channel_label(kind), inline=True)
        embed.add_field(
            name="🔑 鍵の管理対象", value="、".join(config["key_rooms"]), inline=False
        )
        embed.add_field(
            name="🚗 車両", value="、".join(config["cars"].values()), inline=False
        )
        embed.add_field(
            name="部屋・車両・センサー装置の変更",
            value="`config.json` を編集してください（API キーは環境変数のみ）。",
            inline=False,
        )
        if note:
            embed.set_footer(text=note)
        return embed

    async def apply_channel(
        self, interaction: discord.Interaction, kind: str, channel
    ) -> None:
        """ChannelSelect で選ばれたチャンネルを保存し、表示を更新する。"""
        label = dict(CHANNEL_FIELDS)[kind]
        await self.bot.config.set_channel(kind, channel.id)
        await interaction.response.edit_message(
            embed=self.build_embed(
                note=f"{EMOJI_OK} {label} を {channel.mention} に設定しました"
            ),
            view=SetupView(self),
        )

    @app_commands.command(name="setup", description="通知チャンネルなどを設定します")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def setup(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(
            embed=self.build_embed(), view=SetupView(self), ephemeral=True
        )


class SetupView(discord.ui.View):
    """通知チャンネルを選ぶセレクトメニュー。"""

    def __init__(self, cog: SetupCog):
        super().__init__(timeout=300)
        for kind, label in CHANNEL_FIELDS:
            self.add_item(
                ChannelSelectFor(
                    cog, kind, label, default_id=cog.bot.config.get_channel_id(kind)
                )
            )


class ChannelSelectFor(discord.ui.ChannelSelect):
    def __init__(self, cog: SetupCog, kind: str, label: str, *, default_id: int = 0):
        super().__init__(
            placeholder=label,
            custom_id=f"setup:{kind}_channel",
            channel_types=[discord.ChannelType.text, discord.ChannelType.news],
            default_values=[discord.Object(id=default_id)] if default_id else [],
            min_values=1,
            max_values=1,
        )
        self.cog = cog
        self.kind = kind

    async def callback(self, interaction: discord.Interaction) -> None:
        await self.cog.apply_channel(interaction, self.kind, self.values[0])


async def setup(bot):
    await bot.add_cog(SetupCog(bot))
