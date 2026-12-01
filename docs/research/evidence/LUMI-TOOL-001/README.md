# LUMI-TOOL-001 — measured tool-assisted word problems

Hosted run 46578729404, executed protocol commit 1518e42.
https://github.com/christianagbotah/lightworld-ai/actions/runs/46578729404

Qwen3-4B Q4_K_M, pinned publisher GGUF and llama.cpp b12864, CPU.
24 original synthetic cases: 16 answerable, 8 missing information.
Paired direct and expression proposal runs, 48 generated tokens maximum.
The existing dual-method calculator executed model-proposed expressions.

Direct strict exact match: 8/24 (0/16 answerable, 8/8 missing).
Assisted: 19/24 (11/16 answerable, 8/8 missing).
Assisted answerable abstentions: 4. Wrong delivered: 1.
Wrong but arithmetically verified: 1. Pre-registered gate FAILED.
Direct outputs often violated requested answer format or were truncated;
strict exact-match failure is not proof all underlying calculations were wrong.

The model added a discount instead of subtracting it: (240 * 15) / 100 + 240,
giving 276 instead of 204. Both arithmetic evaluators agreed on the incorrect
semantic expression. Correct arithmetic is not correct interpretation.
Four other assisted answers were refused by the restricted operand policy:
implicit doubling and percentage-to-decimal conversions. These are useful
diagnostics, not reasons to weaken the frozen gate. Develop a separately
preregistered structured semantic plan and a new independently reviewed
evaluation set before comparing a successor.

Independent verification: recomputed both scores and all 24 tool outcomes;
checked runner, cases, bridge, calculator and pinned artifact identity hashes.
Original raw results retained. No model promotion, live deployment, private
material or paid GPU. No retuning against this set.
