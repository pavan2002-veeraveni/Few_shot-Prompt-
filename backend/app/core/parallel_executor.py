from __future__ import annotations

import concurrent.futures
import time
from typing import Callable

from app.core.tool_dispatcher import CallerContext, ToolCallRequest, ToolCallResult, ToolDispatcher


class ParallelToolExecutor:
    """
    Dependency-aware concurrent executor for registered tool calls.
    - Independent parallel_safe tools run concurrently up to max_workers.
    - Non-parallel-safe (side-effecting) and unknown tools run sequentially.
    - Results are ALWAYS returned in deterministic original request order.
    - Partial failures are isolated per tool call without cancelling siblings.
    """

    def __init__(self, dispatcher: ToolDispatcher, max_workers: int = 4) -> None:
        if max_workers < 1:
            raise ValueError("max_workers must be >= 1")
        self.dispatcher = dispatcher
        self.max_workers = max_workers

    def execute_batch(
        self,
        requests: list[ToolCallRequest],
        caller: CallerContext | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> list[ToolCallResult]:
        if not requests:
            return []

        ctx = caller or CallerContext()
        t0 = time.perf_counter()
        results: dict[int, ToolCallResult] = {}

        parallel_items: list[tuple[int, ToolCallRequest]] = []
        sequential_items: list[tuple[int, ToolCallRequest]] = []
        for idx, req in enumerate(requests):
            tool = self.dispatcher.registry.get(req.tool_name)
            if tool is not None and tool.parallel_safe:
                parallel_items.append((idx, req))
            else:
                sequential_items.append((idx, req))

        # Run independent parallel-safe calls concurrently
        if parallel_items:
            if cancel_check and cancel_check():
                for idx, req in parallel_items:
                    results[idx] = ToolCallResult(
                        call_id=req.call_id,
                        tool_name=req.tool_name,
                        ok=False,
                        error_code="CANCELLED",
                        error_message="Batch execution cancelled before dispatch.",
                        correlation_id=ctx.correlation_id,
                    )
            else:
                workers = min(self.max_workers, len(parallel_items))
                with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
                    future_map = {
                        pool.submit(self.dispatcher.dispatch, req, ctx): (idx, req)
                        for idx, req in parallel_items
                    }
                    for fut in concurrent.futures.as_completed(future_map):
                        idx, req = future_map[fut]
                        try:
                            results[idx] = fut.result()
                        except Exception as exc:
                            results[idx] = ToolCallResult(
                                call_id=req.call_id,
                                tool_name=req.tool_name,
                                ok=False,
                                error_code="EXECUTOR_ERROR",
                                error_message=f"{exc.__class__.__name__}: {str(exc)[:240]}",
                                correlation_id=ctx.correlation_id,
                            )

        # Run side-effecting / non-parallel-safe calls strictly sequentially
        for idx, req in sequential_items:
            if cancel_check and cancel_check():
                results[idx] = ToolCallResult(
                    call_id=req.call_id,
                    tool_name=req.tool_name,
                    ok=False,
                    error_code="CANCELLED",
                    error_message="Batch execution cancelled before sequential tool dispatch.",
                    correlation_id=ctx.correlation_id,
                )
            else:
                results[idx] = self.dispatcher.dispatch(req, ctx)

        ordered = [results[i] for i in range(len(requests))]
        wall_ms = (time.perf_counter() - t0) * 1000.0
        sum_ms = sum(r.duration_ms for r in ordered)
        speedup = round(sum_ms / wall_ms, 2) if wall_ms > 0 else 1.0

        self.dispatcher._record_trace(
            "parallel_batch_completed",
            {
                "correlation_id": ctx.correlation_id,
                "total_calls": len(ordered),
                "parallel_count": len(parallel_items),
                "sequential_count": len(sequential_items),
                "succeeded": sum(1 for r in ordered if r.ok),
                "failed": sum(1 for r in ordered if not r.ok),
                "sum_tool_duration_ms": round(sum_ms, 3),
                "wall_clock_ms": round(wall_ms, 3),
                "speedup_factor": speedup,
            },
            duration_ms=wall_ms,
        )
        return ordered

    def execute_stages(
        self,
        stages: list[list[ToolCallRequest]],
        caller: CallerContext | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> list[list[ToolCallResult]]:
        """Execute dependent stages strictly in order; parallelize independent tools within each stage."""
        stage_results: list[list[ToolCallResult]] = []
        for stage in stages:
            stage_results.append(self.execute_batch(stage, caller=caller, cancel_check=cancel_check))
        return stage_results
