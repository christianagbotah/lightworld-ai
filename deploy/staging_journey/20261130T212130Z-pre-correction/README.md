# Qwen3-0.6B operational journey - PRE-CORRECTION evidence (DIRECTIVE 011)

This is the honest evidence of the complete Qwen3-0.6B operational journey
attempt on the UNCORRECTED runtime at canonical main 68d0dac, BEFORE the
DIRECTIVE 011 operational runtime corrections. The POST-CORRECTION run of
the same journey is preserved alongside this directory
(20261130T213231Z) - BOTH evidence sets are kept.

Artifact: Qwen/Qwen3-0.6B @ c1899de289a04d12100db370d81485cdf75e47ca
(Apache-2.0, provisioned + hash-manifested; artifact sha256
b3de4273a0334b1505f73cb1eb18da528b639d299263a923c979a5222cf2cbd3).
Host: 4 GiB RAM sandbox, no swap, pinned ML stack
(torch 2.15.0+cpu / transformers 5.24.1).

## Observed outcome (no fabrication)

The pre-correction runtime FAILED BEFORE any capability step could run:

1. `journey-run.txt` - the journey script itself: the serving runtime never
   became ready within its 240 s budget (the process died during launch),
   so the journey terminated at `serving-runtime-launch` with zero
   capability steps executed.
2. `serving-runtime-crash.txt` - the direct reproduction of the launch
   failure with the full stderr, which contains the two root defects:
   - `[transformers] `torch_dtype` is deprecated! Use `dtype` instead!`
     - the engine loaded weights through the DEPRECATED `torch_dtype`
       kwarg instead of the canonical transformers 5.x `dtype` argument.
   - `Out of memory: Killed process ... anon-rss:3583880kB` - the kernel
     OOM-killed the serving process DURING weight loading: the uncorrected
     engine read the ENTIRE 1.4 GiB safetensors file into memory (whole-
     file `read_bytes()` retention for hashing) WHILE ALSO loading the
     model, and the engine's default dtype silently upcast the BF16
     checkpoint to FP32 (0.6B params -> ~2.4 GiB) - ~3.6 GiB total on a
     4 GiB host with the API process still to run.

## Defect chain (verified against the 68d0dac code, in order)

1. Whole-file retention during artifact hashing (engines.py
   `_load_artifact_bytes` reads every weight file with `read_bytes()` and
   keeps the bytes alive across the model load).
2. Incorrect dtype loading: deprecated `torch_dtype` kwarg + default
   `dtype="float32"` silently upcasting a BF16 checkpoint to FP32.
3. Raw-prompt generation (no model-native chat-template rendering).
4. Special tokens leaked into streamed output (streamer decoded without
   `skip_special_tokens=True`).
5. Weak answer instructions (no verbatim-evidence / concrete citation
   instruction).
6. No honest separation of answered tasks, incorrect answers and safe
   refusals in the journey evidence.

Defects 1-2 are directly evidenced by the logs in this directory
(deprecation warning + kernel OOM record). Defects 3-6 are verified from
the 68d0dac source; the post-correction journey evidence demonstrates
each correction in operation.

Honest scope: this is a staging rehearsal evidence set, NOT a production
qualification. No training, no paid compute, no unauthorized dataset.
