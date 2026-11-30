"""Standalone single-job worker entry point (DIRECTIVE 009 Task 1).

Each worker process executes exactly ONE training job inside its OWN
isolated workdir and then exits - process-level isolation for training
workloads (a misbehaving job can never corrupt another job's state or
share the host process). Launched by the controlled scheduler in
``workers.py`` or directly:

    python -m lightworld_ai.research.training.worker \\
        --spec /path/to/spec.json --workdir /path/to/workdir \\
        --backend-kind deterministic-reference

The spec file carries ``{"manifest": {...}, "manifest_sha256": "...",
"requested_by": "..."}``. Exit code 0 = completed/interrupted (an
interruption is a CONTROLLED outcome, honouring a cancellation request);
1 = failed (the persisted failed state names the exact reason);
2 = the worker could not even submit (gate refusal).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="lightworld-training-worker",
        description="Execute exactly one training job in an isolated process.",
    )
    parser.add_argument("--spec", required=True, help="job spec JSON path")
    parser.add_argument("--workdir", required=True, help="isolated workdir")
    parser.add_argument(
        "--backend-kind", default="deterministic-reference",
        help="training backend kind",
    )
    parser.add_argument("--step-delay", type=float, default=0.0)
    parser.add_argument("--checkpoint-interval", type=int, default=5)
    args = parser.parse_args(argv)

    from lightworld_ai.research.training.execution import (
        TrainingExecutionError,
        build_executor,
    )

    try:
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"worker: unreadable spec file: {exc}", file=sys.stderr)
        return 2

    try:
        executor = build_executor(
            backend_kind=str(args.backend_kind),
            workdir=Path(args.workdir),
            step_delay=args.step_delay,
            checkpoint_interval=args.checkpoint_interval,
        )
        job = executor.submit(
            manifest=spec["manifest"],
            manifest_sha256=str(spec["manifest_sha256"]),
            requested_by=str(spec.get("requested_by", "")),
        )
    except TrainingExecutionError as exc:
        print(f"worker: submission refused: {exc}", file=sys.stderr)
        return 2
    except KeyError as exc:
        print(f"worker: spec missing field: {exc}", file=sys.stderr)
        return 2

    # The durable pointer that lets the scheduler (or any operator)
    # discover which job this process is executing.
    worker_pointer = Path(args.workdir) / "worker.json"
    worker_pointer.write_text(
        json.dumps(
            {
                "job_id": job.job_id,
                "pid": os.getpid(),
                "backend": str(args.backend_kind),
                "started_at": int(time.time()),
            }
        ),
        encoding="utf-8",
    )

    try:
        result = asyncio.run(executor.run(job.job_id))
    except Exception as exc:
        print(f"worker: run crashed: {exc}", file=sys.stderr)
        return 1
    if result.status == "failed":
        print(f"worker: job failed: {result.failure_reason}", file=sys.stderr)
        if getattr(result, "force_exit", False):
            # A HUNG step left an unstoppable worker thread behind
            # (asyncio.to_thread futures cannot be cancelled). The failed
            # state is already persisted on disk; force the process exit
            # so the scheduler reaps a dead worker, never a zombie.
            sys.stderr.flush()
            sys.stdout.flush()
            os._exit(1)  # deliberate: failed state already durable on disk
        return 1
    # completed or interrupted: controlled outcomes.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
