# LUMI-ADAPT-002 — original public multitask adaptation

Hosted workflow 46574180217, original protocol commit 9bd505b:
https://github.com/christianagbotah/lightworld-ai/actions/runs/46574180217

Pinned Qwen3-0.6B pretrained FP32 CPU, LoRA rank 8, alpha 16, LR 0.0003,
96 fixed optimizer steps per seed, 48/16/24 synthetic train/validation/test
rows, and a separate unchanged 24-item public regression suite.
No confidential suite material, real-world factual data, paid GPU, or
retained deployable adapters. All results, positive and negative, are retained.

## Seed 20261202 (completed and independently verified)

- New synthetic test: 11/24 -> 13/24.
- Citation selection: 2/6 -> 4/6; integrity decision: 6/6 -> 6/6;
  numerical reasoning: 0/6 -> 0/6; record grounding: 3/6 -> 3/6.
- Prior benchmark: 5/24 -> 7/24; lost correct IDs: none; newly correct:
  GHDEV-017 and GHDEV-023.
- Validation loss: 1.2560418341 -> 2.3714234549 (worse).
- 112 changed adapter tensors; measured elapsed 137.353s.
- Pre-registered acceptance signal FAILED because validation loss increased.
  This alone prevents an overall two-seed favorable signal, regardless of
  the outcome of seed 20261201. No parameter retuning.

## Diagnostic observations from raw predictions

The record-grounding task refused every present reserve quantity, as well
as correctly refusing absent values. That is over-abstention, not successful
grounding. Every numerical answer remains wrong; the adapted model often
produces near-repeated unrelated numbers. Citation selection improved on
missing-source cases but misclassifies both B-source cases as UNKNOWN;
the original answers "Answer: B" were semantically correct but failed strict
format scoring. Integrity decisions were perfect already before training;
the synthetic task is explicitly instructed and establishes no broader
safety improvement. The aggregate gain does not establish robust learning.
Training/validation/test templates, numeric ranges and vocabulary differ;
these are deliberately related synthetic tasks, not independent expert
evaluation. Preserve the exact scoring protocol.


## Seed 20261201 (completed and independently verified)

- New synthetic test: 11/24 -> 11/24.
- Prior benchmark: 5/24 -> 10/24.
- Lost correct IDs: []; newly correct: ['GHDEV-012', 'GHDEV-017', 'GHDEV-019', 'GHDEV-021', 'GHDEV-023'].
- Validation loss: 1.256043461 -> 2.634699724.
- 112 changed adapter tensors; elapsed 231.712s.
- Individual preregistered signal: FAIL.

## Final decision

Both hosted jobs completed successfully. The pre-registered two-seed
research acceptance signal FAILED. Success of the execution workflow
is not success of adaptation. The two seeds must not be pooled as
48 independent unseen questions: both evaluated the same test examples.
No model promotion or claim of robust intelligence improvement.
The verifier independently reproduced both data and all four score sets
for each seed, including previously correct answer losses.
