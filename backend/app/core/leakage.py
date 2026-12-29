from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.core.normalization import content_hash, normalize_text


@dataclass
class LeakageOverlap:
    test_item_id: str
    exemplar_id: str
    match_type: str  # "exact" or "normalized_hash"
    normalized_preview: str


@dataclass
class LeakageReport:
    clean: bool
    exemplar_count: int
    test_count: int
    overlap_count: int
    overlaps: list[LeakageOverlap]

    def to_dict(self) -> dict[str, Any]:
        return {
            "clean": self.clean,
            "exemplar_count": self.exemplar_count,
            "test_count": self.test_count,
            "overlap_count": self.overlap_count,
            "overlaps": [
                {
                    "test_item_id": o.test_item_id,
                    "exemplar_id": o.exemplar_id,
                    "match_type": o.match_type,
                    "normalized_preview": o.normalized_preview,
                }
                for o in self.overlaps
            ],
        }


class LeakageDetectedError(Exception):
    def __init__(self, report: LeakageReport):
        super().__init__(
            f"Data leakage detected: {report.overlap_count} test item(s) overlap with exemplar bank."
        )
        self.code = "DATA_LEAKAGE_DETECTED"
        self.report = report


def check_leakage(
    exemplars: list[dict[str, Any]],
    test_items: list[dict[str, Any]],
) -> LeakageReport:
    """Compare exact strings and normalized SHA-256 hashes across exemplar and test datasets."""
    ex_by_exact: dict[str, str] = {}
    ex_by_hash: dict[str, str] = {}

    for ex in exemplars:
        text = ex["input_text"]
        ex_id = str(ex["id"])
        ex_by_exact[text] = ex_id
        ex_by_hash[content_hash(text)] = ex_id

    overlaps: list[LeakageOverlap] = []
    for item in test_items:
        text = item["input_text"]
        tid = str(item["id"])
        norm = normalize_text(text)
        h = content_hash(text)
        if text in ex_by_exact:
            overlaps.append(
                LeakageOverlap(
                    test_item_id=tid,
                    exemplar_id=ex_by_exact[text],
                    match_type="exact",
                    normalized_preview=norm[:80],
                )
            )
        elif h in ex_by_hash:
            overlaps.append(
                LeakageOverlap(
                    test_item_id=tid,
                    exemplar_id=ex_by_hash[h],
                    match_type="normalized_hash",
                    normalized_preview=norm[:80],
                )
            )

    return LeakageReport(
        clean=len(overlaps) == 0,
        exemplar_count=len(exemplars),
        test_count=len(test_items),
        overlap_count=len(overlaps),
        overlaps=overlaps,
    )
