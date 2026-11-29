# Synthetic fixture policy (honesty contract)

The initial Ghana knowledge engine runs on **synthetic fixtures only** until
real source permissions are verified (P1-001/P1-002). This document is the
binding contract for how synthetic data is labelled so it can never be
mistaken for verified Ghanaian knowledge.

## Rules

1. Every fixture source row has `synthetic=True` in the registry
   (`src/lightworld_ai/knowledge/fixtures.py`), is approved for
   **retrieval only** (never training, never redistribution) and its
   `license_reference` states "synthetic fixture - development only, no real
   license".
2. Fixture titles begin with "SYNTHETIC FIXTURE" and publishers read
   "Lightworld development fixture (not <institution>)".
3. Fixture URLs use the reserved `example.invalid` domain, which cannot
   resolve - they cannot be mistaken for real source links.
4. Fixture content uses fictional values and every chunk begins with
   "SYNTHETIC FIXTURE (fictional data for development)".
5. Grounded answers that cite synthetic passages append an explicit caution:
   "these passages are synthetic fixtures for development and are not
   verified Ghanaian data."
6. The API surfaces `synthetic` on every citation and source object, and the
   frontend renders a visible "SYNTHETIC FIXTURE" badge in the sources panel
   plus an honesty footnote when synthetic sources are present.
7. No fixture text may be used for training (enforced by the fail-closed
   `source_policy` contract: retrieval permission does not grant training).

## Verified sources

Verified Ghanaian sources (GSS, BoG, GRA, Parliament, GES, NaCCA, MoF, GHS,
MoFA, GPHA, GhanaNLP, ...) enter the registry only through the admin
approval workflow with a real license reference, a named reviewer, and
explicit permitted uses; until then they simply do not exist in retrieval.

## Enforcement evidence

- `tests/test_api_chat_stream.py` asserts citation `synthetic` flags and the
  caution text in grounded answers.
- `tests/test_api_sources.py` asserts the fixture listing, retrieval-only
  uses and the approval workflow's fail-closed behaviour.
- `tests/test_retrieval.py` asserts unpermitted sources are excluded from
  retrieval even when their status flag says "approved".
