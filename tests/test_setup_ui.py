"""設定パネル（ChannelSelect）のテスト。"""

from conftest import (
    CAR_CHANNEL_ID,
    KEY_CHANNEL_ID,
    FakeInteraction,
    run_cog_command,
    set_select_values,
)

from cogs.setup_cog import SetupCog, SetupView


class FakeSelectChannel:
    """ChannelSelect が返すチャンネルオブジェクトの代役。"""

    def __init__(self, channel_id: int):
        self.id = channel_id
        self.mention = f"<#{channel_id}>"


def select_for(view: SetupView, kind: str):
    return next(
        item for item in view.children if item.custom_id == f"setup:{kind}_channel"
    )


def test_setup_view_lists_current_channels_as_defaults(bot):
    cog = SetupCog(bot)

    view = SetupView(cog)

    assert select_for(view, "key").default_values[0].id == KEY_CHANNEL_ID
    assert select_for(view, "car").default_values[0].id == CAR_CHANNEL_ID


def test_setup_embed_shows_current_configuration(bot):
    cog = SetupCog(bot)

    embed = cog.build_embed()

    fields = {field.name: field.value for field in embed.fields}
    assert fields["🔑 鍵の通知チャンネル"] == f"<#{KEY_CHANNEL_ID}>"
    assert fields["🚗 車両の通知チャンネル"] == f"<#{CAR_CHANNEL_ID}>"
    assert "新2クラ" in fields["🔑 鍵の管理対象"]
    assert "クリッパー" in fields["🚗 車両"]


def test_setup_embed_marks_unset_channels(bot, tmp_path):
    bot.config.save({})
    cog = SetupCog(bot)

    fields = {field.name: field.value for field in cog.build_embed().fields}

    assert fields["🔑 鍵の通知チャンネル"] == "未設定"


async def test_selecting_channel_saves_and_updates_message(bot, channel, config_store):
    cog = SetupCog(bot)
    select = select_for(SetupView(cog), "key")
    set_select_values(select, [FakeSelectChannel(999)])
    interaction = FakeInteraction(channel=channel)

    await select.callback(interaction)

    assert config_store.get_channel_id("key") == 999
    edit = interaction.response.edits[0]
    assert "設定しました" in edit["embed"].footer.text
    assert isinstance(edit["view"], SetupView)


async def test_setup_command_is_ephemeral_and_permission_gated(bot, channel):
    cog = SetupCog(bot)
    interaction = FakeInteraction(channel=channel)

    await run_cog_command(cog.setup, cog, interaction)

    sent = interaction.response.messages[0]
    assert sent["ephemeral"] is True
    assert isinstance(sent["view"], SetupView)
    # 誤操作防止のため Manage Guild 権限を要求する
    assert cog.setup.default_permissions.manage_guild is True
