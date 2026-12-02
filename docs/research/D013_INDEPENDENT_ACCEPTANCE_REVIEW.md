# Independent D013 acceptance review — 2026-12-02

Reviewed immutable source b877c971a417e2d3f09c3d40062bf399f98c4f64.
All 14 continuation commits (including canonical main merge) are present.
Canonical main remains 40ab387. Fresh hosted CI is unavailable (Actions
permissions enabled=false); prior D013 CI 46862722341 covered b1f888d,
not this revision. Do not merge or promote without independent checks.

## Verified evidence
- All SHA256SUMS entries in LUMI-EVID-001, LUMI-EVID-002,
  LUMI-MATH-002 and LUMIGUARD-EVAL-001 matched the recorded bytes.
- Recomputed EVID-001 initial 10/11, regression 11/11 and corrected
  regression 11/11. These are recorded synthetic deterministic results,
  not fresh model measurements.
- Guard record recomputed 12 TP and 8 TN, all matched. The case set was
  used in development and expectations corrected during iteration;
  20-case result is development evidence, not independent qualification.
- All nine dependency-free frozen math contract test functions executed
  successfully with Python 3.11. No model inference was executed.
- Evidence gate is now in real chat route; selected passage context,
  platform-authored refusal, SSE and audit handling are present.
- EVID-002 and MATH-002 manifests remain frozen and unmeasured.
- Corpus plan explicitly refuses training scheduling. Publisher license
  claims have not been independently re-reviewed in this session.
- Full independent backend, PostgreSQL and browser tests not run:
  required Python >=3.12 and pinned isolated dependencies absent on
  VPS, Actions disabled; VPS under sustained pressure. No production work.

## Acceptance blockers / follow-up
1. MATH-002 direction vocabulary checks do not bind the base amount
   versus rate. Actual code probe: fictional item 240 cedis, discount 15%.
   Correct plan percent_decrease(240,15) -> 204. Reversed plan
   percent_decrease(15,240) -> -21. Both pass operand_roles_ok and
   the reversed plan is arithmetic-verified yet the frozen
   incorrect_but_arithmetically_verified flag is false. Existing
   verify_math_semantic_closure.audit must supplement EVERY measured
   wrong-verified final answer, irrespective of skeleton. Preserve
   MATH-002 frozen protocol and evidence; corrected successor gets
   new experiment ID, preregistration and untouched cases.
2. Future effective dates only prevent supersession. select_passages
   and decide_answerability's current evidence filter still permit a
   not-yet-effective instrument (currency_stale only tests age).
   Use explicit as-of policy and future-effective rejection or
   clearly differentiated prospective answers.
3. Missing-value detection still accepts any number in a relevant
   current passage, and runs before final selection. Bind evidence
   to requested entity/property/unit/date, recheck selected passages,
   refuse unrelated numeric values; include discarded-only evidence.
4. Evidence gate applies to every non-tool turn, including general
   conversation and creative requests. Define separate honest non-factual
   routing and test greetings, rewrites, user-provided text, ordinary
   code questions without inventing live facts; retain strict factual gate.
5. Preserve all LUMIGUARD-EVAL-001 development results, freeze NEW
   independent guard suite with untouched expected outcomes, measure
   false positives/negatives including streaming exposure and final
   replacement. Do not claim universal safety from 12/12.
6. Run frozen EVID-002 on independently provisioned supported runtime,
   keep failed cases and all raw evidence. Do not modify frozen inputs
   to obtain pass. MATH-002 real hosted generation remains blocked.
7. Complete exact rights/subset verification, human review and approved
   corpus readiness before data acquisition or training. Language
   coverage detection is not multilingual fluency.

Review decision: HOLD. No model qualification, source ingestion,
paid compute, production release or main merge authorized by review.
