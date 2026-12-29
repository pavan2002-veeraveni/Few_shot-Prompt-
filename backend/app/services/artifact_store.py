from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from app.config import settings


class LocalArtifactStore:
    def __init__(self, base_dir: Path | None = None):
        self.base_dir = base_dir or settings.artifact_dir
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def save_bytes(self, run_id: str, name: str, data: bytes) -> tuple[str, str]:
        safe_name = Path(name).name
        rel = f"{run_id}/{safe_name}"
        target = self.base_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        return rel, digest

    def save_json(self, run_id: str, name: str, payload: dict[str, Any]) -> tuple[str, str]:
        raw = json.dumps(payload, indent=2).encode("utf-8")
        return self.save_bytes(run_id, name, raw)

    def resolve_path(self, storage_key: str) -> Path:
        base = self.base_dir.resolve()
        full = (base / storage_key).resolve()
        if not full.is_relative_to(base):
            raise ValueError("Invalid artifact path")
        return full
