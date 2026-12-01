# Independent Directive 012 recovery review

Original bundle SHA-256: c370281db8d967aaefd312f15cfcabfcf61d609f7195fe55f3d18865f777d035.
Original refs were 2f4fd5d, 4b15d2e, e1ca4f2, a80fcb6. Complete original
history and strict Git integrity passed in an isolated object store.
The original bundle is preserved privately. The candidate preserves all
seven original recovery commits unchanged and replays eleven subsequent
commits with identical changes except for one confidential investigation
report replaced with an aggregate-only version. Original and candidate
commit IDs therefore differ; the original is not suitable for public push.
The candidate is not an authorization to publish or deploy. Manual review
of all source and workflow changes is still required.

## Independent findings

- The original credential-pattern screen covered 112 outstanding blobs
  and commits, 1,933,525 bytes, no matching patterns. Not proof of absence.
- The confidential qualification aggregate records recompute to 4/14
  (RUN-001) and 8/14 (RUN-002), rather than the narrative 6/14 and 9/14.
  Raw aggregate JSON unchanged. Both gates remain refused. Private
  individual answers are not available for independent re-scoring.
- PUT was absent from CORS allowed methods; added it with a preflight
  regression test. Escape handling was still vulnerable to focus loss
  and native event bubbling; added top-modal capture and a browser
  focus-loss assertion. Database and browser tests require hosted checks.
- LUMI-MATH-001 is frozen and remains unchanged. Its semantic skeleton
  checks operation classes and directions, not operand roles. A synthetic
  reversed-operand percentage plan returned -21 instead of 204 while
  declaring interpretation and arithmetic correct. Its original counter
  missed the wrong result. The supplementary independent diagnostic
  counts ALL wrong arithmetically verified answers, and records those
  missed by the frozen counter. This limitation is documented before any
  hosted run; no qualification can be inferred from either gate.
- Math planning is an offline research module, not yet a proven general
  application-level semantic verifier. No production qualification.

Local independent tests: 110 focused mathematical planning, protocol,
LumiGuard and llama.cpp engine contract tests passed against the original
source. Database-dependent tests blocked by missing aiosqlite in the
review sandbox. No actual model weights loaded in this review. Additional
candidate changes require hosted Foundation CI, browser journey, beta
overlay rehearsal, actual math experiment, and independent security review.
