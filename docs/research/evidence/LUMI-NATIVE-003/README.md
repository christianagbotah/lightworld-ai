# LUMI-NATIVE-003 — varied wording and counterfactual extraction

Separate isolated-CPU experiment; frozen source/protocol in
research/lumi_native/v3. The previous 002 checkpoint was loaded only
for a comparator on identical fresh prompts. 003 trained from random
weights: 128768 parameters, own train-only byte BPE, seed 20261204,
1200 fixed AdamW steps, answer/EOS weight 5x; original synthetic
inventory tasks, group-disjoint 1080/120/180 examples. Test includes
two unseen wording forms but overlapping vocabulary and fact values.

| Form | 002 exact | 003 exact | 002 exact pairs | 003 exact pairs |
|---|---:|---:|---:|---:|
| Familiar | 59/60 | 54/60 | 29/30 | 24/30 |
| Novel 1 | 34/60 | 55/60 | 10/30 | 26/30 |
| Novel 2 | 23/60 | 44/60 | 4/30 | 17/30 |
| Combined novel | 57/120 | 99/120 | 14/60 | 43/60 |

Five of seven development gates passed; both per-novel acceptance
gates failed (novel2 <45/60 exact and <21/30 pairs). No posthoc tuning,
no model qualification or promotion. Familiar performance regressed.
All 180 initial 003 predictions were incorrect before training.
New checkpoint reload exactly reproduced all 180 test outputs and
tensor identity. Training time 12.37s, peak RSS 344724 KiB in the
isolated ChatGPT CPU environment (not shared VPS or hosted CI).
Raw score counts/pairs and SHA256 bindings checked independently in
a second process. No second training reproduction or independent
external-runtime replication claimed.

Private owner research archive includes both actual checkpoints,
tokenizers, frozen code, synthetic corpus, complete raw generations,
losses, summary and file hashes. It must be retained privately:
lumi-native-003-private-research.zip, 1154756 bytes, SHA256
4f4eb6f49df72c4e63e2fbc2bf277fd30752f41cb3bd95ef8fea9a4806faf37c.
No checkpoint published to GitHub; durable private VPS retention
not yet verified. Reproduction requires authorized private baseline
checkpoint and tokenizer at the exact paths in the archive.
No pretrained weights in 003, Ghanaian knowledge, broad language
understanding or production claim. Future research must use fresh
split/templates and address both pair accuracy and familiar regression,
with rights-cleared natural-language expansion separately.
