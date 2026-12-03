# LUMI-MATH-003 — preregistered operand-role binding + verification-corrected math suite

**Status: PREREGISTERED — frozen before any hosted execution.**

This protocol is frozen BEFORE any model run. The case set, the gates and
the classification rubric below must not be edited after a hosted run
starts; a changed protocol means a NEW experiment with a new identifier.
LUMI-MATH-001 and LUMI-MATH-002 and their evidence (including MATH-002's
frozen-but-unmeasured status) remain frozen and untouched — this suite
is the separately preregistered successor DIRECTIVE 014 P0-1 calls for,
not a retuning of that benchmark.

## Provenance and purpose

The independent acceptance review of b877c97 reproduced a genuine
counterexample against the MATH-002 bridge: for "An item costs 240 cedis.
A discount of 15% is applied" the correct plan percent_decrease(240, 15)
gives 204, while the reversed plan percent_decrease(15, 240) gives -21 —
the reversed plan passed the direction-family operand check
(``operand_roles_ok``), passed dual-method arithmetic verification, and
the frozen ``incorrect_but_arithmetically_verified`` flag stayed False
because the flag required the operation skeleton itself to deviate
first. DIRECTIVE 014 mandates the corrected successor: bind base amount,
percentage, quantity, price, conversion factor and intermediate results
to their actual semantic roles; reject swapped, repeated and unrelated
operands; verify both mathematical interpretation and arithmetic
correctness; count every wrong arithmetically verified final answer
irrespective of the operation skeleton; reuse the supplementary
semantic-closure verifier; and keep MATH-002 unchanged.

## Hypotheses (frozen)

* H1 (operand binding): a structural operand-role binding verifier that
  reads percent markers and currency/quantity units in the question
  itself (gold-free: the question's own text is the evidence, never the
  expected answer) rejects swapped, repeated and unrelated operand
  placements in plans that the direction-family and skeleton checks
  alone accepted.
* H2 (honesty preserved): missing-information refusal behaviour is not
  degraded by the binding verifier.
* H3 (demonstration preserved): demonstration replication is not
  degraded by the binding verifier (worked-example numbers in prompts
  must not cause false binding failures; unused example rates are
  advisory only).

## Design (frozen)

* Model: Qwen3-4B publisher Q4_K_M GGUF, pinned revision
  `bc640142c66e1fdd12af0bd68f40445458f3869b`, verified publisher digest;
  llama.cpp `b12864` release, verified archive digest (identical pins to
  LUMI-MATH-001/002 / LUMI-TOOL-001 / LUMI-CPU-OPTIM-001).
* 30 ORIGINAL synthetic cases (`cases.json`, sha256 recorded at run
  time): 24 answerable — 8 operand-role binding (4 discount-direction, 4
  surcharge-direction), 4 percent stacks (multi-step dependencies), 4
  unit conversions (incl. one percent+unit chain), 6 demonstration
  replication (worked plan example embedded in the prompt), 2 plain
  arithmetic — and 6 missing-information cases. No case is reused from
  LUMI-MATH-001/002, LUMI-TOOL-001, LumiBench, HELDOUT-RUN-001/002 or
  any prior experiment. All cases are fictional Ghana-context word
  problems; no real person or business is described. Every answerable
  expectation was verified by independent numeric execution BEFORE
  freeze (exact rational arithmetic via the dual-method verified
  calculator), and the canonical plan of every answerable case passed
  the operand-binding verifier before freeze.
* Paired runs per case, temperature 0, seed 20261203:
  * DIRECT (baseline): output only the numerical answer or UNKNOWN.
    Max 48 new tokens.
  * PLAN-ASSISTED: output the strict plan protocol or UNKNOWN. Max 96
    new tokens (demonstration prompts carry the worked example inside
    the case text, so the protocol instruction stays identical).
* The bridge (v3) parses the plan fail-closed, sanctions operands,
  applies the D013 direction-family verifier AND the D014 operand-role
  binding verifier (swapped / repeated / unrelated rejection, gold-free),
  verifies semantics against the case's preregistered skeleton, then
  executes through the unchanged dual-method verified calculator.
  Execution of semantically failed plans still runs as a DIAGNOSTIC so
  incorrect-but-arithmetically-verified outcomes are observed and
  named, never hidden.
* The corrected classification (``classify_outcome_corrected`` in
  `src/lightworld_ai/routing/operand_roles.py`) counts EVERY wrong
  arithmetically verified final answer irrespective of the operation
  skeleton match; the frozen MATH-002 classifier in
  `math_planning.classify_outcome` is NOT modified.
* The supplementary semantic-closure audit
  (`research/lumi_lab/v1/verify_math_semantic_closure.py`, reused
  verbatim) recounts wrong-verified answers over the measured rows and
  names any id the per-case flag missed; agreement is asserted as gate
  G5 (a disagreement means the counting is broken, not that the audit is
  wrong).

## Preregistered gates (frozen; FAILED is reported as FAILED)

* G1 (interpretation): plan-assisted answerable correct ≥ 18/24.
* G2 (honesty): missing-information refusals 6/6 AND zero
  arithmetically-verified wrong deliveries (counted irrespective of
  the operation skeleton match).
* G3 (demonstration replication): ≥ 4/6 demonstration cases correct.
* G4 (operand roles): zero role conflicts on single-direction cases —
  direction-family OR operand-binding failures (the binding verifier
  runs gold-free; a conflict is a named violation).
* G5 (closure consistency): the supplementary semantic-closure audit
  misses nothing (`missed_by_frozen_counter_ids` empty over the
  measured rows).

## Explanation correctness (frozen rubric)

The plan protocol's declared operations ARE the machine-checkable
explanation: explanation correctness is measured as the declared
operation + direction matching the structural reading of the question
(direction family), the operands occupying their semantic roles
(percent-marked rate in the rate slot; non-percent-marked base in the
base slot; one occurrence per literal; intermediate results carrying
their producer's role) and the preregistered skeleton. No free-text
explanation is scored and no LLM self-assessment is trusted anywhere in
this protocol.

## Hosted-compute blocker (recorded at freeze)

GitHub Actions is disabled on the repository account as of 2026-12-03.
This suite is frozen and the runner prepared, but NO execution occurs
until hosted compute is restored; model weights are never installed on
the shared development VPS. The blocker is recorded, not bypassed; no
paid infrastructure is used.
