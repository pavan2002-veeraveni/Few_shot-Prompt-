from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.core.auth import record_audit_event, require_permission
from app.db import get_db
from app.models import Artifact, Dataset, DatasetItem, ExperimentResult, ExperimentRun, TraceEvent, User
from app.schemas import ExperimentCreate
from app.services.experiment_service import worker

router = APIRouter(prefix="/api/experiments", tags=["experiments"])


@router.get("")
def list_experiments(
    limit: int = Query(default=25, ge=1, le=100),
    _: User = Depends(require_permission("experiments:read")),
    db: Session = Depends(get_db),
):
    runs = db.query(ExperimentRun).order_by(ExperimentRun.created_at.desc()).limit(limit).all()
    return {
        "runs": [
            {
                "id": r.id,
                "task_type": r.task_type,
                "status": r.status,
                "provider_identity": r.provider_identity,
                "seed": r.seed,
                "owner_id": r.owner_id,
                "summary": r.summary_json,
                "error_code": r.error_code,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in runs
        ]
    }


@router.post("", status_code=202)
def create_experiment(
    payload: ExperimentCreate,
    actor: User = Depends(require_permission("experiments:run")),
    db: Session = Depends(get_db),
):
    ex_ds = db.get(Dataset, payload.exemplar_dataset_id)
    test_ds = db.get(Dataset, payload.test_dataset_id)
    if not ex_ds or not test_ds:
        raise HTTPException(status_code=404, detail={"code": "DATASET_NOT_FOUND", "message": "Exemplar or test dataset not found."})

    if payload.provider_mode == "openai" and not settings.openai_configured:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "PROVIDER_NOT_CONFIGURED",
                "message": f"Environment variable {settings.openai_api_key_env_name} is not configured.",
            },
        )

    if payload.task_type == "shot_curve":
        test_count = db.query(DatasetItem).filter_by(dataset_id=test_ds.id).count()
        if test_count < 50:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "INSUFFICIENT_TEST_ITEMS",
                    "message": f"Shot-curve requires at least 50 held-out test items; found {test_count}.",
                },
            )

    provider_id = f"{payload.provider_mode}:{payload.model_name or ('mock-fewshot-v1' if payload.provider_mode == 'mock' else 'gpt-4o-mini')}"
    run = ExperimentRun(
        task_type=payload.task_type,
        owner_id=actor.id,
        config_json=payload.model_dump(),
        provider_identity=provider_id,
        dataset_versions_json={
            "exemplar": {"id": ex_ds.id, "name": ex_ds.name, "version": ex_ds.version},
            "test": {"id": test_ds.id, "name": test_ds.name, "version": test_ds.version},
        },
        seed=payload.seed,
        status="queued",
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    worker.submit(run.id)
    db.refresh(run)
    return {"id": run.id, "status": run.status}


@router.get("/{run_id}")
def get_experiment(
    run_id: str,
    _: User = Depends(require_permission("experiments:read")),
    db: Session = Depends(get_db),
):
    run = db.get(ExperimentRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail={"code": "RUN_NOT_FOUND", "message": "Experiment run not found."})
    artifacts = db.query(Artifact).filter_by(run_id=run_id).all()
    return {
        "id": run.id,
        "task_type": run.task_type,
        "owner_id": run.owner_id,
        "status": run.status,
        "provider_identity": run.provider_identity,
        "dataset_versions": run.dataset_versions_json,
        "config": run.config_json,
        "seed": run.seed,
        "summary": run.summary_json,
        "error_code": run.error_code,
        "error_message": run.error_message,
        "artifacts": [{"name": a.name, "kind": a.kind, "content_type": a.content_type} for a in artifacts],
    }


@router.get("/{run_id}/results")
def get_experiment_results(
    run_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(require_permission("experiments:read")),
    db: Session = Depends(get_db),
):
    if not db.get(ExperimentRun, run_id):
        raise HTTPException(status_code=404, detail={"code": "RUN_NOT_FOUND", "message": "Experiment run not found."})
    q = db.query(ExperimentResult).filter_by(run_id=run_id)
    total = q.count()
    rows = q.offset(offset).limit(limit).all()
    return {
        "run_id": run_id,
        "total": total,
        "results": [
            {
                "condition_label": r.condition_label,
                "test_item_id": r.test_item_id,
                "expected_label": r.expected_label,
                "predicted_label": r.predicted_label,
                "valid": r.valid,
                "correct": r.correct,
                "latency_ms": r.latency_ms,
                "prompt_tokens": r.prompt_tokens,
                "completion_tokens": r.completion_tokens,
                "selected_exemplar_ids": r.selected_exemplar_ids,
                "ordering": r.ordering,
                "error_code": r.error_code,
            }
            for r in rows
        ],
    }


@router.get("/{run_id}/traces")
def get_experiment_traces(
    run_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(require_permission("experiments:read")),
    db: Session = Depends(get_db),
):
    if not db.get(ExperimentRun, run_id):
        raise HTTPException(status_code=404, detail={"code": "RUN_NOT_FOUND", "message": "Experiment run not found."})
    q = db.query(TraceEvent).filter_by(run_id=run_id).order_by(TraceEvent.sequence.asc())
    total = q.count()
    events = q.offset(offset).limit(limit).all()
    return {
        "run_id": run_id,
        "total": total,
        "events": [
            {
                "sequence": e.sequence,
                "event_type": e.event_type,
                "timestamp": e.timestamp,
                "duration_ms": e.duration_ms,
                "attributes": e.attributes_json,
            }
            for e in events
        ],
    }


@router.post("/{run_id}/cancel")
def cancel_experiment(
    run_id: str,
    actor: User = Depends(require_permission("experiments:cancel")),
    db: Session = Depends(get_db),
):
    run = db.get(ExperimentRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail={"code": "RUN_NOT_FOUND", "message": "Experiment run not found."})
    # Resource ownership check: researchers can only cancel their own runs (or legacy unowned runs); admins can cancel any
    if actor.role != "admin" and run.owner_id is not None and run.owner_id != actor.id:
        record_audit_event(
            db,
            actor_username=actor.username,
            actor_role=actor.role,
            action="experiments:cancel",
            resource=f"run:{run_id}",
            allowed=False,
            status_code=403,
        )
        raise HTTPException(
            status_code=403,
            detail={"code": "NOT_OWNER", "message": "Only the run owner or an admin can cancel this experiment."},
        )
    signalled = worker.cancel(run_id)
    return {"run_id": run_id, "cancel_requested": signalled}


@router.get("/{run_id}/artifacts/{name}")
def download_artifact(
    run_id: str,
    name: str,
    _: User = Depends(require_permission("experiments:read")),
    db: Session = Depends(get_db),
):
    art = db.query(Artifact).filter_by(run_id=run_id, name=name).first()
    if not art:
        raise HTTPException(status_code=404, detail={"code": "ARTIFACT_NOT_FOUND", "message": "Artifact not found for run."})
    path = worker.artifact_store.resolve_path(art.storage_key)
    if not path.exists():
        raise HTTPException(status_code=404, detail={"code": "ARTIFACT_MISSING", "message": "Artifact file missing on disk."})
    return FileResponse(path, media_type=art.content_type, filename=art.name)
