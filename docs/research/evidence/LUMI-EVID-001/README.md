# LUMI-EVID-001 — Evidence-grounded reasoning layer: measured scenario evaluation

- Directive: DIRECTIVE 013, Task 2 (reliable evidence-grounded intelligence)
- Executed: 2026-12-02 (offline, deterministic, no LLM in the loop)
- Runner: `research/lumi_lab/evidence_v1/run.py` with preregistered
  `cases.json` (11 scenarios)
- Status: COMPLETE — final measurement 11/11 scenarios PASS
- D013 corrections 2026-12-02: the independent review directed that the
  second run be described as a successful REGRESSION RERUN after
  correction, NOT as a fresh independent qualification result. The
  10/11 and 11/11 records below are preserved verbatim (digest-pinned);
  a further regression rerun under the corrected layer (pipeline
  integration + supersession hardening) is retained as
  result-regression-postd013corrections.json (11/11).

## What was measured

The evidence-grounded reasoning layer composed with the REAL permission-
checked retrieval pipeline: each scenario seeds a fresh SQLite database
(the repository's clearly-labelled synthetic fixtures and/or equally-
labelled evaluation-only sources), queries the genuine `HybridRetriever`
(top_k=4, min_score=0.10, rerank enabled), then applies answerability,
passage selection and multi-document synthesis and compares the ACTUAL
outcome against the PREREGISTERED expectation mechanically. Expectations
are derived from the seeded corpus content only; an LLM's self-reported
confidence is never used as proof anywhere in this experiment.

Scenario coverage (11): four answerable-value scenarios over the fixture
corpus (withholding rate, refund window, filing threshold, maize yield),
one out-of-domain refusal, one missing-numeric-fact refusal, one
conflicting-evidence refusal, one conflict+supersession pair, one
current-revision answerable, one currency-horizon refusal, and one
multi-document synthesis with per-document values.

## Measurement log (both runs retained)

The original run measured 10/11; the correction was applied; the
re-run of the SAME frozen suite (regression rerun, not a fresh
independent qualification measurement) passed 11/11:

1. **Run 1 (result-run1-10of11.json): 10/11.** The failure was the
   out-of-domain scenario: "Who won the fictional interplanetary sailing
   championship?" was declared answerable because "fictional" — repeated
   template vocabulary present in every fixture passage — alone cleared
   the relevance threshold. This is a genuine defect (a hallucination
   vector), not a fixture artifact: the same failure mode occurs with
   real publisher boilerplate/footers.
2. **Correction (no preregistration change):** relevance in
   `detect_missing_information` is now measured on DISCRIMINATIVE query
   terms only — with ≥3 retrieved passages, terms present in ≥80% of the
   retrieved set (template/boilerplate vocabulary) are excluded from the
   relevance measure, the same corpus-adaptive principle applied to
   conflict detection in the same task. Fewer than three passages leave
   the filter inactive (no distributional evidence); an all-template
   query yields zero coverage and refuses (fail-closed). The correction
   only makes refusals more conservative; no threshold was weakened and
   the preregistered expectations were never edited.
3. **Run 2 (result.json): 11/11 PASS — a REGRESSION RERUN of the same
   frozen suite after the correction above. It demonstrates that the
   correction removed the measured defect without breaking any
   previously passing scenario; it is NOT an independent second
   qualification measurement (the suite was measured once, failed one
   scenario, was corrected, and was re-measured).**
4. **Post-D013-corrections regression rerun
   (result-regression-postd013corrections.json): 11/11 PASS.** After the
   independent-review corrections (pipeline integration of the evidence
   gate, empty-selection refusal, current-evidence missing-information
   check, supersession instrument-identity hardening), the SAME frozen
   suite was re-run to verify no regression; 11/11 retained.

Also corrected during this task (measured prerequisite): cross-source
conflict detection no longer counts quoted date components as values
(a shared "01" from 2013-01-01 vs 2026-01-01 previously masked a genuine
12.5% vs 15% divergence) and normalises "11.5 percent" vs "11.5%" so
spelling variants are not phantom conflicts. Detection is strictly more
conservative; no acceptance gate was weakened.

## Verification

- Unit regressions: 27 in `tests/test_evidence_reasoning_d013.py`
  (effective dates, supersession, passage selection, synthesis,
  missing-information, answerability/refusal, template filtering for
  both conflict detection and relevance)
- Full backend suite: 1,178 passed / 23 skipped
- 13 browser E2E passed (prior run of this branch, unchanged since)
- ruff and mypy clean on all touched files

## Limitations

- The corpus is clearly-labelled synthetic development data; the
  scenarios measure the reasoning layer's DECISION correctness, not
  model answer quality. Model-level measurement remains the separate
  LUMI-MATH-002 protocol (suite must be frozen before any measurement).
- The template filter is a heuristic (≥3 passages, ≥80% document
  frequency); with very small retrieved sets there is no distributional
  evidence and the filter stays inactive by design.
- Sources: repository synthetic fixtures
  (`src/lightworld_ai/knowledge/fixtures.py`, retrieval-only,
  SYNTHETIC_LICENSE) and this experiment's equally-labelled evaluation
  sources embedded in `cases.json` (digest-pinned above). Retrieved
  2026-12-02, Lightworld development session.
