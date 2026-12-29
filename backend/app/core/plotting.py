from __future__ import annotations

import os
from pathlib import Path
from typing import Any

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib")

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


def render_shot_curve_chart(
    curve_points: list[dict[str, Any]],
    output_path: Path,
    title: str = "Few-Shot Accuracy Curve (50-Item Held-Out Test Set)",
) -> Path:
    shots = [p["shots"] for p in curve_points]
    accs = [p["accuracy"] * 100.0 for p in curve_points]

    fig, ax = plt.subplots(figsize=(7.5, 4.5), dpi=140)
    ax.plot(shots, accs, marker="o", linewidth=2.4, markersize=7, color="#2563eb")
    for x, y in zip(shots, accs):
        ax.annotate(f"{y:.1f}%", (x, y), textcoords="offset points", xytext=(0, 8), ha="center", fontsize=9)
    ax.set_title(title, fontsize=12, fontweight="bold", pad=12)
    ax.set_xlabel("Number of Exemplar Shots (k)", fontsize=10)
    ax.set_ylabel("Accuracy (%)", fontsize=10)
    ax.set_xticks(shots)
    ax.set_ylim(0, 105)
    ax.grid(True, linestyle="--", alpha=0.4)
    fig.tight_layout()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path)
    plt.close(fig)
    return output_path
