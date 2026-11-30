"""Standalone launcher for the training-runtime service.

DIRECTIVE 008 Task 4. Runs the training runtime in its OWN process so
training workloads never share the API server's process.

Usage (environment configuration only):

    python scripts/serve_training_runtime.py

Required:
    LUMI_TRAINING_BACKEND      "deterministic-reference" or "torch-peft"
    LUMI_TRAINING_WORKDIR      job/checkpoint state directory

Optional:
    LUMI_TRAINING_SHARED_SECRET  shared secret for all job operations (required for genuine training)
    LUMI_TRAINING_HOST (default 127.0.0.1),
    LUMI_TRAINING_PORT (default 8022),
    LUMI_TRAINING_CHECKPOINT_INTERVAL (default 5),
    LUMI_TRAINING_STEP_DELAY (reference backend pacing, default 0),
    LUMI_TRAINING_DEVICE / LUMI_TRAINING_DTYPE (torch-peft backend).

The genuine torch-peft backend refuses to construct without torch+peft+
transformers (fail-closed, no substitution). The default
deterministic-reference backend exercises the pipeline only and marks
every result as non-genuine training.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from lightworld_ai.research.training.service import create_training_app  # noqa: E402


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        print(f"missing required environment variable: {name}", file=sys.stderr)
        raise SystemExit(2)
    return value


def main() -> None:
    backend_kind = _required("LUMI_TRAINING_BACKEND")
    workdir = _required("LUMI_TRAINING_WORKDIR")
    host = os.environ.get("LUMI_TRAINING_HOST", "127.0.0.1")
    shared_secret = os.environ.get("LUMI_TRAINING_SHARED_SECRET", "")
    if host not in ("127.0.0.1", "::1", "localhost") and len(shared_secret) < 32:
        raise SystemExit("non-loopback training service requires a strong shared secret")
    app = create_training_app(
        backend_kind=backend_kind,
        workdir=workdir,
        shared_secret=shared_secret,
        checkpoint_interval=int(
            os.environ.get("LUMI_TRAINING_CHECKPOINT_INTERVAL", "5")
        ),
        step_delay=float(os.environ.get("LUMI_TRAINING_STEP_DELAY", "0")),
        device=os.environ.get("LUMI_TRAINING_DEVICE", "cpu"),
        dtype=os.environ.get("LUMI_TRAINING_DTYPE", "float32"),
    )
    import uvicorn

    port = int(os.environ.get("LUMI_TRAINING_PORT", "8022"))
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
