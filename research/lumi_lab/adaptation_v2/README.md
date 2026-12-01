# LUMI-ADAPT-002 — preregistered public development experiment

Independent follow-up to the three-label LUMI-ADAPT-001 experiment. Use the
same pinned Qwen3-0.6B pretrained model, fixed LoRA configuration (rank 8,
alpha 16, q_proj/v_proj, LR 0.0003, two epochs, 96 total updates), two fixed
seeds (20261201, 20261202), standard CPU runners. No new paid resources.

Original synthetic dataset: 48 train / 16 validation / 24 test. Four balanced
task families: evidence extraction/abstention, simple multi-step arithmetic,
source selection, and explicit integrity decisions. Templates and entity IDs
are disjoint across partitions, but the tasks are deliberately related.
This is a development generalization test, not an independent confidential
qualification or a genuine native-language assessment. No private held-out
items, external corpora or real-world factual claims are used. The integrity
task tests a narrow explicitly instructed classification, not overall safety.

Evaluate the new test set and the unchanged historical 24-case public
development suite before and after training. Score with the same exact-match
function; report all outcomes, per-family scores, validation loss, individual
lost/gained legacy answers, actual adapter changes and runtime evidence.
No retuning after viewing results. A favorable signal requires improvement on
both seeds, lower validation loss on both, and no regression in old benchmark
total **or loss of previously correct cases**. Failure is informative and
must be preserved; this signal can never authorize beta or production.

Use only ephemeral adapters; publish no weights or private data. Keep the
older experiments byte-for-byte intact. Actual hosted results pending.
