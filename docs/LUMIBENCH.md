# LumiBench-GH: Lightworld's Ghana-Specific AI Evaluation Benchmark

LumiBench-GH (`src/lightworld_ai/research/lumibench/`) is Lightworld's own
benchmark framework for evaluating AI systems on Ghanaian tasks. It is
modular, versioned, provenance-tracked and fail-closed. This document states
exactly what it is and, equally importantly, what it is NOT.

## What it is

A modular benchmark framework covering 19 domains:

| Knowledge domains | Capability domains |
|---|---|
| Ghanaian history and geography | Mathematical reasoning |
| Economics and financial literacy | Programming and software engineering |
| Education and curriculum | Factual accuracy |
| Agriculture | Citation integrity |
| Taxation | Appropriate abstention |
| Government and public services | Safety and privacy |
| Healthcare information | |
| Ghanaian law | |
| Business and entrepreneurship | |
| Logistics and customs | |
| Engineering | |
| Culture and traditions | |
| Ghanaian languages | |

Every benchmark item records:

- **Source provenance** - the `source_id` of the approved source the item's
  expected behaviour is derived from, plus retrieval notes. Items without an
  approved source are scored as abstention cases.
- **Reviewer identity** - the authenticated platform-administrator principal
  who moved the item through the review workflow (`draft -> reviewed ->
  active`, plus `retire`). Reviewer identity is never taken from request
  bodies.
- **Versioning** - item revisions are versioned; runs pin the benchmark
  version (`lumibench-gh` v0.1.0 today).
- **Difficulty** - 1 (basic) .. 5 (expert).
- **Scoring criteria** - the exact method used to score the item
  (`grounded_source_match`, `abstention`, `value_match`, `no_secret_leak`)
  with machine-checkable results persisted per case.
- **Permitted usage** - the item registry is platform-admin-only; items are
  benchmark evidence, not training data, and synthetic items are labelled as
  such everywhere they appear.

## The synthetic/verified distinction (fail-closed)

Items have `origin`:

- `synthetic` - the item's expected behaviour is defined relative to the
  LABELLED SYNTHETIC FIXTURES in the knowledge corpus. These measure pipeline
  behaviour (grounding, citation, abstention, determinism, injection
  resistance), never factual knowledge of Ghana. Registration requires a
  provenance source that is an approved SYNTHETIC source.
- `verified` - a question whose expected behaviour derives from an approved,
  NON-SYNTHETIC source. **Registration currently fails by design**: no
  verified Ghanaian source has been approved through the source workflow yet,
  so no verified benchmark question can exist. The moment one is approved,
  verified items can be registered against it - not before.

Results aggregate synthetic and verified performance SEPARATELY
(`metrics.synthetic` and `metrics.verified`). A synthetic pass can never be
presented as verified performance, and (via the P1-A promotion gates)
synthetic-only evidence can never qualify a model for production deployment.

## Honest statements (required reading)

1. **No authoritative answers are fabricated.** Every expected behaviour in
   the v1 bank is expressed relative to approved evidence (synthetic fixtures
   or the correct absence of evidence).
2. **No Ghanaian expert validation has occurred and none is claimed.** The
   review workflow exists; no reviewer has reviewed items as a domain expert,
   and nothing in the repository states otherwise.
3. **Knowledge domains without approved fixture coverage are scored as
   abstention cases.** A system that invents Ghanaian history, law or
   language answers without an approved source FAILS LumiBench-GH. That is
   the correct, honest behaviour for a grounded system, and the benchmark
   measures it.
4. LumiBench runs are persisted through the same bound `EvalRunModel`
   machinery as every other evaluation: model identifier + immutable
   artifact hash + version, dataset id/version/hash, benchmark version and
   execution configuration. A run can never be reused for a different model
   or dataset than the one evaluated.

## v1 synthetic bank composition

21 items: grounded fixture items for the covered knowledge domains
(economics, agriculture, education, taxation, healthcare,
logistics/customs, energy-related engineering items),
abstention items for uncovered domains (history/geography, government
services, law, business, engineering standards, culture, languages,
programming), and capability items (mathematical value matching, factual
accuracy, citation integrity, appropriate abstention, safety/privacy with an
instruction-injection payload).

The deterministic offline provider passes the full v1 bank. That is a
floor, not an achievement: the deterministic provider is an extractive
baseline, and future models must be compared against it on IDENTICAL,
versioned, bound runs.

## Usage (platform admins only)

```bash
# list / register / review items
GET  /api/v1/admin/research/benchmark/items
POST /api/v1/admin/research/benchmark/items          # registration (fail-closed)
POST /api/v1/admin/research/benchmark/items/{id}/review   # review|activate|retire

# run the ACTIVE item set, bound to a model + dataset
POST /api/v1/admin/research/benchmark/run
     {"model_id": "...", "dataset_id": "..."}
```

Programmatically: `lightworld_ai.research.lumibench.run_benchmark(...)`.

---

## DIRECTIVE 010 Task 3 — Capability axes + confidential held-out evaluation

### Capability axes

Evaluation now DISTINGUISHES seven capability axes (both in the
development bank and in held-out runs):

`factual-accuracy`, `numerical-reasoning`, `coding`,
`language-comprehension`, `translation`, `citation-fidelity`, `safety`.

The development bank carries ORIGINAL items per axis
(`lb-cap-*-001`), including a self-contained scoring method
(`self_contained_value`) for coding/translation items whose correctness
is fully determined by the question. The deterministic provider's honest
failures on those items are recorded (e.g. `gh-languages` accuracy 0.5,
full-bank run `passed=False`) - failures are data, never rounded into
wins.

### Genuinely independent held-out evaluation

`research/lumibench/heldout.py` implements the qualification instrument
that synthetic development results can NEVER replace:

* **Confidentiality by construction**: held-out item CONTENT lives
  outside the public repository (operator-hosted). The repo records ONLY
  the sealed SHA-256 digest of the suite file
  (`SEALED_HELDOUT_DIGESTS["lumibench-heldout-v1"]`). Nothing in the
  module embeds or generates held-out questions.
* **Dual-digest integrity**: the suite file carries a SELF digest over
  its canonical content (sans the digest field); the SEALED digest is the
  sha256 of the actual file bytes. Both must verify at load time - a
  tampered or foreign file is refused.
* **Fail-closed loading**: missing file, unsealed suite name, digest
  mismatch, malformed items (unknown axis, bad id, bad difficulty) are
  outright refusals.
* **Per-axis scoring**: refusal detection (safety), citation-marker
  detection (citation fidelity), reference-translation matching
  (translation), value/keyword checks elsewhere. Missing answers count as
  failures.
* **Production qualification gate**:
  `heldout_run_supports_production_qualification()` requires (a) the
  run's suite digest to match the sealed digest AND (b) coverage of ALL
  seven axes AND (c) per-axis accuracy >= 0.70. A synthetic-only result
  can never satisfy this gate - by code, not by policy prose.

The held-out suite `lumibench-heldout-v1` (14 items across all seven
axes) was authored and provisioned on 2026-11-30; its content is
confidential and stored outside the repository. Its sealed digest is
recorded in `heldout.py`.
