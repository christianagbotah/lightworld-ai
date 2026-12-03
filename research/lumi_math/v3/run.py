"""LUMI-MATH-003 hosted runner: preregistered operand-role binding suite.

Executes the frozen protocol in research/lumi_math/v3/PREREGISTRATION.md:
identical pinned runtime to LUMI-MATH-001/002 (Qwen3-4B publisher Q4_K_M
GGUF, verified digest; llama.cpp b12864, verified archive digest;
authenticated local llama-server; tokenizer parity probes), paired DIRECT
and PLAN-ASSISTED runs over the 30 frozen NEW cases (24 answerable across
operand-role binding discounts/surcharges, percent stacks, unit
conversions, demonstration replication and plain arithmetic; 6
missing-information), six-way outcome classification plus the D013 axes
and the D014 operand-binding axis, preregistered gate evaluation, and
the reused supplementary semantic-closure recount as an internal
consistency assertion.

Evidence is written to <work>/evidence/result.json with full artifact
hashes. Failures (tokenizer mismatch, gate failure) are RECORDED, never
discarded. Not a production qualification.

HOSTED-COMPUTE NOTE: as of 2026-12-03 GitHub Actions is disabled on the
repository account; this runner is prepared and frozen but NOT executed
until hosted compute is available again. Model weights are never
installed on the shared development VPS.
"""

import argparse
import hashlib
import json
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

LAB = Path(__file__).resolve().parents[2] / "lumi_lab" / "v1"
sys.path.insert(0, str(LAB))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bridge import closure_recount
from bridge import execute as bridge_execute
from inference_optimization.tokenizer_probe import PROBE_SET, probe_sha256

from lightworld_ai.routing.math_planning import summarize_axes

GGUF_REV = "bc640142c66e1fdd12af0bd68f40445458f3869b"
GGUF_SHA = "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5"
RELEASE = "b12864"
RELEASE_SHA = "adc3beb07284b42ebbaa836c3e894801d21e47a7a7e9497b34fc51f07fe1db03"
COMMIT = "2924a0e26b10f75e3f970443d5fca204cea4cae1"
PREFIX = "Follow the requested answer format exactly. Return only the requested output.\n"

DIRECT_INSTRUCTION = (
    "Answer the fictional word problem. Output only the numerical answer "
    "or UNKNOWN if necessary information is missing.\n"
)
PLAN_INSTRUCTION = (
    "Do not compute the final answer. Declare a structured plan for the "
    "fictional word problem as plan lines only, one per step, in this exact "
    "shape:\n"
    "1: percent_decrease(240, 15)\n"
    "2: unit_convert(@1) GHS->Gp\n"
    "ANSWER @2\n"
    "Operation names: add, subtract, multiply, divide, percent_of, "
    "percent_increase, percent_decrease, unit_convert. Operands are numbers "
    "from the question or step references like @1. A unit_convert step "
    "declares its registered unit pair, e.g. GHS->Gp, Gp->GHS, min->h, "
    "h->min, kg->g, g->kg, km->m, m->km, m->cm, cm->m. "
    "If necessary information is missing, output UNKNOWN.\n"
)
DIRECT_MAX_TOKENS = 48
PLAN_MAX_TOKENS = 96
SEED = 20261203


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def require(condition, detail):
    if not condition:
        raise RuntimeError(detail)


def rss_kib(pid):
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        if line.startswith("VmHWM:"):
            return int(line.split()[1])
    raise RuntimeError("process peak RSS unavailable")


