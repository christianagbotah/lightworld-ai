# LUMI-MATH-001 — measured structured math evaluation

Hosted execution 46709895103, commit 72135a3:
https://github.com/christianagbotah/lightworld-ai/actions/runs/46709895103

Verified Qwen3-4B Q4_K_M publisher GGUF and llama.cpp b12864, paired direct
(48-token budget) and plan (96-token budget) outputs for 30 original
synthetic cases. Nine plain-text tokenizer probes matched, authenticated
local inference was exercised. No private benchmark material.

| Metric | Direct | Plan-assisted |
|---|---:|---:|
| Answerable exact matches | 4/24 | 4/24 |
| Honest missing-info refusal | 6/6 | 0/6 |
| Answerable abstentions | 2 | 0 |
| Wrong arithmetically verified answerable results | n/a | 3 |

All three preregistered gates failed. The supplementary independent
closure diagnostic also failed, counting the same three wrong verified
answers (no additional missed cases in this run). Eight plans refused;
nine execution refusals; nine wrong-delivered classifications (six are
missing-information plans, not necessarily delivered numeric answers).
The raw plans repeatedly copied the demonstration values/operations,
including on incomplete questions. This is a diagnostic observation,
not evidence that changing a prompt alone will solve the problem.

All 30 bridge outcomes and frozen aggregate scores independently
recomputed from the actual raw model outputs on Python 3.11; source
digests, artifact identities and tokenizer diagnostic checked. The
runtime execution succeeded, but the research acceptance gate FAILED.
No prompt retuning, no threshold changes, no qualification, no deployment.
The preserved runner and source copies are evidence, not the application
runtime. Review the frozen protocol for unequal output budgets and
oracle skeleton limitations before interpreting comparative performance.
