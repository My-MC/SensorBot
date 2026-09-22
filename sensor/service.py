"""センサーイベントの処理: デバイス認証・重複排除・Cog への反映。"""

import asyncio
import datetime
import os
import secrets

from core.state import StateStore
from core.utils import get_datetime_now, get_iso_now
from sensor.models import (
    DeviceConfig,
    SensorApiSettings,
    SensorApplyResult,
    SensorEvent,
    SensorEventResponse,
)


class SensorServiceError(Exception):
    """API 層で HTTP ステータスへ変換するエラー。"""

    status_code = 500
    reason = "error"


class UnknownDeviceError(SensorServiceError):
    status_code = 404
    reason = "unknown_device"


class InvalidApiKeyError(SensorServiceError):
    status_code = 401
    reason = "invalid_api_key"


class UnknownTargetError(SensorServiceError):
    status_code = 404
    reason = "unknown_target"


class CogUnavailableError(SensorServiceError):
    status_code = 503
    reason = "cog_unavailable"


def _device_record(state: dict, device_id: str) -> dict:
    return state.setdefault("sensor_devices", {}).setdefault(device_id, {})


class SensorService:
    """デバイス認証・Cog 呼出・センサー状態の永続化を担当する。

    ロック規約: Cog の apply_sensor_state() は内部で StateStore の lock を取るため、
    このサービスは Cog 呼出中に lock を保持してはならない。
    """

    def __init__(self, bot, settings: SensorApiSettings, store: StateStore):
        self.bot = bot
        self.settings = settings
        self.store = store
        # config.json のキーがデバイス ID なので、モデル側へ引き継いでおく
        self._devices: dict[str, DeviceConfig] = {
            device_id: device.model_copy(update={"device_id": device_id})
            for device_id, device in settings.devices.items()
        }

    # ------------------------------------------------------------------ 認証
    def authenticate(self, device_id: str, api_key: str | None) -> DeviceConfig:
        device = self._devices.get(device_id)
        if device is None:
            raise UnknownDeviceError(f"unknown device: {device_id}")

        expected = os.getenv(device.api_key_env, "")
        if not expected:
            raise InvalidApiKeyError(f"{device.api_key_env} is not configured")

        provided = api_key or ""
        # compare_digest は非 ASCII の str で TypeError になるため bytes で比較する
        if not secrets.compare_digest(provided.encode(), expected.encode()):
            raise InvalidApiKeyError(f"invalid api key for {device_id}")
        return device

    def validate(self) -> list[str]:
        """起動時の設定検証。問題があれば警告メッセージのリストを返す。"""
        warnings: list[str] = []
        for device_id, device in self._devices.items():
            if not os.getenv(device.api_key_env, ""):
                warnings.append(
                    f"{device_id}: 環境変数 {device.api_key_env} が未設定です"
                    "（このデバイスの認証は常に 401 になります）"
                )
            cog = self.bot.get_cog(device.cog_name)
            if cog is None:
                warnings.append(f"{device_id}: {device.cog_name} が未ロードです")
            elif not cog.has_target(device.target_name):
                warnings.append(
                    f"{device_id}: target_name '{device.target_name}' が "
                    f"{device.cog_name} に存在しません"
                )
        return warnings

    # ------------------------------------------------------------------ イベント
    async def handle(
        self, device: DeviceConfig, event: SensorEvent
    ) -> SensorEventResponse:
        cog = self._get_cog(device)
        now = get_iso_now()

        if event.event == "state_change":
            return await self._handle_state_change(cog, device, event, now)
        if event.event == "sensor_disagreement":
            return await self._handle_disagreement(cog, device, event, now)
        return await self._handle_heartbeat(cog, device, event, now)

    async def _handle_state_change(
        self, cog, device, event, now
    ) -> SensorEventResponse:
        if event.state in ("present", "absent"):
            result, prior = await self._apply_state(
                cog, device, event, now, status="ok"
            )
            await self._notify_recovery(cog, device, prior)
            if result.first_observation:
                # 初回観測は状態を採用するだけで通知しない（設置直後の誤通知を防ぐ）
                return SensorEventResponse(
                    changed=True, discord_notified=False, reason="first_observation"
                )
            if result.changed:
                return SensorEventResponse(
                    changed=True, discord_notified=result.notified
                )
            return SensorEventResponse(changed=False, reason="state_unchanged")

        # uncertain は診断扱い。物理状態は変更しない
        _, prior = await self._apply_status(cog, device, event, now, status="uncertain")
        await self._notify_recovery(cog, device, prior)
        return SensorEventResponse(changed=False, reason="uncertain")

    async def _handle_disagreement(
        self, cog, device, event, now
    ) -> SensorEventResponse:
        _, prior = await self._apply_status(
            cog, device, event, now, status="uncertain", mark_disagreement=True
        )
        await self._notify_recovery(cog, device, prior)

        # 不一致はエピソードにつき 1 回だけ通知する（フラグは lock 内で読み書きする）
        if prior["disagreement_notified"]:
            return SensorEventResponse(
                changed=False, discord_notified=False, reason="sensor_disagreement"
            )

        notified = await cog.notify(
            f"⚠️ {device.target_name}のセンサーが不一致状態です"
            f"（赤外線と荷重の判定が食い違っています） {get_datetime_now()}"
        )
        return SensorEventResponse(
            changed=False, discord_notified=notified, reason="sensor_disagreement"
        )

    async def _handle_heartbeat(self, cog, device, event, now) -> SensorEventResponse:
        if event.state in ("present", "absent"):
            # heartbeat でも物理状態が食い違っていれば収束させる（取りこぼし防止）
            result, prior = await self._apply_state(
                cog, device, event, now, status="ok"
            )
            await self._notify_recovery(cog, device, prior)
            if result.changed and not result.first_observation:
                return SensorEventResponse(
                    changed=True, discord_notified=result.notified, reason="heartbeat"
                )
            return SensorEventResponse(changed=False, reason="heartbeat")

        _, prior = await self._apply_status(cog, device, event, now, status=event.state)
        await self._notify_recovery(cog, device, prior)
        return SensorEventResponse(changed=False, reason="heartbeat")

    # ------------------------------------------------------------------ 内部
    async def _apply_state(
        self, cog, device, event, now, *, status: str
    ) -> tuple[SensorApplyResult, dict]:
        result = await cog.apply_sensor_state(
            device.target_name,
            present=event.state == "present",
            status=status,
            at=now,
        )
        if not result.target_found:
            raise UnknownTargetError(
                f"target_name '{device.target_name}' が {device.cog_name} に存在しません"
            )
        prior = await self._record_device(device, event, now, status=status)
        return result, prior

    async def _apply_status(
        self,
        cog,
        device,
        event,
        now,
        *,
        status: str,
        mark_disagreement: bool = False,
        mark_stale: bool = False,
    ) -> tuple[SensorApplyResult, dict]:
        result = await cog.apply_sensor_state(
            device.target_name, present=None, status=status, at=now
        )
        if not result.target_found:
            raise UnknownTargetError(
                f"target_name '{device.target_name}' が {device.cog_name} に存在しません"
            )
        prior = await self._record_device(
            device,
            event,
            now,
            status=status,
            mark_disagreement=mark_disagreement,
            mark_stale=mark_stale,
        )
        return result, prior

    async def _notify_recovery(self, cog, device, prior: dict) -> None:
        if prior.get("stale_notified"):
            await cog.notify(
                f"✅ {device.target_name}のセンサーが復旧しました {get_datetime_now()}"
            )

    def _get_cog(self, device: DeviceConfig):
        cog = self.bot.get_cog(device.cog_name)
        if cog is None:
            raise CogUnavailableError(f"{device.cog_name} is not loaded")
        return cog

    async def _record_device(
        self,
        device: DeviceConfig,
        event: SensorEvent,
        now: str,
        *,
        status: str,
        mark_disagreement: bool = False,
        mark_stale: bool = False,
    ) -> dict:
        """デバイス記録を更新し、更新前のフラグ値を返す。

        mark_disagreement の読み取りと更新を同一トランザクションで行うため、
        同時受信した重複イベントでも通知が重複しない。
        """
        prior: dict = {}

        def _mutate(state: dict) -> None:
            record = _device_record(state, device.device_id)
            prior["disagreement_notified"] = bool(record.get("disagreement_notified"))
            prior["stale_notified"] = bool(record.get("stale_notified"))

            record["state"] = event.state
            record["status"] = status
            record["last_seen_at"] = now
            record["last_event"] = event.event
            if event.sequence is not None:
                record["sequence"] = event.sequence
            if event.firmware:
                record["firmware"] = event.firmware
            if event.rssi_dbm is not None:
                record["rssi_dbm"] = event.rssi_dbm
            if event.ir is not None:
                record["ir"] = {"detected": event.ir.detected, "raw": event.ir.raw}
            if event.loadcell is not None:
                record["loadcell"] = {
                    "raw": event.loadcell.raw,
                    "delta": event.loadcell.delta,
                }

            if mark_disagreement:
                record["disagreement_notified"] = True
            elif status == "ok":
                # 通常状態へ収束したので、次の不一致エピソードを通知できるようにする
                record["disagreement_notified"] = False

            # イベントを受信したので stale 状態は解除する
            record["stale_notified"] = mark_stale

        await self.store.update(_mutate)
        return prior

    # ------------------------------------------------------------------ watchdog
    async def watch_stale(self, interval_sec: float = 30.0) -> None:
        """heartbeat 途絶を監視する常駐タスク。"""
        while True:
            await asyncio.sleep(interval_sec)
            await self.check_stale_devices()

    async def check_stale_devices(self) -> list[str]:
        """stale_timeout_sec を超えて受信がないデバイスを stale にして通知する。"""
        timeout_sec = self.settings.stale_timeout_sec
        if timeout_sec <= 0:
            return []

        now = datetime.datetime.now(tz=datetime.UTC)
        stale_ids: list[str] = []
        known_state = self.store.load().get("sensor_devices", {})

        for device_id, device in self._devices.items():
            record = known_state.get(device_id, {})
            last_seen = record.get("last_seen_at")
            if not last_seen or record.get("stale_notified"):
                continue
            try:
                last_seen_at = datetime.datetime.fromisoformat(last_seen)
            except ValueError:
                continue
            if (now - last_seen_at).total_seconds() < timeout_sec:
                continue

            cog = self.bot.get_cog(device.cog_name)
            if cog is None:
                continue

            _, prior = await self._apply_status(
                cog,
                device,
                SensorEvent(event="heartbeat", state="unknown"),
                get_iso_now(),
                status="stale",
                mark_stale=True,
            )
            if prior["stale_notified"]:
                continue

            await cog.notify(
                f"⚠️ {device.target_name}のセンサーから {timeout_sec} 秒以上応答がありません"
                f"（最終受信: {last_seen}） {get_datetime_now()}"
            )
            stale_ids.append(device_id)
        return stale_ids
