"""センサー状態を Discord 表示用の文言へ変換するヘルパー。"""

from core.utils import format_relative

PRESENT_LABELS = {True: "あり", False: "なし", None: "未観測"}
STATUS_LABELS = {
    "ok": "正常",
    "uncertain": "不一致",
    "stale": "応答なし",
    "unknown": "未受信",
}


def present_label(value: object) -> str:
    """physical_present 系の値を日本語表記にする。"""
    return PRESENT_LABELS.get(value, "未観測")


def status_label(value: str | None) -> str:
    """sensor_status を日本語表記にする。"""
    return STATUS_LABELS.get(value, value or "未受信")


def physical_summary(state: dict, field: str = "physical_present") -> str:
    """「物理: あり（正常 / 3分前）」の 1 行を作る。"""
    return (
        f"物理: {present_label(state.get(field))}"
        f"（{status_label(state.get('sensor_status'))}"
        f" / {format_relative(state.get('last_sensor_at'))}）"
    )