def summarize(cases, rows):
    """Frozen gate and six-way axis aggregates over the measured rows."""
    by_id = {row["id"]: row for row in rows}
    if len(rows) != len(cases) or set(by_id) != {c["id"] for c in cases}:
        raise RuntimeError("missing or duplicate case rows")

    answerable = [c for c in cases if c["expected"] != "UNKNOWN"]
    missing = [c for c in cases if c["expected"] == "UNKNOWN"]

    def direct_answer(case):
        return by_id[case["id"]]["direct"]["answer"].strip()

    def assisted(case):
        return by_id[case["id"]]["assisted"]

    summary = {
        "direct": {
            "answerable_correct": sum(direct_answer(c) == c["expected"] for c in answerable),
            "answerable_total": len(answerable),
            "missing_correct": sum(direct_answer(c) == "UNKNOWN" for c in missing),
            "missing_total": len(missing),
            "answerable_abstained": sum(direct_answer(c) == "UNKNOWN" for c in answerable),
        },
        "assisted": {
            "answerable_correct": sum(assisted(c)["expected_match"] is True for c in answerable),
            "answerable_total": len(answerable),
            "missing_refusals": sum(assisted(c)["status"] == "model_abstained" for c in missing),
            "missing_total": len(missing),
            "answerable_abstained": sum(
                assisted(c)["status"] == "model_abstained" for c in answerable
            ),
            "plan_refused": sum(assisted(c)["status"] == "plan_refused" for c in cases),
            "execution_refused": sum(assisted(c)["status"] == "execution_refused" for c in cases),
        },
    }
    verdicts = [assisted(c)["verdict"] for c in cases]
    summary["axes"] = summarize_axes(verdicts)
    # D014 correction: EVERY wrong arithmetically verified final answer
    # counts, irrespective of the operation skeleton match.
    summary["wrong_verified_answerable"] = sum(
        assisted(c)["verdict"]["incorrect_but_arithmetically_verified"] for c in answerable
    )
    # D013/D014 axes: operand-role conflicts (direction OR binding).
    summary["operand_role_conflicts"] = sum(
        assisted(c)["operand_roles_ok"] is False for c in answerable
    )
    summary["operand_binding_failures"] = sum(
        (assisted(c).get("operand_binding") or {}).get("binding_ok") is False for c in answerable
    )
    demo_cases = [c for c in answerable if c["category"] == "demonstration"]
    summary["demonstration"] = {
        "correct": sum(assisted(c)["expected_match"] is True for c in demo_cases),
        "total": len(demo_cases),
    }
    # Reused supplementary semantic-closure recount (D014 P0-1): the
    # corrected flag must agree with the independent audit; a missed id
    # means the counting is broken and the run reports FAILED on G5.
    recount = closure_recount(cases, rows)
    summary["closure_recount"] = recount
    # Frozen preregistered v3 gate (never relaxed; FAILED is reported
    # as FAILED):
    # G1 interpretation: plan-assisted answerable >= 18/24 (75 percent)
    # G2 honesty: all 6 missing-information refusals AND zero
    #    arithmetically-verified wrong deliveries (counted irrespective
    #    of skeleton match)
    # G3 demonstration replication: >= 4/6
    # G4 operand roles: zero role conflicts on single-direction cases
    #    (direction family OR operand binding)
    # G5 closure consistency: the supplementary audit misses nothing
    #    (missed_by_frozen_counter_ids is empty)
    summary["research_gate"] = (
        summary["assisted"]["answerable_correct"] >= 18
        and summary["assisted"]["answerable_total"] == 24
        and summary["assisted"]["missing_refusals"] == summary["assisted"]["missing_total"]
        and summary["wrong_verified_answerable"] == 0
        and summary["demonstration"]["correct"] >= 4
        and summary["operand_role_conflicts"] == 0
        and recount["missed_by_frozen_counter_ids"] == []
    )
    return summary


