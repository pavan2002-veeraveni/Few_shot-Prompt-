from __future__ import annotations

import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.config import settings
from app.core.evaluation import run_order_effects, run_shot_curve, run_static_vs_dynamic
from app.core.guardrails import GuardrailConfig, TraceCollector
from app.core.leakage import LeakageDetectedError, check_leakage
from app.core.plotting import render_shot_curve_chart
from app.core.providers import build_provider
from app.core.selector import ExemplarRecord
from app.db import SessionLocal
from app.models import Artifact, Dataset, DatasetItem, ExperimentResult, ExperimentRun, TraceEvent
from app.services.artifact_store import LocalArtifactStore


class ExperimentWorker:
    """Bounded in-process background worker with cooperative cancellation."""

    def __init__(self, artifact_store: LocalArtifactStore | None = None):
        self.artifact_store = artifact_store or LocalArtifactStore()
        self._cancel_flags: dict[str, threading.Event] = {}
        self._semaphore = threading.Semaphore(settings.max_concurrent_runs)

    def submit(self, run_id: str) -> None:
        flag = threading.Event()
        self._cancel_flags[run_id] = flag
        if settings.sync_execution:
            # Serverless platforms (e.g., Vercel) freeze execution after HTTP response returns.
            self._execute_run(run_id, flag)
            return
        t = threading.Thread(target=self._execute_run, args=(run_id, flag), daemon=True)
        t.start()

    def cancel(self, run_id: str) -> bool:
        flag = self._cancel_flags.get(run_id)
        if flag:
            flag.set()
            return True
        return False

    def _execute_run(self, run_id: str, cancel_flag: threading.Event) -> None:
        with self._semaphore:
            db: Session = SessionLocal()
            tracer = TraceCollector()
            try:
                run = db.get(ExperimentRun, run_id)
                if not run:
                    return
                run.status = "running"
                run.started_at = datetime.now(timezone.utc)
                db.commit()

                cfg = run.config_json
                ex_items = (
                    db.query(DatasetItem)
                    .filter_by(dataset_id=cfg["exemplar_dataset_id"])
                    .all()
                )
                test_items = (
                    db.query(DatasetItem)
                    .filter_by(dataset_id=cfg["test_dataset_id"])
                    .all()
                )

                exemplars = [
                    ExemplarRecord(
                        id=i.id,
                        input_text=i.input_text,
                        expected_label=i.expected_label,
                        metadata=i.metadata_json or {},
                        licence=i.licence,
                    )
                    for i in ex_items
                ]
                tests = [
                    {
                        "id": i.id,
                        "input_text": i.input_text,
                        "expected_label": i.expected_label,
                    }
                    for i in test_items
                ]

                g_cfg = GuardrailConfig(
                    step_limit=cfg.get("step_limit", settings.default_step_limit),
                    timeout_seconds=cfg.get("timeout_seconds", settings.default_timeout_seconds),
                    max_retries=cfg.get("max_retries", settings.default_max_retries),
                    token_budget=cfg.get("token_budget", settings.default_token_budget),
                )

                provider = build_provider(
                    mode=cfg.get("provider_mode", "mock"),
                    model_name=cfg.get("model_name"),
                )

                task = run.task_type
                if task == "leakage_check":
                    rep = check_leakage(
                        [{"id": e.id, "input_text": e.input_text} for e in exemplars],
                        tests,
                    )
                    payload: dict[str, Any] = {"task": "leakage_check", **rep.to_dict()}
                    tracer.record("leakage_check", payload)
                    summary = payload
                elif task == "static_vs_dynamic":
                    payload = run_static_vs_dynamic(
                        exemplars, tests, provider, k=cfg.get("k", 3), seed=run.seed,
                        guardrail_config=g_cfg, tracer=tracer, cancel_check=cancel_flag.is_set,
                    )
                    summary = {
                        "static": payload["static"],
                        "dynamic": payload["dynamic"],
                        "accuracy_delta_dynamic_minus_static": payload["accuracy_delta_dynamic_minus_static"],
                    }
                    self._persist_outcomes(db, run_id, payload["outcomes"])
                elif task == "shot_curve":
                    payload = run_shot_curve(
                        exemplars, tests, provider,
                        shot_counts=tuple(cfg.get("shot_counts", [0, 1, 3, 5, 8])),
                        selection_mode=cfg.get("selection_mode", "dynamic"),
                        seed=run.seed, guardrail_config=g_cfg, tracer=tracer,
                        cancel_check=cancel_flag.is_set,
                    )
                    summary = {
                        "test_set_size": payload["test_set_size"],
                        "curve": payload["curve"],
                    }
                    self._persist_outcomes(db, run_id, payload["outcomes_by_shot"])
                    # Render shot curve PNG artifact
                    chart_path = self.artifact_store.base_dir / run_id / "shot_curve.png"
                    render_shot_curve_chart(payload["curve"], chart_path)
                    raw_png = chart_path.read_bytes()
                    key, digest = self.artifact_store.save_bytes(run_id, "shot_curve.png", raw_png)
                    db.add(
                        Artifact(
                            run_id=run_id,
                            name="shot_curve.png",
                            kind="chart",
                            storage_key=key,
                            content_type="image/png",
                            sha256_hash=digest,
                        )
                    )
                elif task == "order_effects":
                    payload = run_order_effects(
                        exemplars, tests, provider, k=cfg.get("k", 5),
                        selection_mode=cfg.get("selection_mode", "dynamic"),
                        seed=run.seed, guardrail_config=g_cfg, tracer=tracer,
                        cancel_check=cancel_flag.is_set,
                    )
                    summary = {
                        "conditions": payload["conditions"],
                        "deltas_vs_original": payload["deltas_vs_original"],
                    }
                    self._persist_outcomes(db, run_id, payload["outcomes"])
                else:
                    raise ValueError(f"Unknown task_type: {task}")

                # Save JSON report artifact
                key, digest = self.artifact_store.save_json(run_id, "report.json", payload)
                db.add(
                    Artifact(
                        run_id=run_id,
                        name="report.json",
                        kind="report",
                        storage_key=key,
                        content_type="application/json",
                        sha256_hash=digest,
                    )
                )

                # Persist structured trace events
                for evt in tracer.events:
                    db.add(
                        TraceEvent(
                            run_id=run_id,
                            sequence=evt["sequence"],
                            event_type=evt["event_type"],
                            timestamp=evt["timestamp"],
                            duration_ms=evt["duration_ms"],
                            attributes_json=evt["attributes"],
                        )
                    )

                run.summary_json = summary
                run.status = "cancelled" if cancel_flag.is_set() else "completed"
                run.finished_at = datetime.now(timezone.utc)
                db.commit()
            except LeakageDetectedError as exc:
                run = db.get(ExperimentRun, run_id)
                if run:
                    self._persist_traces(db, run_id, tracer)
                    run.status = "failed"
                    run.error_code = exc.code
                    run.error_message = str(exc)
                    run.summary_json = exc.report.to_dict()
                    run.finished_at = datetime.now(timezone.utc)
                    db.commit()
            except Exception as exc:
                run = db.get(ExperimentRun, run_id)
                if run:
                    self._persist_traces(db, run_id, tracer)
                    run.status = "failed"
                    run.error_code = exc.__class__.__name__.upper()
                    run.error_message = str(exc)[:500]
                    run.finished_at = datetime.now(timezone.utc)
                    db.commit()
            finally:
                self._cancel_flags.pop(run_id, None)
                db.close()

    def _persist_traces(self, db: Session, run_id: str, tracer: TraceCollector) -> None:
        existing = db.query(TraceEvent).filter_by(run_id=run_id).count()
        if existing > 0:
            return
        for evt in tracer.events:
            db.add(
                TraceEvent(
                    run_id=run_id,
                    sequence=evt["sequence"],
                    event_type=evt["event_type"],
                    timestamp=evt["timestamp"],
                    duration_ms=evt["duration_ms"],
                    attributes_json=evt["attributes"],
                )
            )

    def _persist_outcomes(
        self,
        db: Session,
        run_id: str,
        grouped_outcomes: dict[str, list[dict[str, Any]]],
    ) -> None:
        for cond, rows in grouped_outcomes.items():
            for o in rows:
                db.add(
                    ExperimentResult(
                        run_id=run_id,
                        condition_label=str(cond),
                        test_item_id=o["test_item_id"],
                        expected_label=o["expected_label"],
                        predicted_label=o["predicted_label"],
                        valid=o["valid"],
                        correct=o["correct"],
                        latency_ms=o["latency_ms"],
                        prompt_tokens=o["prompt_tokens"],
                        completion_tokens=o["completion_tokens"],
                        selected_exemplar_ids=o["selected_exemplar_ids"],
                        ordering=o["ordering"],
                        error_code=o.get("error_code"),
                    )
                )


worker = ExperimentWorker()
