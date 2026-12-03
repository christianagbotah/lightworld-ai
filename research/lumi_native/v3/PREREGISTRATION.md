# LUMI-NATIVE-003 — varied wording and counterfactual learning
Separate from immutable 002. Frozen before any 003 training/measurement.
Original synthetic inventory records, same three attributes/value sets as
002, new entity ranges: 180/30/30 train/validation/test groups, each pair
changes ONLY requested attribute. Training forms familiar plus two variants;
validation familiar plus separate wording; test familiar plus two unseen
wording templates, no test entities in training. 1080/120/180 rows. Novel
templates use overlapping vocabulary, not open-ended linguistic transfer.
Train-only BPE (320 token cap), same 002 architecture from archived source
verified hash. Fresh random seed 20261204. Two CPU threads; deterministic
algorithms; 1200 steps batch16 AdamW LR .002, weight decay .01, clipping 1.
Weighted next-token objective: 5x answer/EOS token weight, 1x other real
positions, pad excluded. No pretrained weights used in 003. Frozen 002
checkpoint evaluated unchanged on identical new test prompts, tokenizer
appropriate to each model. Greedy exact token continuation including EOS,
max12. 003 test gates: familiar >=51/60 and >=24/30 exact pairs; each of
both unseen forms >=45/60 and >=21/30 pairs; combined unseen correct
improvement >=12/120 over 002; tensor hashes change; safetensors reload
reproduces tensors and probe logits. Preserve every outcome, no retune.
No broad intelligence, Ghana-language, factual, or commercial qualification;
multiple training variables differ, so no isolated causal attribution.
Private tensor retention only. Not the original hosted 001 protocol.
