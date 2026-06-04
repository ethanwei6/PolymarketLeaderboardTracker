import logging
from threading import Thread

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router
from app.core.config import settings
from app.services.scanner import TraderIntelligenceService
from app.storage.repository import SnapshotRepository


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description=(
        "API for scraping top Polymarket traders, aggregating current positions, "
        "and surfacing consensus trades in a dashboard."
    ),
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router, prefix="/api")

logger = logging.getLogger(__name__)


@app.on_event("startup")
def seed_initial_snapshot() -> None:
    repository = SnapshotRepository()
    repository.initialize()

    def _run_initial_scan() -> None:
        try:
            TraderIntelligenceService(repository).run_scan()
        except Exception:
            logger.exception("Initial Polymarket live scan failed.")

    Thread(target=_run_initial_scan, daemon=True).start()


@app.get("/health")
def healthcheck() -> dict[str, str]:
    return {"status": "ok"}
