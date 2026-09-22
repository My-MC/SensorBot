"""Sensor API で使う Pydantic モデルと共有データ型。"""

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field

EventType = Literal["state_change", "heartbeat", "sensor_disagreement"]
SensorState = Literal["present", "absent", "uncertain", "unknown"]
SensorStatus = Literal["unknown", "ok", "uncertain", "stale"]


class IRReading(BaseModel):
    """赤外線センサーの読み取り値。raw は AOUT（診断用）。"""

    detected: bool
    raw: int | None = None


class LoadCellReading(BaseModel):
    """ロードセルの読み取り値。HX711 は float を返すため float で受ける。"""

    raw: float | None = None
    delta: float | None = None


class SensorEvent(BaseModel):
    """Arduino から送られてくるイベント。"""

    event: EventType
    state: SensorState
    sequence: int | None = None
    uptime_ms: int | None = None
    ir: IRReading | None = None
    loadcell: LoadCellReading | None = None
    rssi_dbm: int | None = None
    firmware: str | None = None


class SensorEventResponse(BaseModel):
    """POST /api/v1/sensor-events のレスポンス。"""

    ok: bool = True
    changed: bool = False
    discord_notified: bool | None = None
    reason: str | None = None


class DeviceConfig(BaseModel):
    """config.json の sensor_api.devices.<device_id>。"""

    device_id: str = ""
    target_type: Literal["key", "car"]
    target_name: str
    api_key_env: str

    @property
    def cog_name(self) -> str:
        return "KeyCog" if self.target_type == "key" else "CarCog"


class SensorApiSettings(BaseModel):
    """config.json の sensor_api セクション。"""

    enabled: bool = False
    host: str = "0.0.0.0"
    port: int = 8080
    stale_timeout_sec: int = 300
    devices: dict[str, DeviceConfig] = Field(default_factory=dict)


@dataclass(frozen=True)
class SensorApplyResult:
    """Cog から Service へ返す適用結果。"""

    target_found: bool
    changed: bool = False
    notified: bool = False
    previous_present: bool | None = None
    first_observation: bool = False
