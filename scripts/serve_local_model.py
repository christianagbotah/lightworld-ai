"""Standalone launcher for the isolated model-serving runtime.

DIRECTIVE 008 Task 1. Runs the serving runtime in ITS OWN PROCESS so
model-serving workloads never share the API server's process, memory or
credentials. No database, no tenant state, no application settings.

Usage (environment configuration only - no weights are ever downloaded by
this launcher; the operator provisions the artifact directory and its
expected manifest hash through the model registry workflow):

    python scripts/serve_local_model.py

Required environment:
    LUMI_SERVING_ARTIFACT_DIR        directory containing the weight files
    LUMI_SERVING_ARTIFACT_SHA256     expected combined sha256 (64 hex)
    LUMI_SERVING_ENGINE              "artifact-hash-deterministic",
                                      "transformers" or "llamacpp"
    LUMI_SERVING_ALIAS               served model name reported at /v1/models
    LUMI_SERVING_IDENTITY            registry model identity

Optional (all engines):
    LUMI_SERVING_VERSION, LUMI_SERVING_TOKENIZER_REVISION,
    LUMI_SERVING_TOKENIZER_SHA256, LUMI_SERVING_RUNTIME_CONFIG_SHA256,
    LUMI_SERVING_API_KEY, LUMI_SERVING_HOST (default 127.0.0.1),
    LUMI_SERVING_PORT (default 8021), LUMI_SERVING_DEVICE,
    LUMI_SERVING_MAX_CONCURRENT (default 2),
    LUMI_SERVING_MAX_TOKENS (default 256),
    LUMI_SERVING_TIMEOUT_SECONDS (default 60),
    LUMI_SERVING_MAX_ARTIFACT_BYTES (default 2 GiB),
    LUMI_SERVING_CONTEXT_WINDOW (default 4096),
    LUMI_SERVING_DTYPE (default "auto" - the checkpoint's native
                         precision; also float32/float16/bfloat16)

Optional (llamacpp engine only - the genuine llama.cpp runtime):
    LUMI_LLAMA_SERVER_BIN           llama-server binary path (REQUIRED for
                                     the llamacpp engine kind; spawns the
                                     real runtime with an explicit argv)
    LUMI_LLAMA_SERVER_PORT          internal llama-server port (8022; the
                                     serving app itself stays on
                                     LUMI_SERVING_PORT and proxies to the
                                     authenticated engine)
    LUMI_LLAMA_THREADS              server threads (default 2)
    LUMI_LLAMA_EXTRA_ARGS           extra llama-server args, space-separated
                                     (e.g. "--no-webui")
    LUMI_LLAMA_DISABLE_THINKING     1 (default) passes
                                     enable_thinking=false template kwarg;
                                     0 leaves the GGUF template behaviour
                                     untouched
    LUMI_LLAMA_TEMPERATURE           default 0.0 (greedy, matching the
                                     transformers engine's do_sample=False)
    LUMI_LLAMA_STARTUP_TIMEOUT      seconds to wait for /health (900;
                                     multi-GiB GGUF loads are slow)
    LUMI_LLAMA_REQUEST_TIMEOUT      per-request timeout seconds (300)

The launcher REFUSES to start unless the on-disk artifact hash matches the
expected manifest value (fail-closed; a model name is never proof).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from lightworld_ai.serving.app import create_serving_app  # noqa: E402
from lightworld_ai.serving.engines import (  # noqa: E402
    build_engine,
)
from lightworld_ai.serving.runtime import (  # noqa: E402
    GenerationLimits,
    ModelServingRuntime,
)


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        print(f"missing required environment variable: {name}", file=sys.stderr)
        raise SystemExit(2)
    return value


def main() -> None:
    artifact_dir = Path(_required("LUMI_SERVING_ARTIFACT_DIR"))
    expected_sha = _required("LUMI_SERVING_ARTIFACT_SHA256")
    engine_kind = _required("LUMI_SERVING_ENGINE")
    if engine_kind == "llamacpp" and not os.environ.get(
        "LUMI_LLAMA_SERVER_BIN", ""
    ).strip():
        print(
            "LUMI_LLAMA_SERVER_BIN is required for the llamacpp engine kind "
            "(the genuine llama.cpp runtime spawns from that binary)",
            file=sys.stderr,
        )
        raise SystemExit(2)
    alias = _required("LUMI_SERVING_ALIAS")
    identity = _required("LUMI_SERVING_IDENTITY")

    limits = GenerationLimits(
        max_concurrent_generations=int(
            os.environ.get("LUMI_SERVING_MAX_CONCURRENT", "2")
        ),
        max_tokens_per_generation=int(
            os.environ.get("LUMI_SERVING_MAX_TOKENS", "256")
        ),
        generation_timeout_seconds=float(
            os.environ.get("LUMI_SERVING_TIMEOUT_SECONDS", "60")
        ),
        max_artifact_bytes=int(
            os.environ.get("LUMI_SERVING_MAX_ARTIFACT_BYTES", str(2 * 1024**3))
        ),
    )
    engine_kwargs: dict[str, object] = {
        "device": os.environ.get("LUMI_SERVING_DEVICE", "cpu"),
        "context_window_tokens": int(
            os.environ.get("LUMI_SERVING_CONTEXT_WINDOW", "4096")
        ),
        "dtype": os.environ.get("LUMI_SERVING_DTYPE", "auto"),
    }
    if engine_kind == "llamacpp":
        engine_kwargs.update(
            {
                "server_bin": os.environ["LUMI_LLAMA_SERVER_BIN"].strip(),
                "host": os.environ.get("LUMI_LLAMA_SERVER_HOST", "127.0.0.1"),
                "port": int(os.environ.get("LUMI_LLAMA_SERVER_PORT", "8022")),
                "threads": int(os.environ.get("LUMI_LLAMA_THREADS", "2")),
                "extra_server_args": os.environ.get(
                    "LUMI_LLAMA_EXTRA_ARGS", ""
                ).split(),
                "disable_thinking": os.environ.get(
                    "LUMI_LLAMA_DISABLE_THINKING", "1"
                )
                not in {"0", "false", "no"},
                "temperature": float(
                    os.environ.get("LUMI_LLAMA_TEMPERATURE", "0.0")
                ),
                "startup_timeout_seconds": float(
                    os.environ.get("LUMI_LLAMA_STARTUP_TIMEOUT", "900")
                ),
                "request_timeout_seconds": float(
                    os.environ.get("LUMI_LLAMA_REQUEST_TIMEOUT", "300")
                ),
            }
        )
    engine = build_engine(engine_kind, **engine_kwargs)
    runtime = ModelServingRuntime(
        artifact_dir=artifact_dir,
        expected_artifact_sha256=expected_sha,
        engine=engine,
        served_model_alias=alias,
        model_identity=identity,
        model_version=os.environ.get("LUMI_SERVING_VERSION", "v1"),
        tokenizer_revision=os.environ.get(
            "LUMI_SERVING_TOKENIZER_REVISION", "not-applicable"
        ),
        tokenizer_sha256=os.environ.get("LUMI_SERVING_TOKENIZER_SHA256", ""),
        runtime_config_sha256=os.environ.get(
            "LUMI_SERVING_RUNTIME_CONFIG_SHA256", ""
        ),
        api_key=os.environ.get("LUMI_SERVING_API_KEY", ""),
        limits=limits,
    )
    evidence = runtime.load()
    print(
        f"loaded artifact: {evidence.file_count} files, "
        f"{evidence.total_bytes} bytes, combined sha256 "
        f"{evidence.combined_sha256[:16]}... (engine {evidence.engine_kind})",
        file=sys.stderr,
    )
    app = create_serving_app(runtime)

    import uvicorn

    host = os.environ.get("LUMI_SERVING_HOST", "127.0.0.1")
    port = int(os.environ.get("LUMI_SERVING_PORT", "8021"))
    uvicorn.run(app, host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
