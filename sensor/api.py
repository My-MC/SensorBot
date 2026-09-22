"""センサーイベント受信用の FastAPI アプリ。"""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException, Security
from fastapi.security import APIKeyHeader

from sensor.models import SensorApiSettings, SensorEvent, SensorEventResponse
from sensor.service import SensorService, SensorServiceError

API_KEY_HEADER = APIKeyHeader(name="X-API-Key", auto_error=False)


def _log_task_result(task: asyncio.Task) -> None:
    """バックグラウンドタスクの失敗を握りつぶさずログに残す。"""
    if task.cancelled():
        return
    error = task.exception()
    if error is not None:
        print(f"[sensor] タスク {task.get_name()} が失敗しました: {error!r}")


def create_app(
    bot,
    settings: SensorApiSettings,
    *,
    bot_startup: Callable[[], Awaitable[None]] | None = None,
    bot_shutdown: Callable[[], Awaitable[None]] | None = None,
) -> FastAPI:
    """sensor API の FastAPI アプリを生成する。

    bot は生成時点で保持するため、テストでは ASGITransport のように
    lifespan を実行しないクライアントからも利用できる。
    """
    service = SensorService(bot, settings, bot.state_store)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        for warning in service.validate():
            print(f"[sensor] WARNING: {warning}")

        tasks: list[asyncio.Task] = []
        if bot_startup is not None:
            task = asyncio.create_task(bot_startup(), name="discord-bot")
            task.add_done_callback(_log_task_result)
            tasks.append(task)
        if settings.stale_timeout_sec > 0:
            task = asyncio.create_task(service.watch_stale(), name="sensor-stale-watch")
            task.add_done_callback(_log_task_result)
            tasks.append(task)

        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            for task in tasks:
                try:
                    await task
                except asyncio.CancelledError:
                    pass
                except Exception as e:  # noqa: BLE001 - シャットダウンを止めない
                    print(
                        f"[sensor] タスク {task.get_name()} が異常終了しました: {e!r}"
                    )
            if bot_shutdown is not None:
                await bot_shutdown()

    app = FastAPI(title="SensorBot sensor API", lifespan=lifespan)
    app.state.service = service

    @app.get("/healthz")
    async def healthz() -> dict:
        return {
            "status": "ok",
            "bot_ready": bot.is_ready(),
            "devices": len(settings.devices),
        }

    @app.post(
        "/api/v1/sensor-events",
        response_model=SensorEventResponse,
        response_model_exclude_none=True,
    )
    async def post_sensor_event(
        event: SensorEvent,
        x_device_id: str = Header(alias="X-Device-ID"),
        api_key: str | None = Security(API_KEY_HEADER),
    ) -> SensorEventResponse:
        try:
            device = service.authenticate(x_device_id, api_key)
            return await service.handle(device, event)
        except SensorServiceError as e:
            raise HTTPException(status_code=e.status_code, detail=e.reason) from e

    return app


async def run_uvicorn(app: FastAPI, host: str, port: int) -> None:
    """uvicorn をプログラムから起動する（main.py から使用）。"""
    import uvicorn

    config = uvicorn.Config(app, host=host, port=port, log_level="info")
    server = uvicorn.Server(config)
    await server.serve()
