# LUMI-NATIVE-002 — independently initialized synthetic research model

2026-12-02. LUMI-NATIVE-001 remains frozen and unexecuted because GitHub
Actions is disabled. Separate 002 experiment executed twice on the
isolated ChatGPT CPU environment, not on the shared VPS. No pretrained
weights/tokenizer or external data. Original 160-entity synthetic corpus:
360 train, 60 validation, 60 test examples, group-disjoint. Train-only byte
BPE vocabulary 320; 128,768 trainable parameters; two decoder blocks,
width 64, four heads, context 128, tied embedding/head. Random seed
20261202; 500 fixed AdamW steps, batch 16, LR .002, Torch 2.10.0+cpu.

| Metric | Before | After |
|---|---:|---:|
| Validation exact (including EOS) | 0/60 | 60/60 |
| Test exact (including EOS) | 0/60 | 59/60 |
| Validation next-token loss | 5.7593048683 | 0.9325297467 |
| Test next-token loss | 5.7426509943 | 0.9771893579 |
| Test perplexity | 311.89013497 | 2.65697792 |

All six frozen development gates passed. First/last 50-step mean losses
2.8102220941 / 0.5017254043. Training 4.8081 seconds, repeat 5.52995
seconds; first run peak RSS 332932 KiB. Real safetensors checkpoint
599336 bytes; reload exact tensor hash and probe logits. Same-seed
repeat in same environment reproduced byte-identical checkpoint, all
500 losses, raw output sequences, and metrics. This is repeatability,
not an independent external-runtime replication.

Separate frozen LUMI-NATIVE-002-AUDIT-001 used 30 unseen entity groups,
two matched counterfactuals per group and two wording forms (120 prompts).
Familiar format 54/60 exact, 24/30 pairs both correct; unfamiliar wording
37/60 exact, 9/30 pairs. Both robustness gates failed (required >=54/60
and >=27/30 familiar pairs; >=42/60 and >=21/30 reworded pairs).
No posthoc tuning or weight updates. Narrow synthetic contextual
extraction only; no general intelligence, Ghanaian knowledge, language,
or production/commercial qualification. These failures remain binding.

Exact frozen train and audit source/protocols under
research/lumi_native/v2. SHA256 transfer verification passed. Public
record retains aggregate results and artifact provenance, not tensors.
Full raw records, verifier, corpus, tokenizer, and actual checkpoint
retained in owner-downloadable private research archive:
lumi-native-002-private-research.zip (SHA256
c74c198579ea8525c4c80350f47f46e8158f1e3c46e4c64500033ca5ab7fea3a).
The archive is not yet durably stored on the authorized VPS; owner
should retain it privately. No public artifact upload, production
deployment or shared VPS training. Standalone package verification
passed for corpus separation, raw aggregate scores, audit gates and
checkpoint tensor bytes. No claim that hosted CI ran.

Next: separate preregistered successor with diversified surface forms
and counterfactual training pairs, disjoint groups/templates and
fresh adversarial tests; preserve 002 as immutable baseline. Durable
private checkpoint retention, independent runtime verification, rights-
cleared natural language corpus and serving qualification remain open.
