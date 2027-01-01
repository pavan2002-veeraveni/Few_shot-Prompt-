from __future__ import annotations

import json
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.core.auth import require_permission
from app.core.normalization import content_hash
from app.db import get_db
from app.models import Dataset, DatasetItem, User
from app.schemas import ExemplarCreate, ExemplarUpdate

router = APIRouter(prefix="/api/exemplars", tags=["exemplars"])


def _default_exemplar_dataset(db: Session) -> Dataset:
    ds = db.query(Dataset).filter_by(kind="exemplar").order_by(Dataset.created_at.asc()).first()
    if not ds:
        ds = Dataset(name="demo-exemplars", kind="exemplar", version="v1", description="Curated exemplar bank")
        db.add(ds)
        db.commit()
        db.refresh(ds)
    return ds


@router.get("")
def list_exemplars(
    dataset_id: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(require_permission("exemplars:read")),
    db: Session = Depends(get_db),
):
    ds_id = dataset_id or _default_exemplar_dataset(db).id
    q = db.query(DatasetItem).filter_by(dataset_id=ds_id)
    total = q.count()
    items = q.order_by(DatasetItem.created_at.asc()).offset(offset).limit(limit).all()
    return {
        "dataset_id": ds_id,
        "total": total,
        "items": [
            {
                "id": i.id,
                "dataset_id": i.dataset_id,
                "input_text": i.input_text,
                "expected_label": i.expected_label,
                "metadata": i.metadata_json,
                "licence": i.licence,
                "content_hash": i.content_hash,
            }
            for i in items
        ],
    }


@router.post("", status_code=201)
def create_exemplar(
    payload: ExemplarCreate,
    dataset_id: str | None = None,
    _: User = Depends(require_permission("exemplars:write")),
    db: Session = Depends(get_db),
):
    ds_id = dataset_id or _default_exemplar_dataset(db).id
    h = content_hash(payload.input_text)
    if db.query(DatasetItem).filter_by(dataset_id=ds_id, content_hash=h).first():
        raise HTTPException(status_code=409, detail={"code": "DUPLICATE_EXEMPLAR", "message": "Duplicate normalized exemplar already exists."})
    item = DatasetItem(
        dataset_id=ds_id,
        input_text=payload.input_text.strip(),
        expected_label=payload.expected_label,
        metadata_json=payload.metadata,
        content_hash=h,
        licence=payload.licence,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return {"id": item.id, "dataset_id": item.dataset_id, "content_hash": item.content_hash}


@router.patch("/{item_id}")
def update_exemplar(
    item_id: str,
    payload: ExemplarUpdate,
    _: User = Depends(require_permission("exemplars:write")),
    db: Session = Depends(get_db),
):
    item = db.get(DatasetItem, item_id)
    if not item:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "Exemplar not found."})
    if payload.input_text is not None:
        cleaned_text = payload.input_text.strip()
        new_hash = content_hash(cleaned_text)
        conflict = (
            db.query(DatasetItem)
            .filter_by(dataset_id=item.dataset_id, content_hash=new_hash)
            .filter(DatasetItem.id != item.id)
            .first()
        )
        if conflict:
            raise HTTPException(
                status_code=409,
                detail={"code": "DUPLICATE_EXEMPLAR", "message": "Duplicate normalized exemplar already exists."},
            )
        item.input_text = cleaned_text
        item.content_hash = new_hash
    if payload.expected_label is not None:
        cleaned = payload.expected_label.strip().lower()
        if cleaned not in settings.allowed_labels:
            raise HTTPException(status_code=422, detail={"code": "INVALID_LABEL", "message": f"Allowed: {list(settings.allowed_labels)}"})
        item.expected_label = cleaned
    if payload.metadata is not None:
        item.metadata_json = payload.metadata
    if payload.licence is not None:
        item.licence = payload.licence
    db.commit()
    return {"id": item.id, "updated": True}


@router.delete("/{item_id}")
def delete_exemplar(
    item_id: str,
    _: User = Depends(require_permission("exemplars:write")),
    db: Session = Depends(get_db),
):
    item = db.get(DatasetItem, item_id)
    if not item:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "Exemplar not found."})
    db.delete(item)
    db.commit()
    return {"deleted": True, "id": item_id}


@router.post("/import")
def import_exemplars_jsonl(
    body: dict,
    dataset_id: str | None = None,
    _: User = Depends(require_permission("exemplars:write")),
    db: Session = Depends(get_db),
):
    ds_id = dataset_id or _default_exemplar_dataset(db).id
    raw_jsonl = body.get("jsonl", "")
    if not isinstance(raw_jsonl, str) or not raw_jsonl.strip():
        raise HTTPException(status_code=400, detail={"code": "EMPTY_IMPORT", "message": "Provide non-empty 'jsonl' string."})
    inserted = 0
    errors: list[dict] = []
    seen_hashes: set[str] = set()
    for idx, line in enumerate(raw_jsonl.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            text = str(row.get("input", "")).strip()
            label = str(row.get("output", "")).strip().lower()
            licence = str(row.get("licence", "CC0-1.0")).strip()
            if len(text) < 3 or label not in settings.allowed_labels:
                errors.append({"line": idx, "error": "Invalid input length or disallowed label"})
                continue
            h = content_hash(text)
            if h in seen_hashes or db.query(DatasetItem).filter_by(dataset_id=ds_id, content_hash=h).first():
                errors.append({"line": idx, "error": "Duplicate exemplar"})
                continue
            seen_hashes.add(h)
            db.add(
                DatasetItem(
                    dataset_id=ds_id,
                    input_text=text,
                    expected_label=label,
                    metadata_json=row.get("metadata", {}),
                    content_hash=h,
                    licence=licence,
                )
            )
            inserted += 1
        except Exception as exc:
            errors.append({"line": idx, "error": str(exc)})
    db.commit()
    return {"dataset_id": ds_id, "inserted": inserted, "errors": errors}


@router.get("/export", response_class=PlainTextResponse)
def export_exemplars_jsonl(
    dataset_id: str | None = None,
    _: User = Depends(require_permission("exemplars:read")),
    db: Session = Depends(get_db),
):
    ds_id = dataset_id or _default_exemplar_dataset(db).id
    items = db.query(DatasetItem).filter_by(dataset_id=ds_id).order_by(DatasetItem.created_at.asc()).all()
    lines = [
        json.dumps({
            "id": i.id,
            "input": i.input_text,
            "output": i.expected_label,
            "metadata": i.metadata_json,
            "licence": i.licence,
        })
        for i in items
    ]
    return "\n".join(lines) + ("\n" if lines else "")
