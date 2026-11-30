# Controlled-beta budgets and capacity gate (DIRECTIVE 011 Task 6)

Deployment is a MEASURED decision. This file records the budgets a beta
host must satisfy BEFORE any rollout, and the measured numbers that
justify them. The shared VPS is NOT a beta host until its model-serving
capacity is actually measured (see the gate below).

## Budgets (per beta host, from the compose overlay)

| Component | Memory limit | CPU limit | Notes |
| --- | --- | --- | --- |
| postgres | 2 GiB | 2.0 | beta cohort workload; shared_buffers tuned separately |
| api | 4 GiB | 4.0 | documents + OCR + TTS + model serving headroom |
| web | 1 GiB | 1.5 | Next.js standalone server |
| proxy (nginx) | 128 MiB | 0.25 | TLS + rate limiting |
| **Total (services)** | **7.1 GiB** | **7.75 cores** | plus OS baseline; host must exceed by >= 25% |

## Model-serving budget (the honest constraint)

The baseline candidate serving profile is BF16 CPU (Qwen3-4B class,
LUMI-BASELINE-004): measured peak process RSS 8.022 GiB and mean
latency 35.4 s per response on the hosted runner. Consequences for the
beta host:

* A 4 GiB api limit CANNOT hold a resident Qwen3-4B BF16 model. Either
  the api budget is RAISED for the model-serving profile, or the beta
  serves the smaller verified runtime (Qwen3-0.6B / 1.7B class) with
  budgets set from ITS measured profile.
* The DIRECTIVE 011 Task 2 protocol (measured first-token latency,
  tokens/sec, peak RSS, concurrent throughput per runtime) is what
  fills this table with real numbers per candidate. No serving
  configuration is chosen from estimates.
* Concurrent chat budget: with the rate limits above, the beta cohort
  is sized so that peak concurrent generations stay within the
  measured throughput - NOT the marketing number.

## Capacity gate (blocking)

Before deployment the operator records, in this directory, a signed
`CAPACITY_REVIEW.md` with:

1. host total memory / cores / disk (measured, not claimed);
2. the chosen serving profile + its measured peak RSS, latency and
   throughput (DIRECTIVE 011 Task 2 evidence);
3. the resulting maximum concurrent-generation count;
4. disk forecast for documents + backups + model artifacts (>= 30%
   headroom);
5. the explicit statement whether the SHARED VPS satisfies 1-4. Until
   this review exists with numbers, NO deployment is performed on the
   shared VPS or anywhere else.
