# Ghanaian acquisition candidates — rights verification (DIRECTIVE 010 Task 2)

Status: RESEARCH + REGISTER DELIVERED; nothing ingested, nothing
approved. This is the move "beyond source registries and acquisition
interfaces": SPECIFIC documents and datasets, their EXACT usage rights
with primary evidence, and the fail-closed decisions that follow.

The machine-readable register lives in
`src/lightworld_ai/knowledge/acquisition_candidates.py`
(`CANDIDATES`, `validate_candidates()`, `register_summary()`); the tests
`tests/test_acquisition_candidates_d010.py` enforce the no-automatic-
approval contract in code.

## Method

1. Identify SPECIFIC official documents/datasets per required sector:
   education, agriculture, taxation, economics, business, public
   services, engineering and Ghanaian languages.
2. Retrieve the rights statement from the PRIMARY source (license page,
   terms of use, dataset card) - never from a third-party summary.
3. Record evidence URL + verbatim quote + retrieval date (2026-11-30).
4. Map to the explicit status vocabulary. `publicly accessible` NEVER
   maps to `authorized`.
5. Record a freshness fact per candidate so a later ingestion can be
   probed for staleness (e.g. VAT Act 1151 effective 2026-01-01).

## Findings by sector (retrieved 2026-11-30)

| Sector | Candidate | Publisher | Rights finding | Status |
|---|---|---|---|---|
| taxation | VAT Act 2013 (Act 870) | GhaLII | CC BY-NC 4.0 (terms-of-use) | noncommercial-only |
| taxation | VAT Act 2013 (Act 870) PDF | GRA | open access, no express license | blocked-pending-rights |
| education | National Pre-tertiary Curriculum Framework (2019) | NaCCA | open access, no express license | blocked-pending-rights |
| agriculture | Agriculture in Ghana (Facts & Figures) 2024 | MoFA SRID | open access, no express license | blocked-pending-rights |
| economics | CPI Bulletin (latest) | Ghana Statistical Service | open access, no express license | blocked-pending-rights |
| economics | Annual GDP 2013-2025 | Ghana Statistical Service | open access, no express license | blocked-pending-rights |
| business | Companies Act 2019 (Act 992) | GhaLII | CC BY-NC 4.0 (terms-of-use) | noncommercial-only |
| public-services | data.gov.gh datasets | Ghana Open Data Initiative | "Ghana Open Data License" page UNREACHABLE on retrieval date | blocked-pending-rights |
| language | ghananlpcommunity/ghana-corpus (Twi/Ewe/Ga/Dagbani + 15 more) | Ghana NLP Community | CC BY-NC 4.0 (dataset card) | noncommercial-only |
| engineering | Ghana Building Code GS 1201:2019 | Ghana Standards Authority | sold/licensed standard | requires-approval |

## Consequences (binding)

1. **Zero candidates are ingestable today.** The register's
   `ingestable_today` list is empty and the tests pin it. No fetch, no
   ingestion, no training on ANY candidate until its status changes
   through verified rights.
2. **CC BY-NC 4.0 findings (GhaLII, GhanaNLP)**: non-commercial
   evaluation/research with attribution is permitted; COMMERCIAL usage
   (including training for the commercial product) is REFUSED without
   written permission from the rights holder. This is recorded as
   machine-checkable state, not prose.
3. **Broken license page (data.gov.gh)**: the portal references a
   "Ghana Open Data License" but the page was unreachable on the
   retrieval date - terms unverifiable, therefore everything blocked.
4. **Freshness discipline**: Act 1151 (effective 2026-01-01) revises
   Act 870's VAT system; CPI is monthly; Facts & Figures is editioned.
   Any future ingestion stores reference dates and is probed for
   staleness (D009 freshness monitoring).
5. **Human review is mandatory for every candidate** - the validator
   refuses any register entry with `human_review_required=False`. There
   is no automatic approval path in the codebase.
6. **Obtaining approval**: the approval workflow binds an approval to an
   immutable content hash + source version (D009 corrections). A
   candidate moves to `authorized` ONLY when (a) the rights statement
   explicitly allows the intended use AND (b) a human reviewer records
   the decision; both are audited.

## What "obtain appropriate approval" means operationally

For each candidate the next step is concrete and external to this repo:
a written request to the publisher (NaCCA, MoFA, GSS, GSA, Ghana NLP,
GhaLII) stating the exact intended use, scope, retention and attribution,
and recording the reply as the rights evidence. The register is designed
so the reply can be attached to the candidate and, once it authorizes the
use, the candidate's status flips WITH evidence - not by declaration.
