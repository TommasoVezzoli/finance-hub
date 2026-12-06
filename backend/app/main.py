import logging
from contextlib import asynccontextmanager

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import accounts, advisor, connections, dashboard, imports, investments, transactions
from app.config import settings
from app.db.models import Base
from app.db.seed import seed_defaults
from app.db.session import SessionLocal, engine

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def _scheduled_sync() -> None:
    from app.services.sync import sync_all

    with SessionLocal() as db:
        try:
            sync_all(db)
        except Exception:
            logger.exception("scheduled sync failed")


def _scheduled_snapshot() -> None:
    from app.services import networth

    with SessionLocal() as db:
        try:
            networth.take_snapshots(db)
        except Exception:
            logger.exception("scheduled snapshot failed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        seed_defaults(db)

    scheduler = BackgroundScheduler()
    scheduler.add_job(_scheduled_sync, "interval", hours=settings.sync_interval_hours)
    scheduler.add_job(_scheduled_snapshot, "cron", hour=23, minute=55)
    scheduler.start()
    yield
    scheduler.shutdown(wait=False)


app = FastAPI(title="Personal Finance Hub", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(accounts.router)
app.include_router(transactions.router)
app.include_router(dashboard.router)
app.include_router(investments.router)
app.include_router(imports.router)
app.include_router(connections.router)
app.include_router(connections.alias_router)
app.include_router(advisor.router)


@app.get("/api/health")
def health():
    return {"status": "ok"}
