# LUMI-ADAPT-001 — actual pretrained adaptation evidence

Executed at c7155da on standard public GitHub CPU runner:
https://github.com/christianagbotah/lightworld-ai/actions/runs/46370927956

Base Qwen3-0.6B, pinned revision c1899de289a04d12100db370d81485cdf75e47ca, Apache-2.0.
FP32 CPU, LoRA rank 8 / alpha 16, q_proj and v_proj, fixed 72 steps.
Original synthetic ledger labels, 36 training / 12 validation / 18 test.
The three partitions use different prompt templates and distinct IDs but share
the same three semantic classes and deliberately regular synthetic task.
This is a narrow public research experiment, NOT a private independent
production benchmark or a native-language evaluation.

Before: 0/18 strict exact match. After: 18/18. Validation loss 7.4674573342
to 0.0035698743. 1,146,880 trainable parameters; 112 changed adapter tensors.
Measured elapsed 79.014 seconds; peak process RSS 4,953,680 KiB.
The adapter was saved ephemerally and hashed, but was NOT retained or published.
Its digest is evidence reported by the hosted runner, not an independently
rehashed adapter. No commercial model release, Ghana factual knowledge training,
private data or paid compute.

The downloaded results, environment, dataset, manifest, executed runner and
dataset generator are preserved. The independent stdlib verification script
research/lumi_lab/v1/verify_adaptation.py recomputes scores and hash bindings.
Generalization beyond this constrained task, retention of prior capabilities,
multi-seed reproducibility and qualification remain unmeasured.
