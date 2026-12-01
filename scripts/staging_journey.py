"""Run a complete model-powered Lumi journey in isolated staging.

DIRECTIVE 010 Task 1: a REAL pretrained model (provisioned and hash-verified
by scripts/provision_model_artifact.py) serves traffic from the ISOLATED
serving runtime (its own process), while the real FastAPI backend in a
SECOND process routes chat through the local-open-weight gateway. The
journey drives genuine HTTP (loopback) through every required capability:

  1.  health + readiness of both processes
  2.  user registration + login (real JWT)
  3.  session creation
  4.  tenant document upload (real multipart upload + scan pipeline)
  5.  grounded streaming chat turn (SSE: route -> provisional deltas ->
      citations -> done) on genuine model output
  6.  document question answering (document QA endpoint)
  7.  mathematical tool routing (capability router + exact calculation)
  8.  conversation history persistence (server-side messages)
  9.  mid-stream cancellation (client disconnect) with runtime counter
      evidence
 10.  concurrent generation (N parallel streaming turns) with wall-clock
      throughput measurement

DIRECTIVE 011 operational runtime corrections verified by this journey:
streaming artifact hashing (no whole-weight-file retention), correct
native-precision (BF16) loading, model-native chat-template rendering,
special-token removal from streamed output, verbatim-evidence + concrete
citation instructions, and the honest separation of answered tasks,
incorrect answers and safe refusals (``--correction-phase`` labels which
evidence set is preserved - BOTH pre-correction and post-correction runs
are kept).

Every step is timed and recorded into a timestamped evidence directory:
deploy/staging_journey/<stamp>/journey.json + journey.md. The script is
honest about what is measured: latency, streaming throughput, process RSS
(from /proc inside each process via the serving runtime's /health), and
observed concurrency behavior. It never qualifies the model for anything:
this is a staging rehearsal, not a production gate.

Usage (from the repo root, on a host with torch+transformers installed):

    python scripts/provision_model_artifact.py \
        --model-id HuggingFaceTB/SmolLM2-135M-Instruct \
        --revision 12fd25f77366fa6b3b4b768ec3050bf629380bac \
        --dest artifacts/SmolLM2-135M-Instruct
    python scripts/staging_journey.py --artifact-dir artifacts/SmolLM2-135M-Instruct
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

import httpx

from lightworld_ai.gateway.weight_verification import (
    hash_tokenizer_files,
    hash_weight_files,
)
from lightworld_ai.text_contract import (
    ABSTENTION_TEMPLATE,
    REPLACED_NOTICE,
)

REFUSAL_FRAGMENTS: tuple[str, ...] = (
    " ".join(ABSTENTION_TEMPLATE.split()).lower(),
    " ".join(REPLACED_NOTICE.split()).lower(),
)

JOURNEY_DOC_NAME = "ghana-vat-levy-note.txt"
JOURNEY_DOC_TEXT = (
    "SYNTHETIC TRAINING NOTE (Lightworld staging fixture, not an official "
    "source).\n"
    "Ghana VAT standard rate: 15 percent.\n"
    "The COVID-19 Health Recovery Levy adds 1 percent on taxable supplies.\n"
    "GETFl levies apply to specified financial services.\n"
    "Effective period noted by the fixture author: 2024 calendar year.\n"
)

# DIRECTIVE 011 correction: VERBATIM EVIDENCE + CONCRETE CITATION
# instructions. The journey asks the model to quote the evidence verbatim
# and attach a concrete bracketed citation to the sentence it supports -
# never a vague reference. The citation-integrity guard downstream stays
# fully enforcing: these instructions strengthen what the model is asked
# to do, they do not weaken any gate.
ANSWER_INSTRUCTION = (
    "Answer using ONLY the provided evidence. Quote the exact evidence "
    "verbatim in your answer and cite the specific evidence item you used "
    "as a bracketed number like [1] at the end of the sentence it "
    "supports. End with the word DONE."
)

GROUNDING_PROMPT = (
    "Evidence:\n[1] Ghana VAT standard rate is 15 percent.\n"
    "[2] The COVID-19 Health Recovery Levy adds 1 percent on taxable supplies.\n"
    f"Question: {ANSWER_INSTRUCTION} What is the Ghana VAT standard rate?\nAnswer:"
)

DOC_QA_PROMPT = (
    f"{ANSWER_INSTRUCTION} According to the uploaded note, what percentage "
    "does the COVID-19 Health Recovery Levy add?\nAnswer:"
)

MATH_PROMPT = "Calculate 144*12. Return only the numeric answer."

# Fixture ground truth for the HONEST outcome separation (DIRECTIVE 011):
# what a correct grounded answer must contain, and what the platform's own
# safe-refusal texts look like (imported lazily so the classifier below
# never depends on the app package for unit testing).
CORRECT_GROUNDED_ANSWER_FRAGMENTS = ("15 percent", "15%")
CORRECT_DOC_QA_ANSWER_FRAGMENTS = ("1 percent", "1%")

OUTCOME_CORRECT = "answered-correct"
OUTCOME_INCORRECT = "answered-incorrect"
OUTCOME_SAFE_REFUSAL = "safe-refusal"

# Model-side refusal wording (a safe refusal the MODEL itself issued -
# distinct from the platform's withheld/abstention notices).
MODEL_REFUSAL_MARKERS: tuple[str, ...] = (
    "cannot determine",
    "cannot answer",
    "cannot verify",
    "do not have",
    "does not have",
    "does not contain",
    "does not mention",
    "not mentioned",
    "unable to",
    "no information",
)


def classify_answer_outcome(
    *,
    final_content: str,
    grounded: bool | None,
    replaced: bool | None,
    citation_count: int,
    correct_fragments: tuple[str, ...],
    refusal_fragments: tuple[str, ...],
) -> str:
    """Classify ONE answering task honestly (DIRECTIVE 011 correction 6).

    Three mutually exclusive outcomes, never conflated:

    * ``safe-refusal`` - no answer was issued because it was SAFELY
      refused: the platform's citation guard replaced an unverifiable
      draft, the platform issued its abstention notice, the terminal
      content is empty, or the model itself declined to answer. A
      refusal is an integrity PASS, not a task success and not an
      incorrect answer - it is reported SEPARATELY.
    * ``answered-correct`` - an answer was produced and its substance
      carries the fixture's true value (the grounding/citation metadata
      is recorded alongside, never silently merged).
    * ``answered-incorrect`` - an answer was produced whose substance
      does not carry the fixture's true value.
    """
    content = " ".join((final_content or "").split()).lower()
    if replaced:
        return OUTCOME_SAFE_REFUSAL
    if any(fragment in content for fragment in refusal_fragments):
        return OUTCOME_SAFE_REFUSAL
    if not content:
        return OUTCOME_SAFE_REFUSAL
    normalized_fragments = tuple(
        " ".join(fragment.split()).lower() for fragment in correct_fragments
    )
    if any(fragment in content for fragment in normalized_fragments):
        return OUTCOME_CORRECT
    # A terminal answer that is neither the platform's refusal text nor
    # the fixture's truth: it is either the model's own safe refusal
    # (unverifiable + refusal wording) or a genuine incorrect answer.
    model_refused = any(marker in content for marker in MODEL_REFUSAL_MARKERS)
    if model_refused and not grounded and citation_count == 0:
        return OUTCOME_SAFE_REFUSAL
    return OUTCOME_INCORRECT


class JourneyStep:
    """One recorded journey step."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.ok = False
        self.detail: dict[str, object] = {}
        self.error: str = ""
        self.started = time.perf_counter()
        self.finished = 0.0

    def finish(self, ok: bool, **detail: object) -> None:
        self.finished = time.perf_counter()
        self.ok = ok
        self.detail = detail
        self.seconds = round(self.finished - self.started, 3)

    def fail(self, message: str) -> None:
        self.finish(False, error=message)
        raise JourneyError(f"{self.name}: {message}")

    def to_dict(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "name": self.name,
            "ok": self.ok,
            "seconds": getattr(self, "seconds", None),
        }
        payload.update(self.detail)
        if self.error:
            payload["error"] = self.error
        return payload


