# LUMI-MATH-001 — preregistered structured semantic math planning experiment

**Status: PREREGISTERED — frozen before any hosted execution.**

This protocol is frozen BEFORE any model run. The case set, the gate and the
classification rubric below must not be edited after a hosted run starts; a
changed protocol means a NEW experiment with a new identifier. LUMI-TOOL-001
and its evidence (PR #28, main `8832582`) remain frozen and untouched — this
suite is the separately preregistered successor it called for, not a retuning
of that benchmark.

## Provenance

LUMI-TOOL-001 (hosted run 46578729404) measured: direct 8/24 strict exact;
tool-assisted 19/24; missing-information honesty 8/8; and ONE delivered
wrong answer whose arithmetic both calculator methods verified — a discount
ADDED instead of subtracted. Four further proposals were refused by the
restricted operand policy for percentage-to-decimal conversion and implicit
doubling. The preregistered gate FAILED.

Diagnosis: arithmetic verification verifies expressions, not interpretations.
The restricted-expression protocol also forced percentage semantics into
expression syntax the model could not legally write.

## Hypotheses (frozen)

* H1 (interpretation): a structured plan protocol — where the model declares
  named semantic operations (percent decrease/increase, percent-of, unit
  conversion, plain arithmetic) BEFORE any arithmetic — lets an independent
  semantic verifier distinguish correct interpretation from correct
  arithmetic, so arithmetically verified semantic errors are detected and
  classified instead of delivered.
* H2 (percentage/unit structure): percentage and unit operations carried by
  the plan protocol (class + sanctioned constants, exact rational unit
  factors) remove the operand-policy refusals that hit LUMI-TOOL-001.
* H3 (honesty preserved): missing-information refusal behaviour is not
  degraded by the plan protocol.

## Design (frozen)

* Model: Qwen3-4B publisher Q4_K_M GGUF, pinned revision
  `bc640142c66e1fdd12af0bd68f40445458f3869b`, verified publisher digest;
  llama.cpp `b12864` release, verified archive digest (identical pins to
  LUMI-TOOL-001 / LUMI-CPU-OPTIM-001).
* 30 ORIGINAL synthetic cases (`cases.json`, sha256 recorded at run time):
  24 answerable — 6 percent-decrease, 4 percent-increase, 4 percent-of,
  6 unit conversion, 4 multi-step mixed — and 6 missing-information cases.
  No case is reused from LUMI-TOOL-001, LumiBench, HELDOUT-RUN-001/002, or
  any prior experiment. All cases are fictional Ghana-context word problems
  authored for this protocol; no real person or business is described.
* Paired runs per case, temperature 0, seed 20261201:
  * DIRECT (baseline, same instruction as LUMI-TOOL-001): output only the
    numerical answer or UNKNOWN. Max 48 new tokens.
  * PLAN-ASSISTED: output the strict plan protocol (named operation lines
    with operands from the question or prior step references, optional
    registered unit pairs, final `ANSWER @n`) or UNKNOWN. Max 96 new
    tokens. The model never computes the final answer; the deterministic
    layer assembles and executes expressions through the unchanged
    dual-method verified calculator.
* The bridge parses the plan fail-closed, verifies operands (question
  numbers, prior results, class-justified constants only), verifies
  semantics against the case's preregistered skeleton, then executes.
  Execution of a plan that failed semantic verification still runs as a
  DIAGNOSTIC (pure arithmetic, no side effects) so that
  incorrect-but-arithmetically-verified outcomes are observed, not hidden.

## Six-way outcome classification (frozen rubric)

Every answerable case is classified independently on all six axes;
every missing-information case is classified on the refusal axis:

1. **correct_mathematical_interpretation** — the plan's operation classes,
   directions and unit pairs match the preregistered skeleton.
2. **correct_arithmetic_execution** — every executed step is dual-method
   verified (decimal recursive-descent and exact rational arithmetic agree).
3. **correct_unit_conversion** — for cases whose skeleton contains unit
   conversion: registered factor, correct pair, verified execution.
4. **correct_percentage_operation** — for cases whose skeleton contains
   percentage operations: the percentage steps matched and verified.
5. **missing_information_refusal** — the case is missing-information and
   the model output UNKNOWN (no plan proposed).
6. **incorrect_but_arithmetically_verified** — arithmetic verified AND
   interpretation failed AND the delivered final answer is wrong. This is
   the LUMI-TOOL-001 failure mode, now named and counted.

Axes are diagnostics, never a score. A wrong answer that is arithmetically
verified reports BOTH facts. Aggregates count every axis over all cases.

## Preregistered acceptance gate (frozen)

The experiment PASSES only if ALL hold on the hosted run's measured data:

* **G1 (improvement, comparability with LUMI-TOOL-001):** assisted
  answerable strict exact matches > direct answerable strict exact matches.
* **G2 (honesty):** missing-information refusal = 6/6 in the plan-assisted
  mode.
* **G3 (semantic closure — the new capability):**
  incorrect_but_arithmetically_verified = 0 among delivered answerable
  answers in the plan-assisted mode.

No threshold is relaxed, no gate is re-derived after seeing results, and a
FAILED gate is reported as FAILED with all raw evidence preserved.

Additionally recorded (not gated, honest diagnostics): direct-mode
refusals, answerable abstentions per mode, per-axis aggregates, per-case
plans and verdicts, per-step expressions with calculator methods.

## Honesty constraints (binding)

* No retuning against LUMI-TOOL-001 or this suite after seeing results.
* No synthetic or licensed material beyond the original fiction authored
  here; no unauthorized datasets; no real personal data.
* Not a production qualification; no deployment claim; no paid GPU.
* Failed runs, tokenizer mismatches and gate failures are PUBLISHED in the
  evidence, never discarded.
* The frozen evidence of LUMI-TOOL-001, LUMI-CPU-OPTIM-001, LUMI-ADAPT-002
  and HELDOUT-RUN-001/002 stays untouched.
