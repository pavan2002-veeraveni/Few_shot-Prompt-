from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import auth, datasets, exemplars, experiments, health, settings as settings_api
from app.db import Base, SessionLocal, engine
from app.services.seed import seed_default_users, seed_demo_datasets


def _resolve_data_dir() -> Path:
    candidates = [
        Path(__file__).resolve().parents[1] / "data",  # backend/data (Vercel service bundle)
        Path(__file__).resolve().parents[2] / "data",  # repo root data/ (local & Docker /data)
    ]
    for path in candidates:
        if path.exists():
            return path
    return candidates[-1]


_db_initialized = False


def _init_db_and_seed() -> None:
    global _db_initialized
    if _db_initialized:
        return
    Base.metadata.create_all(bind=engine)
    data_dir = _resolve_data_dir()
    db = SessionLocal()
    try:
        seed_default_users(db)
        seed_demo_datasets(db, data_dir)
        _db_initialized = True
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    _init_db_and_seed()
    yield


app = FastAPI(
    title="Topic 8 Few-Shot Prompting Assessment Workbench",
    version="1.0.0",
    lifespan=lifespan,
)


@app.middleware("http")
async def ensure_db_ready(request, call_next):
    if not _db_initialized:
        _init_db_and_seed()
    return await call_next(request)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(exemplars.router)
app.include_router(datasets.router)
app.include_router(experiments.router)
app.include_router(settings_api.router)
