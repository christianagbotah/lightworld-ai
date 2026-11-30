"""The local training-runtime service (DIRECTIVE 008 Task 4).

A STANDALONE ASGI service implementing the ``/jobs`` contract the
platform's ``POST /admin/research/training/execute`` route submits to
(``settings.local_training_url``). It runs in its OWN process so
training workloads never share the API server's process, and it applies
the SAME fail-closed discipline on this side of the boundary:

  * the submitted manifest must RE-VALIDATE here (hash equality with
    the recorded sha256 - the manifest cannot be widened in transit);
  * the model, dataset, resource and authorization gates were already
    validated upstream and the manifest travels with the job - the
    runtime re-verifies the manifest hash and the backend availability,
    and keeps training execution disabled otherwise;
  * job lifecycle endpoints: submit, status, cancel, resume - all
    fail-closed on unknown/mutated jobs.

Default backend: ``deterministic-reference`` for pipeline operation;
the genuine ``torch-peft`` backend refuses to construct without
torch+peft+transformers (fail-closed, no substitution). Every job
result records ``backend`` and ``genuine_training`` so no result can be
misread as evidence of a trained model.
"""
from __future__ import annotations

import asyncio
import hmac

from fastapi import APIRouter, FastAPI, HTTPException, Request

from lightworld_ai.research.training.execution import (
    DETERMINISTIC_REFERENCE,
    TORCH_PEFT,
    TrainingExecutionError,
    build_executor,
)

router = APIRouter()


def _executor_for(request: Request):  # type: ignore[no-untyped-def]
    executor = getattr(request.app.state, "training_executor", None)
    if executor is None:  # pragma: no cover - wiring failure
        raise HTTPException(status_code=503, detail="training executor not configured")
    return executor


def _authorized(request: Request, body: dict[str, object] | None = None) -> None:
    """Authenticate every job operation; legacy body secret is submit-only."""
    secret = str(getattr(request.app.state, "shared_secret", "") or "")
    if not secret:
        return
    provided = request.headers.get("X-Training-Runtime-Secret", "")
    if not provided and body is not None:
        provided = str(body.get("runtime_secret", ""))
    if not hmac.compare_digest(provided, secret):
        raise HTTPException(status_code=401, detail="training runtime secret invalid")


def _reserve_runtime(request: Request) -> None:
    # Single ASGI process, one mutable engine. Admission is synchronous
    # (no await between check and assignment). Multiple worker processes
    # must never share the same training state directory.
    if request.app.state.training_busy:
        raise HTTPException(status_code=409, detail="training runtime already has an active job")
    request.app.state.training_busy = True


async def _run_reserved(request: Request, job_id: str) -> None:
    try:
        await _executor_for(request).run(job_id)
    finally:
        request.app.state.training_busy = False


@router.post("/jobs")
async def submit_job(request: Request) -> dict[str, object]:
    try:
        body = await request.json()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="invalid JSON body") from exc
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="body must be a JSON object")
    _authorized(request, body)
    manifest = body.get("manifest")
    manifest_sha256 = str(body.get("manifest_sha256", "") or "")
    if not isinstance(manifest, dict) or not manifest_sha256:
        raise HTTPException(
            status_code=400,
            detail="a validated training manifest and its sha256 are required",
        )
    executor = _executor_for(request)
    _reserve_runtime(request)
    try:
        job = executor.submit(
            manifest=manifest,
            manifest_sha256=manifest_sha256,
            requested_by=str(body.get("requested_by", "")),
        )
    except TrainingExecutionError as exc:
        request.app.state.training_busy = False
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception:
        request.app.state.training_busy = False
        raise
    # One job may use the mutable backend at a time.
    asyncio.get_running_loop().create_task(_run_reserved(request, job.job_id))
    return {"job_id": job.job_id, "status": job.status, "backend": job.backend_kind}


@router.get("/jobs/{job_id}")
async def job_status(job_id: str, request: Request) -> dict[str, object]:
    _authorized(request)
    executor = _executor_for(request)
    try:
        job = executor.job(job_id)
    except TrainingExecutionError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return job.to_dict()


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(job_id: str, request: Request) -> dict[str, object]:
    _authorized(request)
    executor = _executor_for(request)
    try:
        executor.job(job_id)
    except TrainingExecutionError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    cancelled = executor.cancel(job_id)
    if not cancelled:
        raise HTTPException(
            status_code=409, detail=f"job {job_id} is not currently running"
        )
    return {"job_id": job_id, "cancelled": True}


@router.post("/jobs/{job_id}/resume")
async def resume_job(job_id: str, request: Request) -> dict[str, object]:
    _authorized(request)
    executor = _executor_for(request)
    _reserve_runtime(request)
    try:
        job = await executor.resume(job_id)
    except TrainingExecutionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    finally:
        request.app.state.training_busy = False
    return job.to_dict()


@router.get("/health")
async def health(request: Request) -> dict[str, object]:
    return {
        "status": "alive",
        "backend": getattr(
            getattr(request.app.state, "training_executor", None),
            "_backend_kind",
            "unknown",
        ),
    }


def create_training_app(
    *,
    backend_kind: str = DETERMINISTIC_REFERENCE,
    workdir: str = "training-runtime-state",
    shared_secret: str = "",
    **options: object,
) -> FastAPI:
    """Build the standalone training-runtime ASGI app."""
    if backend_kind not in (DETERMINISTIC_REFERENCE, TORCH_PEFT):
        raise TrainingExecutionError(
            f"unknown training backend kind: {backend_kind!r}"
        )
    if backend_kind == TORCH_PEFT and len(shared_secret) < 32:
        raise TrainingExecutionError("genuine training service requires a strong shared secret")
    executor = build_executor(
        backend_kind=backend_kind, workdir=workdir, **options
    )
    app = FastAPI(
        title="Lightworld Training Runtime",
        version="1",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.training_executor = executor
    app.state.shared_secret = shared_secret
    app.state.training_busy = False
    app.include_router(router)
    return app


__all__ = ["create_training_app"]
