# LUMI-EVID-002 — Frozen evidence-pipeline evaluation suite (PREREGISTERED, NOT MEASURED)

- Directive: DIRECTIVE 013 correction 10 (new frozen evidence
  evaluation suite for independent measurement)
- Preregistered/frozen: 2026-12-02
- Suite: `research/lumi_lab/evidence_v2/cases.json` (10 scenarios,
  digest-pinned below)
- Runner: `research/lumi_lab/evidence_v2/run.py` (mechanical executor;
  machinery verified offline with a clearly-labelled SEPARATE smoke file
  `cases.smoke.json` — the smoke is NOT a measurement of this suite)
- Status: **FROZEN, NOT YET MEASURED.** No execution of this suite has
  occurred in any Lightworld session. It exists for INDEPENDENT
  measurement (the reviewer runs the runner; the result is then recorded
  here as the first measurement).

## Why this suite exists

LUMI-EVID-001 measured the evidence-grounded reasoning layer composed
with retrieval; its records (10/11, then an 11/11 regression rerun after
correction) are preserved untouched in `../LUMI-EVID-001/`. After the
D013 mandatory corrections the behavior surface changed materially —
the evidence gate now runs inside the real answering pipeline — so a
NEW preregistered suite is required for independent measurement rather
than re-measuring the old one.

## What it measures (all expectations preregistered BEFORE measurement)

Pipeline-mode scenarios (the REAL `/api/v1/chat` answering pipeline over
SSE with the deterministic provider):

1. `pipeline-fixture-answerable` — an evidence frame is emitted, the
   turn is answerable, the done event is grounded with citations.
2. `pipeline-out-of-domain-refusal` — the gate refuses with the named
   reason; the safe refusal is streamed; done is ungrounded with zero
   citations; the refusal persists as an assistant message.
3. `pipeline-conflict-refusal` — conflicting evidence refuses through
   the pipeline.
4. `pipeline-currency-stale-refusal` — the currency-horizon refusal
   reaches the client through the real pipeline.

Decision-mode scenarios (retrieval + evidence layer, LUMI-EVID-001
contract):

5. `decision-repeal-supersession` — instrument identity (repealing
   language + shared instrument-specific vocabulary) DOES establish
   supersession; conflicts surfaced.
6. `decision-new-instrument-alone` — the new instrument alone answers
   (4% in selected passages).
7. `decision-future-effective-not-in-force` — a future effective date
   (2035-06-01) supersedes NOTHING; the divergence surfaces as a
   conflict instead.
8. `decision-unrelated-entities-no-supersession` — Bank of Ghana vs
   Ghana Commercial Bank: overlapping names, divergent numbers — NO
   supersession (conflict may legitimately fire).
9. `decision-stale-number-does-not-satisfy` — a numeric fact living
   only in a currency-stale passage does NOT satisfy the information
   need (missing-information is judged against CURRENT evidence).
10. `decision-false-refusal-guard` — fully-covered current evidence
    stays ANSWERABLE (2.5% selected) — the false-refusal guard.

## Validity window (preregistered)

- Scenario 7 pins a future effective date of 2035-06-01: the
  expectation "supersedes nothing" holds for every measurement date
  before 2035-06-01.
- Currency-stale scenarios pin refresh 2026-12-01 vs effective
  2010-06-01 (both fixed dates) — the staleness relation is stable
  forever.
- All other scenario dates are fixed and in the past.

## Freeze discipline

- `cases.json` and `run.py` digests are pinned in SHA256SUMS (below)
  and enforced by `tests/test_evidence_suite_frozen_d013.py`: any edit
  to the frozen suite fails the repository test suite.
- No result file may exist in this directory until the independent
  measurement is executed; the freeze-guard test also asserts this.
- If the suite must change after measurement begins, a NEW experiment id
  (LUMI-EVID-003) is required — this one is never edited in place.
