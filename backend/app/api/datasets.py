from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.auth import require_permission
from app.core.leakage import check_leakage
from app.db import get_db
from app.models import Dataset, DatasetItem, User
from app.schemas import DatasetCreate

router = APIRouter(prefix="/api/datasets", tags=["datasets"])


@router.get("")
def list_datasets(
    _: User = Depends(require_permission("datasets:read")),
    db: Session = Depends(get_db),
):
    datasets = db.query(Dataset).order_by(Dataset.created_at.asc()).all()
    counts = dict(
        db.query(DatasetItem.dataset_id, func.count(DatasetItem.id))
        .group_by(DatasetItem.dataset_id)
        .all()
    )
    out = [
        {
            "id": ds.id,
            "name": ds.name,
            "kind": ds.kind,
            "version": ds.version,
            "description": ds.description,
            "item_count": int(counts.get(ds.id, 0)),
        }
        for ds in datasets
    ]
    return {"datasets": out}


@router.post("", status_code=201)
def create_dataset(
    payload: DatasetCreate,
    _: User = Depends(require_permission("datasets:write")),
    db: Session = Depends(get_db),
):
    if db.query(Dataset).filter_by(name=payload.name, version=payload.version).first():
        raise HTTPException(status_code=409, detail={"code": "DATASET_EXISTS", "message": "Dataset name+version already exists."})
    ds = Dataset(name=payload.name, kind=payload.kind, version=payload.version, description=payload.description)
    db.add(ds)
    db.commit()
    db.refresh(ds)
    return {"id": ds.id, "name": ds.name, "kind": ds.kind, "version": ds.version}


@router.get("/leakage-check")
def run_leakage_audit(
    exemplar_dataset_id: str,
    test_dataset_id: str,
    _: User = Depends(require_permission("datasets:read")),
    db: Session = Depends(get_db),
):
    if not db.get(Dataset, exemplar_dataset_id) or not db.get(Dataset, test_dataset_id):
        raise HTTPException(
            status_code=404,
            detail={"code": "DATASET_NOT_FOUND", "message": "Exemplar or test dataset not found."},
        )
    ex_items = db.query(DatasetItem).filter_by(dataset_id=exemplar_dataset_id).all()
    test_items = db.query(DatasetItem).filter_by(dataset_id=test_dataset_id).all()
    rep = check_leakage(
        [{"id": i.id, "input_text": i.input_text} for i in ex_items],
        [{"id": i.id, "input_text": i.input_text} for i in test_items],
    )
    return rep.to_dict()
