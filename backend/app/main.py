from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool

from app.api.health import router
from app.core.config import Settings
from app.db.session import build_engine, build_session_factory


def create_app(settings: Settings | None = None) -> FastAPI:
    configuration = settings if settings is not None else Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = build_engine(configuration)
        app.state.session_factory = build_session_factory(engine)
        try:
            yield
        finally:
            await run_in_threadpool(engine.dispose)

    app = FastAPI(title=configuration.app_name, lifespan=lifespan)
    app.include_router(router)
    return app
