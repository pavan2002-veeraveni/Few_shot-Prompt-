from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.normalization import content_hash
from app.models import Dataset, DatasetItem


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
