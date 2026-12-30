from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool

from app.api.auth_errors import configure_errors
from app.api.browser_guard import BrowserNoStore
from app.api.health import router
from app.api.v1.router import router as v1_router
from app.core.config import Settings
from app.core.security import AuthSettings
from app.db.diagnostics import safe_configuration
from app.db.session import build_engine, build_session_factory


def create_app(
    settings: Settings | None = None, auth_settings: AuthSettings | None = None
) -> FastAPI:
    with safe_configuration("Invalid database settings or browser authentication settings."):
        configuration = settings if settings is not None else Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        with safe_configuration(
            "Invalid authentication settings. Check JWT_SECRET and token settings."
        ):
            app.state.auth_settings = auth_settings or AuthSettings()
        engine = build_engine(configuration)
        app.state.session_factory = build_session_factory(engine)
        try:
            yield
        finally:
            await run_in_threadpool(engine.dispose)

    app = FastAPI(title=configuration.app_name, lifespan=lifespan)
    app.state.configuration = configuration
    app.add_middleware(BrowserNoStore)
    app.include_router(router)
    app.include_router(v1_router)
    configure_errors(app)
    return app