class JourneyError(RuntimeError):
    pass


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for(url: str, timeout: float, step: JourneyStep) -> None:
    deadline = time.monotonic() + timeout
    last = ""
    while time.monotonic() < deadline:
        try:
            response = httpx.get(url, timeout=5.0)
            if response.status_code == 200:
                waited = round(timeout - (deadline - time.monotonic()), 1)
                step.finish(True, url=url, waited_seconds=waited)
                return
            last = f"HTTP {response.status_code}: {response.text[:200]}"
        except Exception as exc:
            last = f"{type(exc).__name__}: {exc}"
        time.sleep(1.0)
    step.fail(f"not ready within {timeout}s ({url}): {last}")


def _launch_serving_runtime(
    artifact_dir: Path, step: JourneyStep
) -> tuple[subprocess.Popen[bytes], int, dict[str, object]]:
    manifest = json.loads((artifact_dir / "manifest.json").read_text())
    # Offline re-verification BEFORE anything serves traffic (fail-closed).
    weights = hash_weight_files(artifact_dir)
    if weights["combined_sha256"] != manifest["artifact_sha256"]:
        step.fail("artifact drift detected before launch")
    engine_kind = str(manifest.get("engine", "transformers"))
    if engine_kind == "llamacpp":
        # GGUF artifact: the tokenizer is EMBEDDED in the model file itself;
        # there is no separate tokenizer artifact set to hash (honestly
        # recorded, never faked). The weight verification above already
        # covers the whole GGUF. A manifest claiming a separate tokenizer
        # hash for a GGUF is a fabrication and is refused.
        if str(manifest.get("tokenizer_sha256", "")):
            step.fail(
                "llamacpp manifest must not claim a separate tokenizer hash"
            )
    else:
        tokenizer = hash_tokenizer_files(artifact_dir)
        if tokenizer["combined_sha256"] != manifest["tokenizer_sha256"]:
            step.fail("tokenizer drift detected before launch")

    port = _free_port()
    env = os.environ.copy()
    env.update(
        {
            "LUMI_SERVING_ARTIFACT_DIR": str(artifact_dir),
            "LUMI_SERVING_ARTIFACT_SHA256": str(manifest["artifact_sha256"]),
            "LUMI_SERVING_ALIAS": str(manifest["model_identity"]),
            "LUMI_SERVING_IDENTITY": str(manifest["model_identity"]),
            "LUMI_SERVING_VERSION": str(manifest["model_version"]),
            "LUMI_SERVING_TOKENIZER_REVISION": str(manifest["tokenizer_revision"]),
            "LUMI_SERVING_TOKENIZER_SHA256": str(manifest.get("tokenizer_sha256", "")),
            "LUMI_SERVING_HOST": "127.0.0.1",
            "LUMI_SERVING_PORT": str(port),
            "LUMI_SERVING_MAX_CONCURRENT": "3",
            "LUMI_SERVING_CONTEXT_WINDOW": str(
                manifest.get("context_window_tokens", 4096)
            ),
            "LUMI_SERVING_MAX_TOKENS": "64",
            "LUMI_SERVING_TIMEOUT_SECONDS": "120",
            "LUMI_SERVING_MAX_ARTIFACT_BYTES": str(
                manifest.get("max_artifact_bytes", 2 * 1024**3)
            ),
            "LUMI_SERVING_DEVICE": "cpu",
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "TOKENIZERS_PARALLELISM": "false",
        }
    )
    if engine_kind == "llamacpp":
        # The genuine llama.cpp runtime: llama-server spawns from the
        # operator-provisioned binary (explicit argv, authenticated with an
        # ephemeral key, GGUF embedded chat template via --jinja).
        env.update(
            {
                "LUMI_SERVING_ENGINE": "llamacpp",
                "LUMI_SERVING_DTYPE": "not-applicable-gguf",
                "LUMI_LLAMA_SERVER_BIN": str(manifest["llama_server_bin"]),
                "LUMI_LLAMA_SERVER_PORT": str(_free_port()),
                "LUMI_LLAMA_THREADS": str(manifest.get("llama_threads", 2)),
                "LUMI_LLAMA_EXTRA_ARGS": str(
                    manifest.get("llama_extra_args", "--no-webui")
                ),
                "LUMI_LLAMA_STARTUP_TIMEOUT": str(
                    manifest.get("llama_startup_timeout", 900)
                ),
                "LUMI_LLAMA_REQUEST_TIMEOUT": "300",
            }
        )
    else:
        env.update(
            {
                "LUMI_SERVING_ENGINE": "transformers",
                # DIRECTIVE 011 correction: load the checkpoint's NATIVE
                # precision (BF16 stays BF16) instead of silently upcasting.
                "LUMI_SERVING_DTYPE": "auto",
            }
        )
    process = subprocess.Popen(
        [sys.executable, str(REPO_ROOT / "scripts" / "serve_local_model.py")],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return process, port, manifest


def _launch_api(
    local_inference_url: str, manifest: dict[str, object]
) -> tuple[subprocess.Popen[bytes], int, Path]:
    port = _free_port()
    workdir = Path(
        os.environ.get("LUMI_JOURNEY_WORKDIR", "")
        or (REPO_ROOT / "deploy" / "staging_journey" / "_run")
    )
    workdir.mkdir(parents=True, exist_ok=True)
    db_url = f"sqlite+aiosqlite:///{workdir / 'journey.db'}"
    # Bootstrap the staging schema BEFORE the API process starts (dev/
    # staging convenience bootstrap; production uses Alembic exclusively).
    import asyncio as _asyncio

    from lightworld_ai.db import create_engine_from_url, init_dev_tables

    async def _bootstrap() -> None:
        engine = create_engine_from_url(db_url)
        await init_dev_tables(engine)
        await engine.dispose()

    _asyncio.run(_bootstrap())
    env = os.environ.copy()
    env.update(
        {
            "LIGHTWORLD_ENVIRONMENT": "staging",
            "LIGHTWORLD_DATABASE_URL": db_url,
            "LIGHTWORLD_CHAT_PROVIDER": "local-open-weight",
            "LIGHTWORLD_LOCAL_INFERENCE_URL": local_inference_url,
            "LIGHTWORLD_LOCAL_MODEL_IDENTITY": str(manifest["model_identity"]),
            "LIGHTWORLD_LOCAL_MODEL_VERSION": str(manifest["model_version"]),
            "LIGHTWORLD_LOCAL_MODEL_ARTIFACT_SHA256": str(manifest["artifact_sha256"]),
            "LIGHTWORLD_LOCAL_TOKENIZER_REVISION": str(manifest["tokenizer_revision"]),
            "LIGHTWORLD_LOCAL_RUNTIME_CONFIG_SHA256": "staging-journey-config-v1",
            "LIGHTWORLD_EXTERNAL_INFERENCE_VERIFIED": "true",
            "LIGHTWORLD_GLOBAL_RATE_LIMIT_PER_MINUTE": "10000",
            "LIGHTWORLD_CHAT_RATE_LIMIT_PER_MINUTE": "10000",
            # Staging requires a REAL scan verdict: the local signature
            # scanner issues genuine performed+clean verdicts without a
            # clamd daemon (provenance records the bounded scope honestly).
            "LIGHTWORLD_MALWARE_SCANNER": "signature",
            "TOKENIZERS_PARALLELISM": "false",
        }
    )
    process = subprocess.Popen(
        [
            sys.executable, "-m", "uvicorn",
            "lightworld_ai.api.app:create_app",
            "--factory",
            "--host", "127.0.0.1",
            "--port", str(port),
            "--log-level", "warning",
        ],
        env=env,
        cwd=str(REPO_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return process, port, workdir


def _sse_events(response_lines: list[str]) -> list[tuple[str, dict[str, object]]]:
    events: list[tuple[str, dict[str, object]]] = []
    event_name = ""
    data_buffer = ""
    for line in response_lines:
        line = line.rstrip("\n")
        if line.startswith("event: "):
            event_name = line.removeprefix("event: ").strip()
            data_buffer = ""
        elif line.startswith("data: ") and event_name:
            data_buffer += line.removeprefix("data: ")
        elif not line.strip() and event_name:
            try:
                events.append((event_name, json.loads(data_buffer)))
            except json.JSONDecodeError:
                events.append((event_name, {"raw": data_buffer}))
            event_name = ""
            data_buffer = ""
    return events


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def run_journey(args: argparse.Namespace) -> dict[str, object]:
    artifact_dir = args.artifact_dir.resolve()
    steps: list[JourneyStep] = []
    evidence: dict[str, object] = {
        "directive": "DIRECTIVE 011 - operational runtime corrections journey",
        "scope": (
            "isolated staging rehearsal with verified pretrained weights; "
            "NOT production qualification"
        ),
        "started_at": datetime.now(UTC).isoformat(),
        "model_identity": "",
        "correction_phase": str(getattr(args, "correction_phase", "post-correction")),
        "prompts": {
            "answer_instruction": ANSWER_INSTRUCTION,
            "grounding_prompt": GROUNDING_PROMPT,
            "doc_qa_prompt": DOC_QA_PROMPT,
            "math_prompt": MATH_PROMPT,
        },
        "steps": [],
    }

    def record(step: JourneyStep) -> None:
        steps.append(step)
        evidence["steps"] = [s.to_dict() for s in steps]  # type: ignore[index]
        print(f"  [{'OK' if step.ok else 'FAIL'}] {step.name} ({getattr(step, 'seconds', '?')}s)")

    serving_proc: subprocess.Popen[bytes] | None = None
    api_proc: subprocess.Popen[bytes] | None = None
    try:
        # ---- 1. artifact pre-flight (offline re-verification) -----------
        step = JourneyStep("artifact-preflight")
        manifest = json.loads((artifact_dir / "manifest.json").read_text())
        weights = hash_weight_files(artifact_dir)
        ok = weights["combined_sha256"] == manifest["artifact_sha256"]
        if not ok:
            step.fail("artifact hash does not match manifest")
        evidence["model_identity"] = str(manifest["model_identity"])
        evidence["model_version"] = str(manifest["model_version"])
        evidence["artifact_sha256"] = str(manifest["artifact_sha256"])
        step.finish(
            True,
            file_count=manifest["artifact_file_count"],
            total_bytes=manifest["artifact_total_bytes"],
        )
        record(step)

        # ---- 2. serving runtime process --------------------------------
        step = JourneyStep("serving-runtime-launch")
        serving_proc, serving_port, manifest = _launch_serving_runtime(artifact_dir, step)
        _wait_for(f"http://127.0.0.1:{serving_port}/ready", args.serving_timeout, step)
        record(step)
        serving_base = f"http://127.0.0.1:{serving_port}"

        step = JourneyStep("serving-identity-verification")
        models = httpx.get(f"{serving_base}/v1/models", timeout=10.0).json()
        identity = httpx.get(f"{serving_base}/v1/identity", timeout=10.0).json()
        # OpenAI-compatible listing: {"object": "list", "data": [{"id": ...}]}
        served = [
            entry.get("id")
            for entry in (models.get("data") or [])
            if isinstance(entry, dict)
        ]
        if manifest["model_identity"] not in served:
            step.fail(f"serving runtime does not report the pinned identity: {served}")
        step.finish(True, served_models=served, identity=identity.get("model_identity"))
        record(step)

        # ---- 3. API process (real FastAPI over real HTTP) ---------------
        step = JourneyStep("api-launch")
        api_proc, api_port, _workdir = _launch_api(serving_base, manifest)
        _wait_for(f"http://127.0.0.1:{api_port}/api/v1/ready", args.api_timeout, step)
        record(step)
        api_base = f"http://127.0.0.1:{api_port}"

        step = JourneyStep("serving-process-memory")
        health = httpx.get(f"{serving_base}/health", timeout=10.0).json()
        rss_kib = health.get("process_rss_kib")
        peak_kib = health.get("peak_rss_kib")
        # The llama.cpp engine reports its SUBPROCESS memory (the heaviest
        # consumer) alongside this app's own RSS - never estimated.
        engine_rss_kib = health.get("engine_process_rss_kib")
        engine_peak_kib = health.get("engine_process_peak_rss_kib")
        step.finish(
            True,
            process_rss_kib=rss_kib,
            peak_rss_kib=peak_kib,
            engine_process_rss_kib=engine_rss_kib,
            engine_process_peak_rss_kib=engine_peak_kib,
            engine_loaded=health.get("loaded"),
        )
        evidence["serving_process_memory"] = {
            "rss_kib": rss_kib,
            "peak_kib": peak_kib,
            "engine_process_rss_kib": engine_rss_kib,
            "engine_process_peak_rss_kib": engine_peak_kib,
        }
        record(step)

        # ---- 4. registration + login ------------------------------------
        step = JourneyStep("register-login")
        user_email = f"journey-{uuid.uuid4().hex[:8]}@staging.lightworld-ai.dev"
        reg = httpx.post(
            f"{api_base}/api/v1/auth/register",
            json={
                "email": user_email,
                "password": "Journey-Password-010!",
                "display_name": "Staging Journey",
            },
            timeout=30.0,
        )
        if reg.status_code != 201:
            step.fail(f"register failed: HTTP {reg.status_code} {reg.text[:300]}")
        login = httpx.post(
            f"{api_base}/api/v1/auth/login",
            json={"email": user_email, "password": "Journey-Password-010!"},
            timeout=30.0,
        )
        if login.status_code != 200:
            step.fail(f"login failed: HTTP {login.status_code} {login.text[:300]}")
        token = login.json()["access_token"]
        step.finish(True, email=user_email)
        record(step)
        headers = _auth_headers(token)

        # ---- 5. session creation ----------------------------------------
        step = JourneyStep("session-create")
        created = httpx.post(
            f"{api_base}/api/v1/sessions",
            json={"title": "D010 staging journey"},
            headers=headers,
            timeout=30.0,
        )
        if created.status_code != 201:
            step.fail(f"session create failed: HTTP {created.status_code} {created.text[:300]}")
        session_id = created.json()["session_id"]
        step.finish(True, session_id=session_id)
        record(step)

        # ---- 6. tenant document upload ----------------------------------
        step = JourneyStep("document-upload")
        upload = httpx.post(
            f"{api_base}/api/v1/documents",
            files={"file": (JOURNEY_DOC_NAME, JOURNEY_DOC_TEXT.encode(), "text/plain")},
            headers=headers,
            timeout=60.0,
        )
        if upload.status_code != 201:
            step.fail(f"document upload failed: HTTP {upload.status_code} {upload.text[:300]}")
        document_id = upload.json()["document_id"]
        step.finish(True, document_id=document_id, name=JOURNEY_DOC_NAME)
        record(step)

        # ---- 7. grounded streaming chat turn ----------------------------
        # SSE frames arrive in HTTP chunks that do NOT align with frame
        # boundaries - accumulate and split on the "\n\n" terminator.
        step = JourneyStep("grounded-streaming-turn")
        stream_start = time.perf_counter()
        first_delta_seconds = None
        deltas: list[str] = []
        final_payload: dict[str, object] | None = None
        frame_buffer = ""
        with httpx.stream(
            "POST",
            f"{api_base}/api/v1/chat",
            json={
                "session_id": session_id,
                "message": GROUNDING_PROMPT,
                "attachment_document_ids": [document_id],
            },
            headers=headers,
            timeout=120.0,
        ) as stream:
            for raw_chunk in stream.iter_bytes():
                frame_buffer += (
                    raw_chunk.decode(errors="replace")
                    if isinstance(raw_chunk, bytes)
                    else str(raw_chunk)
                )
                while "\n\n" in frame_buffer:
                    frame, frame_buffer = frame_buffer.split("\n\n", 1)
                    event_name = ""
                    data_buffer = ""
                    for line in frame.splitlines():
                        if line.startswith("event: "):
                            event_name = line.removeprefix("event: ").strip()
                            data_buffer = ""
                        elif line.startswith("data: ") and event_name:
                            data_buffer += line.removeprefix("data: ")
                    if not event_name or not data_buffer:
                        continue
                    try:
                        payload = json.loads(data_buffer)
                    except json.JSONDecodeError:
                        continue
                    if event_name == "delta":
                        if first_delta_seconds is None:
                            first_delta_seconds = round(
                                time.perf_counter() - stream_start, 3
                            )
                        deltas.append(str(payload.get("content", "")))
                    elif event_name == "done":
                        final_payload = payload
        total_seconds = round(time.perf_counter() - stream_start, 3)
        if final_payload is None:
            step.fail("no done event received on the grounded turn")
            raise JourneyError("grounded turn ended without a done event")
        final_content = str(final_payload.get("content", ""))
        streamed_joined = "".join(deltas)
        citations = final_payload.get("citations", [])
        citation_count = len(citations) if isinstance(citations, list) else 0
        grounded_flag = final_payload.get("grounded")
        replaced_flag = final_payload.get("replaced")
        # DIRECTIVE 011 correction 6: HONEST SEPARATION of answered tasks,
        # incorrect answers and safe refusals for this capability turn.
        grounded_outcome = classify_answer_outcome(
            final_content=final_content,
            grounded=grounded_flag if isinstance(grounded_flag, bool) else None,
            replaced=replaced_flag if isinstance(replaced_flag, bool) else None,
            citation_count=citation_count,
            correct_fragments=CORRECT_GROUNDED_ANSWER_FRAGMENTS,
            refusal_fragments=REFUSAL_FRAGMENTS,
        )
        step.finish(
            True,
            time_to_first_delta_seconds=first_delta_seconds,
            total_seconds=total_seconds,
            provisional_chars=len(streamed_joined),
            final_content=final_content[:400],
            final_matches_provisional_prefix=(
                streamed_joined.startswith(final_content[:64])
                or final_content.startswith(streamed_joined[:64])
            ),
            grounded=grounded_flag,
            citation_count=citation_count,
            replaced=replaced_flag,
            outcome=grounded_outcome,
        )
        evidence["grounded_turn"] = {
            "time_to_first_delta_seconds": first_delta_seconds,
            "total_seconds": total_seconds,
            "provisional_chars": len(streamed_joined),
            "citations": citations,
            "outcome": grounded_outcome,
        }
        record(step)

        # ---- 8. document question answering -----------------------------
        step = JourneyStep("document-question-answering")
        doc_qa_start = time.perf_counter()
        qa = httpx.post(
            f"{api_base}/api/v1/documents/{document_id}/question",
            json={"question": DOC_QA_PROMPT},
            headers=headers,
            timeout=120.0,
        )
        qa_seconds = round(time.perf_counter() - doc_qa_start, 3)
        if qa.status_code != 200:
            step.fail(f"document QA failed: HTTP {qa.status_code} {qa.text[:300]}")
        qa_body = qa.json()
        model_qa = qa_body.get("model_qa") or {}
        qa_answer = str(model_qa.get("answer", ""))
        qa_citations = model_qa.get("citations", []) or []
        # DIRECTIVE 011 correction 6: honest separation for document QA too.
        qa_grounded = model_qa.get("grounded")
        qa_outcome = classify_answer_outcome(
            final_content=qa_answer,
            grounded=qa_grounded if isinstance(qa_grounded, bool) else None,
            replaced=False,
            citation_count=len(qa_citations) if isinstance(qa_citations, list) else 0,
            correct_fragments=CORRECT_DOC_QA_ANSWER_FRAGMENTS,
            refusal_fragments=REFUSAL_FRAGMENTS,
        )
        step.finish(
            True,
            seconds=qa_seconds,
            answer=qa_answer[:400],
            citations=len(qa_citations) if isinstance(qa_citations, list) else 0,
            grounded=qa_grounded,
            violations=(model_qa.get("violations", []) or [])[:5],
            consistent=model_qa.get("consistent"),
            keyword_matches=len((qa_body.get("keyword_lookup") or {}).get("matches", [])),
            outcome=qa_outcome,
        )
        record(step)

        # ---- 9. mathematical tool routing -------------------------------
        step = JourneyStep("math-tool-routing")
        analyzed = httpx.post(
            f"{api_base}/api/v1/routing/analyze",
            json={"message": MATH_PROMPT},
            headers=headers,
            timeout=30.0,
        )
        calc = httpx.post(
            f"{api_base}/api/v1/routing/calculate",
            json={"expression": "144*12"},
            headers=headers,
            timeout=30.0,
        )
        if analyzed.status_code != 200 or calc.status_code != 200:
            step.fail(
                f"routing failed: analyze HTTP {analyzed.status_code}, "
                f"calculate HTTP {calc.status_code}"
            )
        calc_payload = calc.json().get("result", {})
        calc_value = calc_payload.get("result") if isinstance(calc_payload, dict) else None
        if calc_value != "1728":
            step.fail(f"calculation wrong: {calc_value!r} != '1728'")
        decision = analyzed.json().get("decision") or {}
        calc_verified = (
            calc_payload.get("verified") if isinstance(calc_payload, dict) else None
        )
        step.finish(
            True,
            routed_capability=decision.get("capability"),
            result=calc_value,
            verified=calc_verified,
            outcome=(
                OUTCOME_CORRECT if calc_verified else OUTCOME_INCORRECT
            ),
        )
        record(step)

        # ---- 10. conversation history ------------------------------------
        step = JourneyStep("conversation-history")
        detail = httpx.get(
            f"{api_base}/api/v1/sessions/{session_id}", headers=headers, timeout=30.0
        ).json()
        messages = detail.get("messages", [])
        roles = [m.get("role") for m in messages]
        if "user" not in roles or "assistant" not in roles:
            step.fail(f"history incomplete: roles={roles}")
        step.finish(True, message_count=len(messages), roles=roles)
        record(step)

        # ---- 11. mid-stream cancellation ---------------------------------
        step = JourneyStep("mid-stream-cancellation")
        cancelled_session = httpx.post(
            f"{api_base}/api/v1/sessions",
            json={"title": "D010 cancellation"},
            headers=headers,
            timeout=30.0,
        ).json()["session_id"]
        stats_before = httpx.get(f"{serving_base}/v1/stats", timeout=10.0).json()
        with httpx.stream(
            "POST",
            f"{api_base}/api/v1/chat",
            json={"session_id": cancelled_session, "message": GROUNDING_PROMPT},
            headers=headers,
            timeout=120.0,
        ) as stream:
            seen_delta = False
            for raw_line in stream.iter_lines():
                line = raw_line if isinstance(raw_line, str) else raw_line.decode()
                if line.startswith("event: delta"):
                    seen_delta = True
                    break  # disconnect mid-stream: client-side cancellation
        # The abort is processed asynchronously; poll briefly for the
        # runtime counter to move so the recorded number is the REAL final
        # state, not a race artifact.
        deadline = time.monotonic() + 5.0
        stats_after = httpx.get(f"{serving_base}/v1/stats", timeout=10.0).json()
        while (
            int(stats_after.get("generations_cancelled", 0))
            == int(stats_before.get("generations_cancelled", 0))
            and time.monotonic() < deadline
        ):
            time.sleep(0.25)
            stats_after = httpx.get(f"{serving_base}/v1/stats", timeout=10.0).json()
        detail_after = httpx.get(
            f"{api_base}/api/v1/sessions/{cancelled_session}", headers=headers, timeout=30.0
        ).json()
        cancelled_count = int(stats_after.get("generations_cancelled", 0)) - int(
            stats_before.get("generations_cancelled", 0)
        )
        roles_after = [m.get("role") for m in detail_after.get("messages", [])]
        step.finish(
            True,
            saw_provisional_delta=seen_delta,
            runtime_cancelled_delta=cancelled_count,
            persisted_roles_after_disconnect=roles_after,
        )
        evidence["cancellation"] = {
            "saw_provisional_delta": seen_delta,
            "runtime_cancelled_delta": cancelled_count,
        }
        record(step)

        # ---- 12. concurrency ---------------------------------------------
        step = JourneyStep("concurrent-generations")
        concurrency = max(2, args.concurrency)
        sessions = []
        for index in range(concurrency):
            sid = httpx.post(
                f"{api_base}/api/v1/sessions",
                json={"title": f"D010 concurrency {index}"},
                headers=headers,
                timeout=30.0,
            ).json()["session_id"]
            sessions.append(sid)
        import asyncio

        async def _parallel_turns() -> list[tuple[bool, float, int]]:
            import httpx as _httpx

            async def _one(sid: str) -> tuple[bool, float, int]:
                started = time.perf_counter()
                char_count = 0
                ok = False
                async with _httpx.AsyncClient(timeout=180.0) as client:
                    async with client.stream(
                        "POST",
                        f"{api_base}/api/v1/chat",
                        json={"session_id": sid, "message": GROUNDING_PROMPT},
                        headers=headers,
                    ) as stream:
                        async for chunk in stream.aiter_bytes():
                            char_count += len(chunk)
                            if b"event: done" in chunk:
                                ok = True
                return ok, round(time.perf_counter() - started, 3), char_count

            return await asyncio.gather(*[_one(s) for s in sessions])

        concurrency_start = time.perf_counter()
        outcomes = asyncio.run(_parallel_turns())
        concurrency_seconds = round(time.perf_counter() - concurrency_start, 3)
        all_ok = all(o[0] for o in outcomes)
        if not all_ok:
            step.fail(f"some concurrent turns failed: {outcomes}")
        step.finish(
            True,
            concurrency=concurrency,
            wall_seconds=concurrency_seconds,
            per_turn_seconds=[o[1] for o in outcomes],
            bytes_received=[o[2] for o in outcomes],
        )
        evidence["concurrency"] = {
            "concurrency": concurrency,
            "wall_seconds": concurrency_seconds,
            "per_turn_seconds": [o[1] for o in outcomes],
        }
        record(step)

        # ---- 13. final serving stats --------------------------------------
        step = JourneyStep("serving-final-stats")
        final_stats = httpx.get(f"{serving_base}/v1/stats", timeout=10.0).json()
        step.finish(
            True,
            generations_started=final_stats.get("generations_started"),
            generations_completed=final_stats.get("generations_completed"),
            generations_cancelled=final_stats.get("generations_cancelled"),
            generations_failed=final_stats.get("generations_failed"),
            peak_rss_kib=final_stats.get("peak_rss_kib"),
            engine_loaded_dtype=final_stats.get("engine_loaded_dtype"),
            engine_last_template_mode=final_stats.get("engine_last_template_mode"),
        )
        evidence["serving_final_stats"] = {k: v for k, v in final_stats.items()}
        # Preserve the runtime's own correction labels (identity evidence).
        identity_payload = httpx.get(
            f"{serving_base}/v1/identity", timeout=10.0
        ).json()
        evidence["serving_identity"] = {
            "artifact_read_mode": identity_payload.get("artifact_read_mode"),
            "loaded_dtype": identity_payload.get("loaded_dtype"),
            "engine_is_neural": identity_payload.get("engine_is_neural"),
        }
        record(step)

        # ---- 14. honest capability-outcome separation (DIRECTIVE 011) ----
        task_outcomes = [
            {"task": "grounded-streaming-turn", "outcome": grounded_outcome},
            {"task": "document-question-answering", "outcome": qa_outcome},
            {
                "task": "math-tool-routing",
                "outcome": (
                    OUTCOME_CORRECT if calc_verified else OUTCOME_INCORRECT
                ),
            },
        ]
        correct_count = sum(1 for t in task_outcomes if t["outcome"] == OUTCOME_CORRECT)
        incorrect_count = sum(
            1 for t in task_outcomes if t["outcome"] == OUTCOME_INCORRECT
        )
        refusal_count = sum(
            1 for t in task_outcomes if t["outcome"] == OUTCOME_SAFE_REFUSAL
        )
        evidence["capability_outcomes"] = {
            "tasks": task_outcomes,
            "answered_tasks": correct_count + incorrect_count,
            "correct_answers": correct_count,
            "incorrect_answers": incorrect_count,
            "safe_refusals": refusal_count,
            "note": (
                "Honest separation (DIRECTIVE 011): safe refusals - the "
                "integrity gate withholding an unverifiable draft or an "
                "abstention - are counted SEPARATELY from answered tasks. "
                "They are integrity passes, not task successes and not "
                "incorrect answers; they are excluded from both the correct "
                "and incorrect counts."
            ),
        }

    finally:
        for proc in (api_proc, serving_proc):
            if proc is not None and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.kill()

    evidence["finished_at"] = datetime.now(UTC).isoformat()
    evidence["all_steps_ok"] = all(s.ok for s in steps)
    total = 0.0
    for s in steps:
        recorded = s.to_dict().get("seconds")
        if isinstance(recorded, (int, float)):
            total += float(recorded)
    evidence["total_seconds"] = round(total, 3)
    return evidence


def write_evidence(evidence: dict[str, object], output_dir: Path) -> tuple[Path, Path]:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = output_dir / stamp
    target.mkdir(parents=True, exist_ok=True)
    json_path = target / "journey.json"
    json_path.write_text(json.dumps(evidence, indent=2, ensure_ascii=False) + "\n")

    lines = [
        "# Lightworld staged journey evidence (DIRECTIVE 010 Task 1 / "
        "DIRECTIVE 011 corrections)",
        "",
        f"- started: {evidence.get('started_at')}",
        f"- correction phase: {evidence.get('correction_phase')}",
        f"- model identity: {evidence.get('model_identity')} @ {evidence.get('model_version')}",
        f"- artifact sha256: {evidence.get('artifact_sha256')}",
        f"- all steps ok: {evidence.get('all_steps_ok')}",
        f"- serving peak RSS: {evidence.get('serving_process_memory')}",
        "- capability outcomes: "
        + json.dumps(
            evidence.get("capability_outcomes", {}), ensure_ascii=False
        ),
        "",
        "| step | ok | seconds | notes |",
        "|---|---|---|---|",
    ]
    recorded_steps = evidence.get("steps", [])
    if isinstance(recorded_steps, list):
        for step in recorded_steps:
            if not isinstance(step, dict):
                continue
            notes = {
                k: v for k, v in step.items() if k not in ("name", "ok", "seconds")
            }
            row = json.dumps(notes, ensure_ascii=False)[:220]
            lines.append(
                f"| {step.get('name')} | {step.get('ok')} | "
                f"{step.get('seconds')} | {row} |"
            )
    md_path = target / "journey.md"
    md_path.write_text("\n".join(lines) + "\n")
    return json_path, md_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--artifact-dir", type=Path, required=True,
        help="provisioned + hash-manifested model artifact directory",
    )
    parser.add_argument("--output", type=Path, default=REPO_ROOT / "deploy" / "staging_journey")
    parser.add_argument(
        "--correction-phase", default="post-correction",
        choices=["pre-correction", "post-correction"],
        help="labels the evidence with the runtime-correction phase "
             "(DIRECTIVE 011 preserves BOTH sets)",
    )
    parser.add_argument("--serving-timeout", type=float, default=240.0)
    parser.add_argument("--api-timeout", type=float, default=120.0)
    parser.add_argument("--concurrency", type=int, default=3)
    args = parser.parse_args()

    if not (args.artifact_dir / "manifest.json").exists():
        print(
            f"REFUSED: {args.artifact_dir}/manifest.json missing; run "
            "scripts/provision_model_artifact.py first",
            file=sys.stderr,
        )
        raise SystemExit(2)

    print("starting staged model-powered journey ...")
    evidence = run_journey(args)
    json_path, md_path = write_evidence(evidence, args.output)
    print(f"evidence: {json_path}")
    print(f"evidence: {md_path}")
    if not evidence.get("all_steps_ok"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