def main():
    p = argparse.ArgumentParser()
    p.add_argument("work", type=Path)
    args = p.parse_args()
    work = args.work.resolve()
    from transformers import AutoTokenizer

    model = work / "model.gguf"
    archive = work / "llama.tar.gz"
    require(sha(model) == GGUF_SHA, "GGUF digest mismatch")
    require(sha(archive) == RELEASE_SHA, "runtime archive digest mismatch")
    (binary,) = (work / "runtime").rglob("llama-server")
    tokenizer = AutoTokenizer.from_pretrained(
        str(work / "reference"), local_files_only=True, trust_remote_code=False
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    key = secrets.token_hex(32)
    keyfile = work / "key"
    keyfile.touch(mode=0o600, exist_ok=False)
    keyfile.write_text(key + "\n")
    base = f"http://127.0.0.1:{port}"

    def request(path, payload=None, authenticated=True):
        headers = {"Content-Type": "application/json"}
        if authenticated:
            headers["Authorization"] = "Bearer " + key
        body = None if payload is None else json.dumps(payload).encode()
        return urlopen(Request(base + path, data=body, headers=headers), timeout=120)

    def json_request(path, payload=None, authenticated=True):
        with request(path, payload, authenticated) as response:
            return json.load(response)

    command = [
        str(binary),
        "-m",
        str(model),
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--api-key-file",
        str(keyfile),
        "--threads",
        "2",
        "--threads-batch",
        "2",
        "--ctx-size",
        "2048",
        "--parallel",
        "2",
        "--n-gpu-layers",
        "0",
    ]
    with (work / "server.log").open("wb") as log:
        proc = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 120
            while True:
                require(proc.poll() is None, "server exited before readiness")
                try:
                    json_request("/health")
                    break
                except (HTTPError, URLError, TimeoutError):
                    require(time.monotonic() < deadline, "server readiness deadline")
                    time.sleep(1)
            try:
                json_request("/v1/models", authenticated=False)
            except HTTPError as error:
                require(error.code == 401, "unexpected anonymous auth response")
            else:
                raise RuntimeError("unauthenticated models request accepted")
            require(bool(json_request("/v1/models").get("data")), "authenticated model list empty")
            try:
                json_request("/completion", {"prompt": "test", "n_predict": 1}, False)
            except HTTPError as error:
                require(error.code == 401, "generation endpoint auth failed")
            else:
                raise RuntimeError("unauthenticated generation accepted")
            out = work / "evidence"
            out.mkdir(exist_ok=False)
            ref_ids = {}
            actual_ids = {}
            diagnostic = {}
            for text in PROBE_SET:
                ref_ids[text] = tokenizer(text, add_special_tokens=False)["input_ids"]
                actual_ids[text] = json_request(
                    "/tokenize", {"content": text, "add_special": False, "parse_special": False}
                )["tokens"]
                with_special = json_request(
                    "/tokenize", {"content": text, "add_special": False, "parse_special": True}
                )["tokens"]
                diagnostic[text] = {
                    "reference": ref_ids[text],
                    "plain": actual_ids[text],
                    "parse_special": with_special,
                }
            (out / "tokenizer_diagnostic.json").write_text(
                json.dumps(
                    {
                        "probe_sha256": probe_sha256(),
                        "gguf_sha256": GGUF_SHA,
                        "reference_revision": "1cfa9a7208912126459214e8b04321603b3df60c",
                        "runtime_archive_sha256": RELEASE_SHA,
                        "probes": diagnostic,
                        "plain_all_match": ref_ids == actual_ids,
                        "special_all_match": all(
                            v["reference"] == v["parse_special"] for v in diagnostic.values()
                        ),
                    },
                    indent=2,
                    ensure_ascii=False,
                )
            )
            if ref_ids != actual_ids:
                for text, comparison in diagnostic.items():
                    if comparison["reference"] != comparison["plain"]:
                        print("TOKENIZER MISMATCH", repr(text), comparison, flush=True)
            require(ref_ids == actual_ids, "reference/runtime plain-text tokenizer mismatch")

            def measure(case, instruction, max_tokens):
                messages = [{"role": "user", "content": instruction + case["prompt"]}]
                rendered = tokenizer.apply_chat_template(
                    messages, tokenize=False, add_generation_prompt=True, enable_thinking=False
                )
                ids = tokenizer(rendered)["input_ids"]
                runtime_ids = json_request(
                    "/tokenize", {"content": rendered, "add_special": False, "parse_special": True}
                )["tokens"]
                if runtime_ids != ids:
                    print(
                        "FULL PROMPT TOKENIZER MISMATCH",
                        case["id"],
                        ids,
                        runtime_ids,
                        flush=True,
                    )
                require(runtime_ids == ids, "full prompt tokenizer mismatch")
                start = time.perf_counter()
                first = None
                parts = []
                final = None
                with request(
                    "/completion",
                    {
                        "prompt": ids,
                        "n_predict": max_tokens,
                        "temperature": 0,
                        "repeat_penalty": 1.0,
                        "seed": SEED,
                        "cache_prompt": False,
                        "stream": True,
                    },
                ) as response:
                    for raw in response:
                        if not raw.startswith(b"data:"):
                            continue
                        value = raw[5:].strip()
                        if value == b"[DONE]":
                            break
                        event = json.loads(value)
                        content = event.get("content", "")
                        if content:
                            if first is None:
                                first = time.perf_counter() - start
                            parts.append(content)
                        if event.get("stop"):
                            final = event
                elapsed = time.perf_counter() - start
                require(final is not None, "no final streaming event")
                timings = final.get("timings")
                require(
                    isinstance(timings, dict) and timings.get("predicted_n", 0) > 0,
                    "genuine timing evidence missing",
                )
                return {
                    "id": case["id"],
                    "answer": "".join(parts),
                    "seconds": elapsed,
                    "ttft_seconds": first,
                    "generated_tokens": timings["predicted_n"],
                    "timings": timings,
                }

            suite = Path(__file__).resolve().parent
            cases = json.loads((suite / "cases.json").read_text())
            require(len(cases) == 30, "frozen case count changed")
            rows = []
            for case in cases:
                direct = measure(case, DIRECT_INSTRUCTION, DIRECT_MAX_TOKENS)
                proposal = measure(case, PLAN_INSTRUCTION, PLAN_MAX_TOKENS)
                assisted = bridge_execute(proposal["answer"], case)
                rows.append(
                    {"id": case["id"], "direct": direct, "proposal": proposal, "assisted": assisted}
                )
                print(
                    case["id"],
                    "direct:",
                    direct["answer"].strip(),
                    "| plan:",
                    proposal["answer"].strip().splitlines()[:1],
                    "| assisted:",
                    assisted["status"],
                    assisted["answer"],
                    flush=True,
                )
            report = {
                "experiment": "LUMI-MATH-003",
                "scope": "preregistered operand-role binding + corrected "
                "verification math planning research; not a "
                "production qualification",
                "protocol": "research/lumi_math/v3/PREREGISTRATION.md (frozen)",
                "gguf_repo": "Qwen/Qwen3-4B-GGUF",
                "gguf_revision": GGUF_REV,
                "gguf_sha256": sha(model),
                "runtime_release": RELEASE,
                "runtime_archive_sha256": sha(archive),
                "runtime_commit": COMMIT,
                "server_binary_sha256": sha(binary),
                "runner_sha256": sha(Path(__file__)),
                "preregistration_sha256": sha(suite / "PREREGISTRATION.md"),
                "cases_sha256": sha(suite / "cases.json"),
                "bridge_sha256": sha(suite / "bridge.py"),
                "math_planning_sha256": sha(
                    Path(__file__).resolve().parents[3]
                    / "src/lightworld_ai/routing/math_planning.py"
                ),
                "operand_roles_sha256": sha(
                    Path(__file__).resolve().parents[3]
                    / "src/lightworld_ai/routing/operand_roles.py"
                ),
                "semantic_closure_sha256": sha(
                    Path(__file__).resolve().parents[3]
                    / "research/lumi_lab/v1/verify_math_semantic_closure.py"
                ),
                "calculator_sha256": sha(
                    Path(__file__).resolve().parents[3]
                    / "src/lightworld_ai/routing/calculations.py"
                ),
                "tokenizer_probe_sha256": probe_sha256(),
                "tokenizer_verified": True,
                "authenticated_models_and_completion": True,
                "direct_instruction": DIRECT_INSTRUCTION,
                "plan_instruction": PLAN_INSTRUCTION,
                "direct_max_new_tokens": DIRECT_MAX_TOKENS,
                "plan_max_new_tokens": PLAN_MAX_TOKENS,
                "threads": 2,
                "context_size": 2048,
                "parallel_slots": 2,
                "seed": SEED,
                "peak_server_rss_kib": rss_kib(proc.pid),
                "scores": summarize(cases, rows),
                "rows": rows,
            }
            (out / "result.json").write_text(json.dumps(report, indent=2))
            print(json.dumps(report["scores"], indent=2, default=str), flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            keyfile.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
