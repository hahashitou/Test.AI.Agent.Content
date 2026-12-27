from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI

from .api import router
from .services import Services
from .settings import Settings
from .stores import build_store_resources


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved_settings = settings or Settings()
    resolved_services = Services(
        resolved_settings,
        build_store_resources(resolved_settings),
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        await resolved_services.close()

    app = FastAPI(
        title=resolved_settings.app_name,
        version="1.0",
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings
    app.state.services = resolved_services
    app.include_router(router)

    @app.get("/health", tags=["Health"])
    async def health() -> dict[str, str]:
        return {"status": "Healthy"}

    return app


app = create_app()


def run() -> None:
    uvicorn.run(
        "ai_content_service.main:app",
        host="0.0.0.0",
        port=8000,
        reload=False,
    )


if __name__ == "__main__":
    run()

