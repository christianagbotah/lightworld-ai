# CPU inference optimization — measured protocol and honest status
(DIRECTIVE 011 Task 2)

## What this increment contains

`research/lumi_lab/v1/inference_optimization/` + its unit suite
(`tests/test_inference_optimization_d011.py`) implement the MEASURED
protocol for CPU inference optimization of the Qwen3 serving candidates:

* **GGUF / llama.cpp first, commercially** — the protocol targets the
  pinned llama.cpp runtime (`ggml-org/llama.cpp`) with GGUF-converted
  weights as the primary optimization path; the identity rules are
  runtime-agnostic so any other verified local runtime can substitute.
* **Immutable weight identity** — every measurement binds: source repo
  + revision + per-file sha256, the exact GGUF blob sha256, the pinned
  llama.cpp commit, and the sha256 of the built binary. A result with
  unverifiable identity is refused.
* **Tokenizer verification** — before benchmarking, the optimized
  runtime must tokenize a frozen probe set (English, Twi, Ewe, Ga,
  Fante, Dagbani, numerals, code, punctuation) to the SAME token ids as
  the reference tokenizer. Tokenizer disagreement blocks publication.
* **Authenticated serving** — server mode is measured only after a
  live probe proves unauthenticated requests are refused (401).
* **Resource controls** — thread pinning within the CPU budget;
  mmap/mlock decisions recorded with every result.
* **Measured-only numbers** — first-token latency (prompt eval),
  tokens/sec (eval), peak RSS (from `/usr/bin/time -v`), and
  concurrent throughput (N real parallel processes, never
  extrapolated). The parser refuses anything without genuine
  `llama_perf_context_print` markers; there is NO code path that
  synthesizes performance numbers.
* **Independent accuracy evaluation** — the optimized runtime is
  compared against the published BF16 baseline evidence on the same
  frozen case set (greedy settings); the comparison rides with the
  result (`accuracy_guard`).

## Honest status: benchmark NOT RUN (no numbers claimed)

The measurement execution in this session was blocked by the
environment: cloning the pinned llama.cpp repository stalled (the
sandbox's git transfer path never completed beyond a few hundred
kilobytes), so no runtime build, no GGUF conversion, and therefore NO
performance numbers exist. Nothing was fabricated:

* No first-token-latency, tokens/sec, peak-RSS, or throughput figure
  appears anywhere in this increment for the optimized runtime.
* The unit suite proves the honesty gates: non-perf output is refused,
  zero-generation runs are refused, missing peak RSS is refused,
  unverified tokenizers cannot publish, and open servers cannot
  publish.
* The evidence directory `docs/research/evidence/LUMI-CPU-OPTIM-001/`
  is created ONLY by a real run of `verify_optimization.py` with
  `measured: true` in its sealed result.

## How to run the real measurement (operator)

1. Clone the pinned llama.cpp commit, build with
   `cmake -B build -DGGML_NATIVE=ON`, record the commit + binary sha256.
2. Download the pinned Qwen3 revision (publisher-verified sha256s),
   convert to GGUF, record the GGUF sha256.
3. Record reference tokenizer ids for the frozen probe set
   (`tokenizer_probe.jsonl` schema) from the HF tokenizer.
4. Run `measure_single` + `measure_concurrent` with pinned
   `ResourceControls`, then `verify_server_authentication` for the
   serving-mode result.
5. Emit the sealed result through `MeasurementResult.to_json` (the
   gates refuse anything unverified) and compare accuracy against the
   BF16 baseline evidence on the frozen suite.
