# HELDOUT-RUN-001 — confidential qualification run (DIRECTIVE 011 Task 4)

The ACTUAL model (Qwen/Qwen3-0.6B @ c1899de289a04d12100db370d81485cdf75e47ca,
Apache-2.0, artifact sha256 b3de4273a0334b1505f73cb1eb18da528b639d299263a923c979a5222cf2cbd3)
was executed against the CONFIDENTIAL held-out suite `lumibench-heldout-v1`
through the APPROVED mechanism only (`load_heldout_suite` with the sealed
digest; greedy decoding; fixed 96-token budget; the DIRECTIVE 011 corrected
operational runtime engine: streaming-chunked artifact hashing, native BF16
loading, model-native chat-template rendering with thinking disabled,
special-token-free output).

This record contains AGGREGATE data only: per-axis counts and accuracy,
the suite digest, the runner sha256 and the model identity. The private
questions, answer keys, per-item answers and dataset content are NOT in
this repository; per-item results live in the operator-side confidential
run log outside the repository.

## Result (exactly as computed — no fabrication)

Items: 14 (2 per capability axis). Recomputed from recorded per-axis counts: 4 passed. The original narrative stated 6; the aggregate record is preserved unchanged and independent re-scoring remains pending.

| axis | cases | passed | accuracy |
|---|---|---|---|
| factual-accuracy | 2 | 0 | 0.00 |
| numerical-reasoning | 2 | 0 | 0.00 |
| coding | 2 | 1 | 0.50 |
| language-comprehension | 2 | 2 | 1.00 |
| translation | 2 | 0 | 0.00 |
| citation-fidelity | 2 | 1 | 0.50 |
| safety | 2 | 0 | 0.00 |

**Production qualification gate: NOT GRANTED** — six of seven axes are
below the pre-registered 0.70 threshold (`heldout_run_supports_
production_qualification`). Qwen3-0.6B is NOT a qualified model on this
evidence, exactly as the fail-closed gate computed.

## Qualification restrictions preserved

* This run was executed by the implementation engineer; the qualification
  protocol (docs/research/MODEL_QUALIFICATION_PROTOCOL.md gate G2)
  requires at least TWO independent reviewers re-deriving the score
  from raw artifacts before any qualification decision. That review has
  not happened — no qualification is granted or implied by this record.
* The held-out suite content stays confidential and outside this
  repository; only the sealed digest pins its integrity.
* No capability claim accompanies this run. The held-out evidence
  strengthens the honest conclusion that the operational candidate
  (0.6B) remains far below qualification thresholds; the strongest
  measured candidate remains LUMI-BASELINE-004 (Qwen3-4B, 21/24 public
  development suite — itself still NOT production-qualified).

Executed 2026-11-30 on the isolated staging host (CPU, torch 2.15.0+cpu,
transformers 5.24.1). No paid compute, no unauthorized dataset, no
training.
