# LUMI-MATH-001 — structured semantic math planning suite

Preregistered successor to LUMI-TOOL-001 (frozen evidence, untouched).
The protocol, case set, gate and six-way classification rubric are frozen
in `PREREGISTRATION.md` BEFORE any hosted run.

## Layout

* `PREREGISTRATION.md` — the frozen protocol (hypotheses, design, rubric,
  gate G1/G2/G3, honesty constraints).
* `cases.json` — 30 original synthetic cases: 24 answerable (6
  percent-decrease, 4 percent-increase, 4 percent-of, 6 unit conversion,
  4 multi-step mixed) + 6 missing-information. No case reused from any
  prior experiment.
* `bridge.py` — fail-closed model-plan bridge: parse, sanction operands,
  verify semantics against the case skeleton, execute through the
  unchanged dual-method verified calculator, classify the six axes.
* `run.py` — hosted runner (Qwen3-4B publisher Q4_K_M, llama.cpp b12864,
  verified digests, authenticated llama-server, tokenizer parity probes,
  paired DIRECT/PLAN-ASSISTED runs, frozen gate).

## The deterministic layer

The planning/verification/classification infrastructure lives in
`src/lightworld_ai/routing/math_planning.py` (DIRECTIVE 012 Task 3) with
offline protocol tests in `tests/test_math_planning_d012.py` and suite
integrity tests in `tests/test_lumi_math_protocol.py`. The model never
computes a final answer: it declares named operations, the deterministic
layer verifies interpretation, sanctions operands, and executes verified
arithmetic.

## Hosted execution

`.github/workflows/lumi-math-001.yml` runs the experiment on hosted CI
CPU (no paid GPU, no deployment). Evidence (result.json with all artifact
hashes, tokenizer diagnostics, environment) is uploaded as an artifact;
the gate result — PASS or FAILED — is reported honestly and preserved.

## What this is NOT

Not a production qualification, not a deployment, not a model promotion.
A failed gate is a RESULT, not an embarrassment to hide.
