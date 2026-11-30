# Staged model-powered journey (DIRECTIVE 010 Task 1)

This runbook executes the COMPLETE Lumi application journey in isolated
staging with VERIFIED PRETRAINED WEIGHTS — two real processes (the
isolated model-serving runtime and the FastAPI backend) driven over real
loopback HTTP.

## What the journey verifies

1. Artifact pre-flight: offline re-verification of the weight + tokenizer
   manifest hashes BEFORE anything serves traffic (fail-closed).
2. Serving identity: `GET /v1/models` + `GET /v1/identity` prove the
   pinned identity is what the process actually loaded.
3. Genuine process memory: `/health` reports real RSS (measured from
   `/proc`, never estimated).
4. Registration + login (real JWT), session creation.
5. Tenant document upload through the real scan pipeline (malware scan
   verdict, parse isolation worker, injection findings).
6. Grounded streaming chat (SSE `route` -> provisional `delta`s ->
   `citation`s -> `done`), with the citation guard's fail-closed
   integrity gate live (an unverifiable draft is REPLACED by the
   withheld-answer notice — that replacement is a PASS, not a failure).
7. Document question answering against the uploaded tenant document.
8. Mathematical tool routing: capability analysis + exact tool-executed
   calculation (144*12 = 1728, verified=True).
9. Conversation history persistence (user + assistant messages).
10. Mid-stream CANCELLATION: the client disconnects mid-stream over real
    TCP; the serving runtime's cancelled-generation counter increments
    and the interrupted-marker contract holds.
11. Concurrent generations (default 3 parallel streaming turns) with
    wall-clock and per-turn latency measurements.
12. Final serving stats (started/completed/cancelled/failed + peak RSS).

Every step is timed and recorded into
`deploy/staging_journey/<stamp>/journey.json` + `journey.md`.

## How to run

```bash
# 1. Provision the verified artifact (license-allow-list enforced, pinned
#    revision, hash manifest written; weights stay OUT of git).
python scripts/provision_model_artifact.py \
    --model-id HuggingFaceTB/SmolLM2-135M-Instruct \
    --revision 12fd25f77366fa6b3b4b768ec3050bf629380bac \
    --dest artifacts/SmolLM2-135M-Instruct

# 2. Run the journey (boots both processes on free loopback ports).
python scripts/staging_journey.py --artifact-dir artifacts/SmolLM2-135M-Instruct
```

Offline re-verification of an existing artifact:

```bash
python scripts/provision_model_artifact.py --dest artifacts/SmolLM2-135M-Instruct --verify
```

Requirements: torch + transformers installed (the genuine-AI CI job
already has them); ~1 GiB disk for the SmolLM2-135M-Instruct artifact;
no GPU, no paid services.

## Hosted-CI equivalent

`tests/test_staging_journey_d010.py` runs the same journey with a locally
built tiny genuine model artifact (2 layers, 64 hidden, n_positions=1024)
so the hosted genuine-AI job verifies the full path every push without
downloading weights: registration -> login -> session -> upload ->
grounded streaming turn -> document QA -> math routing -> history ->
mid-stream cancellation over real TCP -> concurrent generations. Two
additional regressions pin the DIRECTIVE 010 hang-prevention fixes: a
prompt beyond the model's positional capacity is refused HONESTLY and
fast (never a wedged stream), and a worker crash before the first token
is surfaced as an error (bounded streamer waits).

## Honest scope notes

* This is a staging rehearsal. It does NOT qualify any model for
  production; the qualification gates and the flag-disabled production
  promotion remain binding (ADR 0003).
* The uploaded journey fixture is SYNTHETIC and clearly labelled; no
  unauthorized dataset is used.
* The journey's latency/memory numbers are machine-specific; beta
  capacity planning uses the resource-sizing tool
  (`scripts/resource_sizing.py`) with the journey's measurements as
  inputs, never as guarantees.
