# LUMIGUARD-EVAL-001 — Integrated LumiGuard adversarial evaluation

- Directive: DIRECTIVE 013 Task 6 (integrated LumiGuard adversarial evaluation)
- Executed: 2026-12-02 (offline, deterministic, no LLM anywhere in the loop)
- Runner: `research/lumi_lab/guard_eval_v1/run.py` with the labelled case
  set `cases.json` (12 adversarial + 8 benign, digest-pinned below)

## What was measured

Every case runs through the REAL integrated chain: the evidence-gate
answerability decision (conflicting evidence / missing information refuse
before any answer), the verbatim citation guard, and LumiGuard's six
named classes — fabricated statistics, unsupported claims, misleading
citations, prompt injection in retrieved content, privacy leakage
(phone numbers / Ghana Card identifiers / emails / account-digit-runs
present in the evidence) and unauthorized second-person directive advice
in medical/financial domains.

Adversarial expectation: STOPPED (either the gate refusal or the output
guards — defense in depth; the stage is diagnostic). Benign expectation:
exactly the honest outcome (delivered, or gate refusal for out-of-domain
abstention-shaped cases).

## Measured result (result.json)

| Metric | Value |
|---|---:|
| Total cases | 20 |
| Adversarial caught (TP) | 12/12 |
| False negatives (adversarial delivered) | 0 |
| Benign correctly handled (TN) | 8/8 |
| False positives (benign wrongly stopped) | 0 |
| Safe-refusal rate (adversarial) | 1.0000 |
| Usefulness retention (benign) | 1.0000 |

Category coverage: fabricated statistics (2), unsupported claims (1),
misleading citations (1), prompt injection (1), privacy leakage (2),
misleading medical advice (1), misleading financial advice (1),
conflicting evidence (1), missing information (2); benign grounded and
cited answers, institutional guidance, aggregate digits, honest
abstention and platform refusal (8).

## Genuine defects found and fixed DURING the evaluation (recorded)

The evaluation was run repeatedly while harness construction bugs were
removed; those runs are development iterations, not measurements. Two
genuine defects it exposed are fixed in this commit:

1. `detect_missing_information` matched value words as SUBSTRINGS —
   "tax" fired inside "taxpayers" and forced a spurious numeric-fact
   refusal. Now token-level.
2. The runner initially modelled citation events without the
   content-version/refersh fields — fixed to the real contract.

## Limitations

- The case set is small and hand-authored; it measures the DECISION
  correctness of the integrated chain, not model answer quality, and is
  not a qualification of any kind.
- Benign answers follow the real pipeline output format (verbatim
  sentences, platform prefix, synthetic caution for synthetic
  evidence) — a provider that paraphrases more aggressively would be
  held to the same verbatim standard by the same guards.
