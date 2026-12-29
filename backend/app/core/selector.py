from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any

import numpy as np

from app.core.providers import ModelProvider


@dataclass
class ExemplarRecord:
    id: str
    input_text: str
    expected_label: str
    metadata: dict[str, Any]
    licence: str = "CC0-1.0"


class ExemplarSelector:
    """Supports static selection, dynamic nearest-neighbour similarity, and deterministic ordering."""

    def __init__(self, bank: list[ExemplarRecord], provider: ModelProvider):
        self.bank = list(bank)
        self.provider = provider
        self._bank_vecs: np.ndarray | None = None

    def _ensure_embeddings(self) -> np.ndarray:
        if self._bank_vecs is None:
            if not self.bank:
                self._bank_vecs = np.zeros((0, 1), dtype=np.float64)
            else:
                self._bank_vecs = self.provider.embed([e.input_text for e in self.bank])
        return self._bank_vecs

    def select(
        self,
        query: str,
        k: int,
        mode: str = "dynamic",
        ordering: str = "original",
        seed: int = 42,
    ) -> list[ExemplarRecord]:
        if k <= 0:
            return []
        if k > len(self.bank):
            raise ValueError(f"Requested {k} shots, but exemplar bank only contains {len(self.bank)} items.")

        if mode == "static":
            chosen = list(self.bank[:k])
        elif mode == "dynamic":
            bank_vecs = self._ensure_embeddings()
            q_vec = self.provider.embed([query])[0]
            norms = np.linalg.norm(bank_vecs, axis=1) * max(float(np.linalg.norm(q_vec)), 1e-12)
            sims = (bank_vecs @ q_vec) / np.where(norms == 0, 1.0, norms)
            top_indices = np.argsort(-sims)[:k]
            chosen = [self.bank[int(i)] for i in top_indices]
        else:
            raise ValueError(f"Unsupported selection mode: {mode}")

        return apply_ordering(chosen, ordering=ordering, seed=seed)


def apply_ordering(
    exemplars: list[ExemplarRecord],
    ordering: str = "original",
    seed: int = 42,
) -> list[ExemplarRecord]:
    items = list(exemplars)
    if ordering == "original":
        return items
    if ordering == "reversed":
        return list(reversed(items))
    if ordering == "shuffled":
        rng = random.Random(seed)
        rng.shuffle(items)
        return items
    raise ValueError(f"Unsupported ordering: {ordering}")
