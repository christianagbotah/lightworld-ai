# D013 inference research — efficient serving for Lumi (Task 9)

Status: RESEARCH RECORD. Retrieval/verification date 2026-12-02. Nothing
in this document is a measurement claim beyond the repository's own
frozen evidence; every projection is arithmetic from PUBLISHED model
configurations and is explicitly labelled as a projection. No new
hosted execution occurred (GitHub Actions disabled — recorded blocker);
model weights are never installed on the shared development VPS.

## 1. Measured baseline facts (from frozen evidence, unchanged)

| Fact | LUMI-BASELINE-004 (BF16) | LUMI-CPU-OPTIM-001 (Q4_K_M) |
|---|---|---|
| Strict exact score | 21/24 | 21/24 |
| Mean generation | 35.440 s | 1.631 s |
| Mean first-token latency (TTFT) | — | 1.4227 s |
| Peak process RSS | 8.022 GiB | 4.446 GiB |
| Mean decode rate | — | 13.64 tokens/s |
| 2-slot aggregate (incl. prompt) | — | 2.26 tokens/s |
| Threads / ctx / max new tokens | — | 2 / 2048 / 24 |

Sources: `docs/research/evidence/LUMI-CPU-OPTIM-001/README.md` (run
46463724166) and the LUMI-BASELINE-004 record. Honest caveats preserved:
different runtime, threads, runner and weight format — NOT a controlled
quantization-only comparison; very short outputs; no long-context or
load-test guarantees.

## 2. Efficiency analysis of the measured facts

* **Quantization trade-off (observed)**: at the qualification-suite
  level of the frozen public cases, Q4_K_M matched BF16's strict score
  while reducing peak RSS by 44.5% (8.022 → 4.446 GiB) and mean latency
  by ~95% under the faster runtime. The honest reading: the suite (24
  short public cases) does not detect the precision delta BETWEEN these
  two formats; it does not establish parity on longer, harder or
  Ghanaian-language content — those remain unmeasured.
* **TTFT composition (arithmetic)**: measured TTFT 1.4227 s at a 24-new-
  token budget on CPU with 2 threads. For short prompts, prompt
  processing dominates; as context grows, TTFT grows roughly linearly
  in prompt tokens on CPU. CONTEXT (the bounded chat context) is the
  primary TTFT lever available without new hardware.
* **Concurrency (measured)**: 2 parallel slots gave 2.26 aggregate
  tokens/s including prompt overhead — concurrency scales sub-linearly
  on 2 CPU threads; thread allocation and slot count must be co-tuned
  per hosted runner, measured per configuration.
* **KV-cache memory (projection from published Qwen3-4B config)**:
  bytes/token = 2 (K+V) x 36 layers x 8 KV heads x 128 head dim x
  element size. fp16: ~144 KiB/token -> ~288 MiB at the measured 2048
  context, ~4.5 GiB at 32k context. Q8_0 KV: ~half. This bounds how
  far context can grow per hosted runner RAM before weight memory is
  eclipsed by KV memory.

## 3. Optimization directions (each requires a NEW measured experiment;
none is claimed as achieved)

1. **Context window tuning**: raise the serving context in measured
   steps (2048 -> 4096 -> 8192) with TTFT and RSS recorded per step; the
   KV arithmetic above bounds the feasible region per runner.
2. **KV-cache quantization** (llama.cpp `--cache-type-k/v q8_0`):
   projected ~50% KV memory reduction; accuracy impact on the frozen
   suites must be re-measured, not assumed zero.
3. **Thread/slot co-tuning**: 2 threads x 2 slots is one point, not a
   curve; a sweep with aggregate tokens/s and per-request TTFT is the
   next measured step on the restored hosted runners.
4. **Long-answer reliability**: all measured evidence caps new tokens
   at 24-96; sustained generation (500-2000 tokens) degradation is
   unmeasured and must be measured before any long-form claim.
5. **Prompt prefix caching** for repeated system+instruction prefixes
   (the platform's fixed instruction stack) — a candidate direction,
   unmeasured.

## 4. Candidate register for the next commercially compatible model
(rights verified from PRIMARY sources, retrieved 2026-12-02)

| Candidate | License (verified from primary source) | Commercially compatible | Key published specs | Evaluated? |
|---|---|---|---|---|
| Qwen3-8B (Qwen/Qwen3-8B) | Apache-2.0 (LICENSE file read from the repository) | YES | 8.2B params, 36 layers, GQA 32Q/8KV, 32k native context (131k YaRN) | NO — blocked on hosted compute |
| Phi-4-mini-instruct (microsoft) | MIT (model card + Microsoft docs) | YES | 3.8B params, 128k instruct context | NO — blocked on hosted compute |
| Gemma 3 4B (google) | Gemma Terms of Use (custom license: use restrictions and conditions) | NOT AUTOMATICALLY — the custom terms impose use limitations; require a review before any adoption | 4B multimodal, 128k context | NO — blocked, and rights review required first |

Blog-level claims of a newer Gemma release being Apache-2.0 were seen
during retrieval but NOT verified from a primary license file at the
retrieval date; they are recorded as unverified and are not relied on.
No candidate has been downloaded, executed or evaluated in this task;
every evaluation requires the restored hosted runners and remains
subject to the qualification protocol (nothing here claims any quality
result for any candidate).

## 5. Blockers recorded (honest state)

* GitHub Actions is disabled on the repository account (recorded
  2026-12-02): no hosted measurement of any optimization direction or
  candidate can run.
* Model weights are never installed on the shared development VPS
  (standing rule).
* The publisher GGUF provenance limitation recorded in
  LUMI-CPU-OPTIM-001 (conversion equivalence to the exact BF16
  snapshot not independently proved) is unchanged.
