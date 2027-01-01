from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.auth import hash_password
from app.core.normalization import content_hash
from app.models import Dataset, DatasetItem, User

# Deterministic namespace ensures seeded accounts share identical IDs across serverless instances
_SEED_USER_NS = uuid.UUID("7f3d9a1c-5b2e-4f8a-9c6d-1e2f3a4b5c6d")


def seed_default_users(db: Session) -> None:
    """Idempotently seed RBAC accounts using env-overridable demo credentials."""
    defaults = [
        ("admin", os.getenv("SEED_ADMIN_PASSWORD", "Admin@123"), "admin"),
        ("researcher", os.getenv("SEED_RESEARCHER_PASSWORD", "Research@123"), "researcher"),
        ("viewer", os.getenv("SEED_VIEWER_PASSWORD", "Viewer@123"), "viewer"),
    ]
    changed = False
    for username, password, role in defaults:
        if not db.query(User).filter_by(username=username).first():
            db.add(
                User(
                    id=str(uuid.uuid5(_SEED_USER_NS, f"fewshotlab:{username}")),
                    username=username,
                    password_hash=hash_password(password),
                    role=role,
                    is_active=True,
                )
            )
            changed = True
    if changed:
        db.commit()


def seed_demo_datasets(db: Session, data_dir: Path) -> dict[str, str]:
    """Idempotently seed the demo exemplar bank (24 items) and held-out test set (50 items)."""
    ids: dict[str, str] = {}

    for kind, name, filename in [
        ("exemplar", "demo-exemplars", "exemplars.jsonl"),
        ("test", "demo-test-50", "test_set_50.jsonl"),
    ]:
        ds = db.query(Dataset).filter_by(name=name, version="v1").first()
        if not ds:
            ds = Dataset(
                name=name,
                kind=kind,
                version="v1",
                description=f"Licence-safe CC0-1.0 demo {kind} dataset",
            )
            db.add(ds)
            db.flush()

        path = data_dir / filename
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                h = content_hash(row["input"])
                exists = (
                    db.query(DatasetItem)
                    .filter_by(dataset_id=ds.id, content_hash=h)
                    .first()
                )
                if not exists:
                    db.add(
                        DatasetItem(
                            id=f"{ds.id[:8]}-{row['id']}",
                            dataset_id=ds.id,
                            input_text=row["input"],
                            expected_label=row["output"].strip().lower(),
                            metadata_json=row.get("metadata", {}),
                            content_hash=h,
                            licence=row.get("licence", "CC0-1.0"),
                        )
                    )
        ids[kind] = ds.id

    db.commit()
    return ids
