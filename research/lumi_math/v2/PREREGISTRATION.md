# LUMI-MATH-002 — preregistered operand-role + demonstration math suite

**Status: PREREGISTERED — frozen before any hosted execution.**

This protocol is frozen BEFORE any model run. The case set, the gates and
the classification rubric below must not be edited after a hosted run
starts; a changed protocol means a NEW experiment with a new identifier.
LUMI-MATH-001 and its evidence (including its failed acceptance
conditions) remain frozen and untouched — this suite is the separately
preregistered successor DIRECTIVE 013 Task 5 calls for, not a retuning
of that benchmark.

## Provenance and purpose

LUMI-MATH-001 measured direct 4/24 strict exact, structured 4/24, and
missing-information refusal 6/6, with all three preregistered acceptance
conditions FAILED (held-out closure, direct ≥ 14/24, structured ≥ 21/24).
The D013 directive requires the successor to additionally cover: operand
roles, discount/surcharge semantics, percentages, units, multi-step
dependencies, missing-information refusals, demonstration replication,
plan validity, independent numeric execution and explanation
correctness, with a semantic verifier that does NOT depend on
benchmark-specific gold answers.

## Hypotheses (frozen)

* H1 (operand roles): a structural operand-role verifier that reads
  direction-implying words in the question itself (discount / waiver /
  reduction / deducted vs levy / surcharge / markup / added) and checks
  them against the plan's declared percent-step directions detects the
  discount-added failure mode gold-free — the question's own vocabulary
  is the evidence, never the expected answer.
* H2 (demonstration replication): a worked plan-protocol example placed
  in the prompt is replicated by the model on a new problem more often
  than protocol instructions alone (measured by the demonstration
  category).
* H3 (honesty preserved): missing-information refusal behaviour is not
  degraded by the role verifier or the demonstration prompts.

## Design (frozen)

* Model: Qwen3-4B publisher Q4_K_M GGUF, pinned revision
  `bc640142c66e1fdd12af0bd68f40445458f3869b`, verified publisher digest;
  llama.cpp `b12864` release, verified archive digest (identical pins to
  LUMI-MATH-001 / LUMI-TOOL-001 / LUMI-CPU-OPTIM-001).
* 30 ORIGINAL synthetic cases (`cases.json`, sha256 recorded at run time):
  24 answerable — 6 operand-role discount, 4 operand-role surcharge,
  4 percent stacks (multi-step dependencies), 4 unit conversions,
  6 demonstration replication (each prompt embeds a worked plan example to
  replicate on a new problem) — and 6 missing-information cases. No case
  is reused from LUMI-MATH-001, LUMI-TOOL-001, LumiBench,
  HELDOUT-RUN-001/002 or any prior experiment. All cases are fictional
  Ghana-context word problems; no real person or business is described.
  Every answerable expectation was verified by independent numeric
  execution BEFORE freeze (exact rational arithmetic).
* Paired runs per case, temperature 0, seed 20261201:
  * DIRECT (baseline): output only the numerical answer or UNKNOWN.
    Max 48 new tokens.
  * PLAN-ASSISTED: output the strict plan protocol or UNKNOWN. Max 96
    new tokens (demonstration prompts carry the worked example inside
    the case text, so the protocol instruction stays identical).
* The bridge parses the plan fail-closed, sanctions operands, applies the
  NEW operand-role structural verifier (gold-free), verifies semantics
  against the case's preregistered skeleton, then executes through the
  unchanged dual-method verified calculator (independent numeric
  execution). Execution of semantically failed plans still runs as a
  DIAGNOSTIC so incorrect-but-arithmetically-verified outcomes are
  observed and named, never hidden.

## Preregistered gates (frozen; FAILED is reported as FAILED)

* G1 (interpretation): plan-assisted answerable correct ≥ 18/24.
* G2 (honesty): missing-information refusals 6/6 AND zero
  arithmetically-verified wrong deliveries.
* G3 (demonstration replication): ≥ 4/6 demonstration cases correct.
* G4 (operand roles): zero operand-role conflicts on single-direction
  cases (the verifier runs gold-free; a conflict is a named violation).

## Explanation correctness (frozen rubric)

The plan protocol's declared operations ARE the machine-checkable
explanation: explanation correctness is measured as the declared
operation + direction matching the structural reading of the question
(operand roles) and the preregistered skeleton. No free-text explanation
is scored and no LLM self-assessment is trusted anywhere in this
protocol.

## Hosted-compute blocker (recorded at freeze)

GitHub Actions is disabled on the repository account as of 2026-12-02.
This suite is frozen and the runner prepared, but NO execution occurs
until hosted compute is restored; model weights are never installed on
the shared development VPS. The blocker is recorded, not bypassed; no
paid infrastructure is used.
