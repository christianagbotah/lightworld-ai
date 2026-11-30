# Quantization research — commercially suitable CPU inference (DIRECTIVE 010)

Status: implemented (one option) + documented (the others). No paid
infrastructure is used or required. This document is the honest record of
what we researched, what we implemented, what we measured, and what we
deliberately did NOT activate.

## Why quantization matters for Lightworld

The verified baselines run on CPU-only hosts:

* LUMI-BASELINE-003 (Qwen3-1.7B BF16): 14/24 (58.33%) — PR #14.
* LUMI-BASELINE-004 (Qwen3-4B BF16): 21/24 (87.50%), peak process memory
  8.02 GiB, mean generation 35.440 s for 24 tokens — PR #16.

The 4B model fits a 16 GiB-class host but its latency (≈1.5 s/token on
CPU) and memory are the binding constraints for any multi-user beta.
Quantization reduces the weight footprint and can improve CPU cache
behavior. It NEVER changes the qualification contract: a quantized
candidate is a DIFFERENT model candidate that must pass the same
evaluation gates (LumiBench-GH development suite + independent held-out
verification) before it is ever served.

## What is implemented: dynamic int8 (torch built-in)

`src/lightworld_ai/serving/quantization.py` implements and MEASURES the
one option that is both license-clean and executable on our CPU-only
hosts today:

* **Method**: `torch.ao.quantization.quantize_dynamic(model, {nn.Linear},
  dtype=qint8)` — PyTorch built-in, no new dependency, no cloud service.
* **What it does**: weights of Linear layers become int8 (1 byte/element)
  with fp32 activations quantized on the fly at runtime.
* **What is measured, honestly** (`measure_dynamic_int8`):
  - parameter storage bytes before/after (packed int8 tensors are
    unpacked and counted for real, not estimated);
  - greedy-generation wall-clock latency per prompt before/after;
  - whether outputs changed (they usually do — the report says so);
  - when an artifact gains NO storage reduction (weight-tied heads,
    architectures whose blocks are not `nn.Linear`), the report says so
    instead of rounding a non-win into a win.
* **Verified by tests**: `tests/test_staging_journey_d010.py` runs the
  measurement on a genuine model artifact (timing + token counts real)
  and separately proves the storage mechanics on an untied `nn.Linear`
  stack (fp32 -> int8 must measurably shrink).
* **Serving integration**: NOT enabled by default. A quantized candidate
  would be provisioned as its own artifact with its own manifest hash and
  would go through the SAME identity binding, evaluation gates and
  promotion decisions as any other model. No code path serves a quantized
  model that has not passed the gates.

## Measured on our own artifacts (recorded, not guessed)

The D010 test run records the honest numbers for the tiny genuine
artifact used in CI (weight-tied GPT2-style, 2 layers):

* quantized parameter storage is NOT smaller for this artifact — its
  lm_head is weight-tied (no separate head parameter to shrink) and its
  blocks are Conv1D, which dynamic int8 does not cover. The harness
  states this in `notes` — the honest non-result is itself evidence.
* On the untied `nn.Linear` stack the same mechanics measure a genuine
  storage reduction (int8 = 1 byte/element vs fp32 = 4), proving the
  measurement detects savings when they exist.

For production-scale artifacts the expected savings are 3-4x on the
quantized Linear weight storage; actual numbers will be recorded per
candidate artifact when compute budget allows (LUMI-ADAPT-001 is
ChatGPT's running experiment and is NOT duplicated here).

## Researched options and why they are NOT activated today

| Option | License | Runtime | Verdict |
|---|---|---|---|
| torch dynamic int8 | BSD-style (torch) | CPU | **Implemented + measured.** The only option executable on our hosts with zero new dependencies. |
| torchao int8/int4 weight-only | BSD-3 | CPU (torchao) | Viable future step; would add the torchao dependency. Recorded, not activated. |
| ONNX Runtime dynamic int8 | MIT | CPU | Viable; requires an export step + a second runtime. Would bypass our identity-bound serving runtime unless wrapped in the same attestation contract. Recorded, not activated. |
| GGUF / llama.cpp | MIT | CPU | Strong CPU story (2-4 bit), but a DIFFERENT serving stack; adopting it means a separate identity/attestation bridge before any traffic can flow. Recorded as future work behind the same contract, not activated. |
| bitsandbytes int8/int4 | Apache-2.0 | **CUDA only** | Excluded: we run CPU-only hosts and will not activate paid GPU infrastructure. |
| Commercial quantization APIs | various | cloud | Excluded: no paid services; also incompatible with the self-hosted, attested-serving requirement. |

## Qualification rules (unchanged and binding)

1. A quantized model is a different candidate: it needs its own artifact
   manifest, its own registered identity and its own evaluation runs.
2. Synthetic benchmark results alone never qualify anything for
   production (A DR 0003; production promotion stays flag-disabled).
3. Latency/memory claims in beta marketing or pricing must come from the
   staged journey measurements (`scripts/staging_journey.py`), not from
   upstream model cards.
4. No paid infrastructure: everything above runs on CPU hosts we control
   or on free hosted CI runners.
