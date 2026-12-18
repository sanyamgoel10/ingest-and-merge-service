import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.middleware import install_access_log
from app.api.routes import admin, ingest, members, ops
from app.container import Container, build_container
from app.core.config import Settings
from app.core.logging import configure_logging

log = logging.getLogger("app")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    configure_logging()
    container = build_container(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        _seed(container)
        yield

    app = FastAPI(title="Sunfield member ingest-and-merge service", lifespan=lifespan)
    app.state.container = container
    install_access_log(app)
    for router in (ops.router, admin.router, ingest.router, members.router):
        app.include_router(router)
    return app


def _seed(c: Container) -> None:
    if not c.settings.seed_on_startup:
        return
    try:
        results = c.seeder.seed(c.settings.seed_tenant, c.settings.seed_dir)
        log.info("seed_complete", extra={"tenant": c.settings.seed_tenant, "records": len(results)})
        c.ingestion.rebuild_all(c.db.tenants())
    except Exception as e:  # never crash the service on a bad seed file
        log.error("seed_failed", extra={"error": type(e).__name__})
