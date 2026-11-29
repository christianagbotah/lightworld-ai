# Ghana National Knowledge Engine — Candidate Source Registry (v0)

Status: **candidates for review — nothing on this list is ingested, approved or
served yet.** This registry records the official publishers the knowledge
engine intends to review for the Ghana National Knowledge Engine. Every entry
still requires the full source-review workflow (license/access verification,
permitted-uses determination, platform-admin approval) before any content is
ingested, indexed or cited. No commercially restricted dataset is permitted.
No authoritative Ghanaian information is fabricated: until verified sources are
approved, retrieval continues to serve only the labelled synthetic fixtures,
which are explicitly marked as fictional development data.

URLs below were checked against public web results on 2026-11-29
(verification recorded in CHECKPOINT.md). Re-verify at review time before
approval.

| Candidate publisher | Official site | Sector coverage | Review status |
| --- | --- | --- | --- |
| Ghana Statistical Service (GSS) | https://www.statsghana.gov.gh | Census, surveys, economic indicators | candidate — pending review |
| Bank of Ghana (BoG) | https://www.bog.gov.gh | Monetary policy, rates, FX, banking statistics | candidate — pending review |
| Ghana Revenue Authority (GRA) | https://gra.gov.gh | Tax administration, tax law guidance | candidate — pending review |
| Ministry of Finance (MoF) | https://www.mofep.gov.gh | Budget statements, public finance | candidate — pending review |
| Ghana Health Service (GHS) | https://ghs.gov.gh | Health services, public-health guidance | candidate — pending review |
| Parliament of Ghana | https://www.parliament.gh | Acts, bills, votes and proceedings | candidate — pending review |
| Ghana Education Service (GES) | https://ges.gov.gh | Education policy, administration | candidate — pending review |
| National Council for Curriculum & Assessment (NaCCA) | https://nacca.gov.gh | School curriculum, assessment | candidate — pending review |
| Ministry of Food and Agriculture (MoFA) | https://www.mofa.gov.gh | Agriculture, extension, agribusiness | candidate — pending review |
| Ghana Ports and Harbours Authority (GPHA) | https://www.ghanaports.gov.gh | Ports, trade logistics | candidate — pending review |
| GhanaNLP | https://ghananlp.org | Open-source Ghanaian-language corpora (parallel datasets) | candidate — pending review (license per-dataset) |

## Review workflow (per candidate)

1. **Access and license review** — determine what the publisher's terms permit
   (retrieval, training, or neither) and record the license reference. Acts of
   Parliament and government statistics typically carry open reuse terms;
   institutional sites may restrict; each must be checked individually. The
   fail-closed source contract in `src/lightworld_ai/source_policy.py` means
   the engine refuses anything without an explicit per-use grant.
2. **Permitted-uses determination** — separate `RETRIEVAL` from `TRAINING`
   rights; a source approved for retrieval is never automatically usable for
   training (and vice versa).
3. **Platform-admin approval** — the source is registered through the admin
   API and explicitly approved by platform personnel (audited).
4. **Ingestion** — documents are ingested through the versioned ingestion
   pipeline (`src/lightworld_ai/knowledge/ingestion.py`) with content hashes,
   provenance events, duplicate detection and quarantine of unverifiable
   content. Ingestion into a pending or denied source is refused.
5. **Freshness tracking** — every ingested version records `refreshed_at`;
   staleness is surfaced to admins and carried in citations.

## Non-goals / exclusions

- No scraping or bulk mirroring of any candidate site before approval.
- No ingestion of commercially restricted or subscription datasets.
- GhanaNLP corpora are listed for completeness: each dataset carries its own
  license (e.g. CC variants) and must be reviewed per-dataset before any
  training use; nothing has been downloaded or committed to this repository.
- This repository must not contain proprietary datasets, confidential customer
  records, private model weights or production credentials.
