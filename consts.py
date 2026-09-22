"""Bot 全体で共有する色・絵文字・ボタンスタイル。"""

from discord import ButtonStyle, Colour

# ボタンスタイル
RED = ButtonStyle.danger
GREEN = ButtonStyle.success
BLUE = ButtonStyle.primary

# 埋め込みの色
COLOR_OK = Colour(0x2ECC71)
COLOR_INFO = Colour(0x5865F2)
COLOR_WARNING = Colour(0xE67E22)
COLOR_DANGER = Colour(0xE74C3C)

# 絵文字
EMOJI_KEY = "🔑"
EMOJI_LOCKED = "🔒"
EMOJI_UNLOCKED = "🔓"
EMOJI_CAR = "🚗"
EMOJI_DASHING_AWAY = "💨"
EMOJI_OK = "✅"
EMOJI_WARNING = "⚠️"
