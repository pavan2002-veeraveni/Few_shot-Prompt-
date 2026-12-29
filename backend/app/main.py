from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import datasets, exemplars, experiments, health, settings as settings_api
from app.db import Base, SessionLocal, engine
from app.services.seed import seed_demo_datasets


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    data_dir = Path(__file__).resolve().parents[2] / "data"
    db = SessionLocal()
    try:
        seed_demo_datasets(db, data_dir)
    finally:
        db.close()
    yield


app = FastAPI(
    title="Topic 8 Few-Shot Prompting Assessment Workbench",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(exemplars.router)
app.include_router(datasets.router)
app.include_router(experiments.router)
app.include_router(settings_api.router)
