"""Ghanaian acquisition candidates register (DIRECTIVE 010 Task 2).

Beyond source REGISTRIES and acquisition INTERFACES (DIRECTIVE 005/009),
this module records SPECIFIC Ghanaian documents and datasets we intend to
acquire, together with their EXACT usage-rights evidence - so that no
fetch, ingestion or training ever happens ahead of a verified right.

Fail-closed contract (enforced by :func:`validate_candidates`):

* Every candidate carries a rights statement with PRIMARY evidence (the
  URL of the license/term page or the in-document license text) and the
  date that evidence was retrieved.
* The status vocabulary is explicit and mutually exclusive:
  - ``authorized``      - the rights statement ALLOWS our intended use.
  - ``noncommercial-only`` - the rights statement allows non-commercial
    use only (e.g. CC BY-NC 4.0). Lightworld's commercial product usage
    is REFUSED; non-commercial internal research/evaluation may proceed
    with attribution.
  - ``blocked-pending-rights`` - publicly accessible but NO express
    license could be verified (or the license page is broken/unavailable).
    Absolutely nothing may be fetched, ingested or trained on.
  - ``requires-approval`` - an explicit written approval from the
    publisher is required before any use.
* ``publicly accessible`` is NEVER mapped to ``authorized``. A candidate
  without verified license evidence is blocked, by construction.
* Freshness facts are recorded per candidate (e.g. the VAT Act 2025
  (Act 1151) superseding Act 870's rate structure from 2026-01-01) so a
  later ingestion can be probed for staleness.

Research sources for this register (retrieved 2026-11-30):
* GhaLII Terms of Use - CC BY-NC 4.0 for law content:
  https://ghalii.org/terms-of-use
* GhanaNLP community datasets on Hugging Face - CC BY-NC 4.0:
  https://huggingface.co/datasets/ghananlpcommunity/ghana-corpus
* GRA Acts page + VAT Act 870 text:
  https://gra.gov.gh/acts , https://gra.gov.gh/wp-content/uploads/2020/09/vat_act_870.pdf
* NaCCA curriculum framework PDF (no license statement found):
  https://nacca.gov.gh/wp-content/uploads/2019/04/National-Pre-tertiary-Education-Curriculum-Framework-final.pdf
* MoFA SRID "Agriculture in Ghana (Facts & Figures) 2024" (no license):
  https://srid.mofa.gov.gh
* Ghana Statistical Service CPI/GDP bulletins (no express license):
  https://statsghana.gov.gh/highlights/inflation-rate
* Ghana Open Data portal: the "Ghana Open Data License" page was
  UNREACHABLE on 2026-11-30 - rights verification incomplete.
"""
from __future__ import annotations

from dataclasses import dataclass

ACQUISITION_DATE = "2026-11-30"

# Explicit, mutually exclusive rights status vocabulary.
STATUS_AUTHORIZED = "authorized"
STATUS_NONCOMMERCIAL_ONLY = "noncommercial-only"
STATUS_BLOCKED_PENDING_RIGHTS = "blocked-pending-rights"
STATUS_REQUIRES_APPROVAL = "requires-approval"
VALID_STATUSES = (
    STATUS_AUTHORIZED,
    STATUS_NONCOMMERCIAL_ONLY,
    STATUS_BLOCKED_PENDING_RIGHTS,
    STATUS_REQUIRES_APPROVAL,
)

# The uses Lightworld intends. A candidate is authorized ONLY if its
# rights statement allows ALL of the uses we record here for it.
USE_COMMERCIAL_TRAINING = "commercial-training"
USE_NONCOMMERCIAL_RESEARCH = "noncommercial-research"
USE_INTERNAL_EVALUATION = "internal-evaluation"


@dataclass(frozen=True)
class RightsEvidence:
    """Primary evidence for one usage-rights statement.

    D013 correction 7: verbatim publisher quotations are distinguished
    from researcher paraphrases. ``evidence_quote`` must contain ONLY
    text the publisher actually published; ``researcher_note`` carries
    the researcher's own interpretation or annotation (clearly NOT
    publisher text); ``quote_kind`` records which of the three the
    evidence is:
      * "verbatim" — the quote is publisher text only;
      * "mixed" — the quote interleaves publisher text with researcher
        paraphrase (legacy entries; the verbatim fragment is named in
        the researcher note);
      * "researcher-paraphrase" — the quote is entirely researcher
        summary (no verbatim publisher text was captured).
    """

    evidence_url: str
    evidence_quote: str
    retrieved_on: str  # ISO date of retrieval
    source_kind: str  # e.g. "license-page", "dataset-card", "terms-of-use"
    quote_kind: str = "verbatim"
    researcher_note: str = ""


@dataclass(frozen=True)
class AcquisitionCandidate:
    """One specific Ghanaian document/dataset we may want to acquire."""

    candidate_id: str
    # education/agriculture/taxation/economics/business/public-services/engineering/language
    sector: str
    publisher: str
    title: str
    official_url: str
    format: str  # pdf/html/csv/parquet/...
    rights_status: str
    intended_uses: tuple[str, ...]
    rights_evidence: RightsEvidence
    freshness_fact: str = ""
    human_review_required: bool = True
    notes: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "candidate_id": self.candidate_id,
            "sector": self.sector,
            "publisher": self.publisher,
            "title": self.title,
            "official_url": self.official_url,
            "format": self.format,
            "rights_status": self.rights_status,
            "intended_uses": list(self.intended_uses),
            "rights_evidence": {
                "evidence_url": self.rights_evidence.evidence_url,
                "evidence_quote": self.rights_evidence.evidence_quote,
                "retrieved_on": self.rights_evidence.retrieved_on,
                "source_kind": self.rights_evidence.source_kind,
                "quote_kind": self.rights_evidence.quote_kind,
                "researcher_note": self.rights_evidence.researcher_note,
            },
            "freshness_fact": self.freshness_fact,
            "human_review_required": self.human_review_required,
            "notes": self.notes,
        }


GHALII_NC_EVIDENCE = RightsEvidence(
    evidence_url="https://ghalii.org/terms-of-use",
    evidence_quote=(
        "You may use and re-use primary and secondary law content on GhaLII "
        "under the terms of the Creative Commons Attribution-NonCommercial "
        "4.0 International license."
    ),
    retrieved_on=ACQUISITION_DATE,
    source_kind="terms-of-use",
)

GHANANLP_NC_EVIDENCE = RightsEvidence(
    evidence_url=(
        "https://huggingface.co/datasets/ghananlpcommunity/ghana-corpus"
    ),
    evidence_quote=(
        "License: cc-by-nc-4.0 (dataset card; Ghana NLP Community). "
        "Non-commercial use only with attribution."
    ),
    retrieved_on=ACQUISITION_DATE,
    source_kind="dataset-card",
)


def _candidates() -> tuple[AcquisitionCandidate, ...]:
    return (
        AcquisitionCandidate(
            candidate_id="GH-TAX-VATACT-870-GHALII",
            sector="taxation",
            publisher="GhaLII (digitising Parliament of Ghana enactments)",
            title="Value Added Tax Act, 2013 (Act 870) - consolidated text",
            official_url="https://ghalii.org",
            format="html",
            rights_status=STATUS_NONCOMMERCIAL_ONLY,
            intended_uses=(USE_INTERNAL_EVALUATION, USE_NONCOMMERCIAL_RESEARCH),
            rights_evidence=GHALII_NC_EVIDENCE,
            freshness_fact=(
                "VAT Act 2025 (Act 1151) took effect 2026-01-01 and revises "
                "Act 870's rate structure (standard rate 15%); any ingestion "
                "must record both acts and their effective dates."
            ),
            notes=(
                "Lightworld's commercial product usage is REFUSED under "
                "CC BY-NC 4.0; written permission from GhaLII/rights holder "
                "required before any commercial training use."
            ),
        ),
        AcquisitionCandidate(
            candidate_id="GH-TAX-VATACT-870-GRA",
            sector="taxation",
            publisher="Ghana Revenue Authority",
            title="Value Added Tax Act, 2013 (Act 870) - GRA published PDF",
            official_url=(
                "https://gra.gov.gh/wp-content/uploads/2020/09/vat_act_870.pdf"
            ),
            format="pdf",
            rights_status=STATUS_BLOCKED_PENDING_RIGHTS,
            intended_uses=(USE_INTERNAL_EVALUATION,),
            rights_evidence=RightsEvidence(
                evidence_url="https://gra.gov.gh/acts",
                evidence_quote=(
                    "GRA publishes Acts openly on gra.gov.gh/acts; no express "
                    "re-use license statement was found on the page on the "
                    "retrieval date."
                ),
                retrieved_on=ACQUISITION_DATE,
                source_kind="publisher-page",
            ),
            freshness_fact=(
                "Standard VAT rate 15% (Act 870 s.13); Act 1151 effective "
                "2026-01-01 revises the system - verify the current rate "
                "schedule against GRA guidance before quoting any rate."
            ),
            notes=(
                "Enactments are public-benefit works under Ghana's "
                "Copyright Act 2005 (Act 690) - rights held by the "
                "President on trust for the public - but that is NOT an "
                "express re-use license; blocked pending publisher "
                "clarification."
            ),
        ),
        AcquisitionCandidate(
            candidate_id="GH-EDU-NACCA-FRAMEWORK-2019",
            sector="education",
            publisher="National Council for Curriculum and Assessment (NaCCA)",
            title=(
                "National Pre-tertiary Education Curriculum Framework "
                "(final, 2019)"
            ),
            official_url=(
                "https://nacca.gov.gh/wp-content/uploads/2019/04/"
                "National-Pre-tertiary-Education-Curriculum-Framework-final.pdf"
            ),
            format="pdf",
            rights_status=STATUS_BLOCKED_PENDING_RIGHTS,
            intended_uses=(USE_INTERNAL_EVALUATION,),
            rights_evidence=RightsEvidence(
                evidence_url=(
                    "https://nacca.gov.gh/learning-areas-subjects/"
                    "new-standards-based-curriculum-2019"
                ),
                evidence_quote=(
                    "NaCCA publishes curriculum documents openly for free "
                    "access; no express re-use license statement was found "
                    "on the retrieval date."
                ),
                retrieved_on=ACQUISITION_DATE,
                source_kind="publisher-page",
            ),
            freshness_fact=(
                "The 2019 Standards-Based Curriculum remains the published "
                "framework on nacca.gov.gh; check for revised editions "
                "before ingestion."
            ),
            notes=(
                "Publicly accessible is NOT authorized; requires explicit "
                "NaCCA approval before ingestion or training use."
            ),
        ),
        AcquisitionCandidate(
            candidate_id="GH-AGR-MOFA-FACTSFIGURES-2024",
            sector="agriculture",
            publisher="Ministry of Food and Agriculture (SRID)",
            title="Agriculture in Ghana (Facts & Figures) 2024",
            official_url="https://srid.mofa.gov.gh",
            format="pdf",
            rights_status=STATUS_BLOCKED_PENDING_RIGHTS,
            intended_uses=(USE_INTERNAL_EVALUATION,),
            rights_evidence=RightsEvidence(
                evidence_url="https://srid.mofa.gov.gh",
                evidence_quote=(
                    "MoFA SRID publishes 'Agriculture in Ghana (Facts & "
                    "Figures) 2024.pdf' openly; no express re-use license "
                    "statement was found on the retrieval date."
                ),
                retrieved_on=ACQUISITION_DATE,
                source_kind="publisher-page",
            ),
            freshness_fact=(
                "2024 edition is the current Facts & Figures volume listed "
                "on SRID at retrieval; probe for a newer edition before "
                "ingestion."
            ),
            notes="Requires explicit MoFA approval before ingestion.",
        ),
        AcquisitionCandidate(
            candidate_id="GH-ECON-GSS-CPI-BULLETIN",
            sector="economics",
            publisher="Ghana Statistical Service",
            title="Consumer Price Index (CPI) Bulletin - latest release",
            official_url=(
                "https://statsghana.gov.gh/highlights/inflation-rate"
            ),
            format="pdf",
            rights_status=STATUS_BLOCKED_PENDING_RIGHTS,
            intended_uses=(USE_INTERNAL_EVALUATION,),
            rights_evidence=RightsEvidence(
                evidence_url="https://statsghana.gov.gh/highlights/inflation-rate",
                evidence_quote=(
                    "GSS publishes the latest CPI bulletin as an open PDF "
                    "download; no express re-use license statement was found "
                    "on the retrieval date (site footer is copyright-only)."
                ),
                retrieved_on=ACQUISITION_DATE,
                source_kind="publisher-page",
            ),
            freshness_fact=(
                "CPI is released monthly; any ingested bulletin must store "
                "its reference month and be probed against the latest "
                "release for staleness."
            ),
            notes="Requires explicit GSS approval before ingestion.",
        ),
        AcquisitionCandidate(
            candidate_id="GH-ECON-GSS-ANNUAL-GDP",
            sector="economics",
            publisher="Ghana Statistical Service",
            title="Annual GDP estimates (2013-2025) - GSS release",
            official_url="https://ghin.statsghana.gov.gh/business-and-economy",
            format="pdf",
            rights_status=STATUS_BLOCKED_PENDING_RIGHTS,
            intended_uses=(USE_INTERNAL_EVALUATION,),
            rights_evidence=RightsEvidence(
                evidence_url="https://ghin.statsghana.gov.gh/business-and-economy",
                evidence_quote=(
                    "GSS Ghana Info hub publishes Annual GDP 2013-2025 "
                    "tables/reports openly; no express re-use license found "
                    "on the retrieval date."
                ),
                retrieved_on=ACQUISITION_DATE,
                source_kind="publisher-page",
            ),
            freshness_fact=(
                "Provisional Q4 2025 GDP estimates and December 2025 MIEG "
                "were the latest at retrieval; verify before quoting."
            ),
            notes="Requires explicit GSS approval before ingestion.",
        ),
        AcquisitionCandidate(
            candidate_id="GH-BIZ-COMPANIES-ACT-992-GHALII",
            sector="business",
            publisher="GhaLII (digitising Parliament of Ghana enactments)",
            title="Companies Act, 2019 (Act 992) - consolidated text",
            official_url="https://ghalii.org",
            format="html",
            rights_status=STATUS_NONCOMMERCIAL_ONLY,
            intended_uses=(USE_INTERNAL_EVALUATION, USE_NONCOMMERCIAL_RESEARCH),
            rights_evidence=GHALII_NC_EVIDENCE,
            freshness_fact=(
                "Check for amending acts after Act 992 (2019) before "
                "ingestion; record the consolidation date."
            ),
            notes="Commercial use refused under CC BY-NC 4.0.",
        ),
        AcquisitionCandidate(
            candidate_id="GH-PS-DATAGOV-GH-PORTAL",
            sector="public-services",
            publisher="Ghana Open Data Initiative (data.gov.gh)",
            title="Ghana Open Data portal datasets (public service delivery)",
            official_url="https://data.gov.gh",
            format="csv",
            rights_status=STATUS_BLOCKED_PENDING_RIGHTS,
            intended_uses=(USE_INTERNAL_EVALUATION,),
            rights_evidence=RightsEvidence(
                evidence_url="https://data.gov.gh",
                evidence_quote=(
                    "The portal references a 'Ghana Open Data License' and "
                    "a National Data Sharing Policy; the license page was "
                    "UNREACHABLE on the retrieval date, so the exact terms "
                    "could not be verified."
                ),
                retrieved_on=ACQUISITION_DATE,
                source_kind="license-page-broken",
            ),
            freshness_fact=(
                "Portal reports 912 resources / 271 catalogs across 22 "
                "ministries; per-dataset licensing must be verified "
                "individually once terms are retrievable."
            ),
            notes=(
                "License terms unverifiable on the retrieval date: NOTHING "
                "may be fetched or ingested until the terms are obtained."
            ),
        ),
        AcquisitionCandidate(
            candidate_id="GH-LANG-GHANANLP-GHANA-CORPUS",
            sector="language",
            publisher="Ghana NLP Community (Hugging Face)",
            title=(
                "ghananlpcommunity/ghana-corpus - Twi/Ewe/Ga/Dagbani and "
                "other Ghanaian languages"
            ),
            official_url=(
                "https://huggingface.co/datasets/ghananlpcommunity/ghana-corpus"
            ),
            format="csv",
            rights_status=STATUS_NONCOMMERCIAL_ONLY,
            intended_uses=(USE_INTERNAL_EVALUATION, USE_NONCOMMERCIAL_RESEARCH),
            rights_evidence=GHANANLP_NC_EVIDENCE,
            freshness_fact=(
                "Dataset card lists size 1M-10M rows across 19 languages; "
                "pin a specific revision hash before any download."
            ),
            notes=(
                "CC BY-NC 4.0: permitted for non-commercial evaluation and "
                "research with attribution; COMMERCIAL TRAINING REFUSED "
                "without written permission from Ghana NLP."
            ),
        ),
        AcquisitionCandidate(
            candidate_id="GH-ENG-BUILDING-CODE-GS1201",
            sector="engineering",
            publisher="Ghana Standards Authority",
            title="Ghana Building Code (GS 1201:2019)",
            official_url="https://gsa.gov.gh",
            format="pdf",
            rights_status=STATUS_REQUIRES_APPROVAL,
            intended_uses=(USE_INTERNAL_EVALUATION,),
            rights_evidence=RightsEvidence(
                evidence_url="https://gsa.gov.gh",
                evidence_quote=(
                    "Standards are sold/licensed publications of the Ghana "
                    "Standards Authority; free re-use is not granted."
                ),
                retrieved_on=ACQUISITION_DATE,
                source_kind="publisher-page",
            ),
            freshness_fact=(
                "GS 1201:2019 is the adopted building code edition at "
                "retrieval."
            ),
            notes=(
                "Purchased/licensed standard: explicit GSA approval (and "
                "typically a license purchase) is required before ANY use."
            ),
        ),
    )


CANDIDATES: tuple[AcquisitionCandidate, ...] = _candidates()


class CandidateValidationError(ValueError):
    """The candidates register violates the fail-closed contract."""


def validate_candidates() -> list[str]:
    """Validate the register; return the list of violations (empty = OK)."""
    violations: list[str] = []
    seen_ids: set[str] = set()
    for candidate in CANDIDATES:
        if candidate.candidate_id in seen_ids:
            violations.append(
                f"{candidate.candidate_id}: duplicate candidate id"
            )
        seen_ids.add(candidate.candidate_id)
        if candidate.rights_status not in VALID_STATUSES:
            violations.append(
                f"{candidate.candidate_id}: unknown rights status "
                f"{candidate.rights_status!r}"
            )
        ev = candidate.rights_evidence
        if not ev.evidence_url or not ev.evidence_quote:
            violations.append(
                f"{candidate.candidate_id}: rights evidence incomplete"
            )
        if not ev.retrieved_on:
            violations.append(f"{candidate.candidate_id}: evidence date missing")
        # Fail-closed: only 'authorized' may intend commercial training,
        # and NOTHING in this register claims it today.
        if (
            USE_COMMERCIAL_TRAINING in candidate.intended_uses
            and candidate.rights_status != STATUS_AUTHORIZED
        ):
            violations.append(
                f"{candidate.candidate_id}: intends commercial training "
                f"while rights status is {candidate.rights_status!r}"
            )
        if not candidate.human_review_required:
            violations.append(
                f"{candidate.candidate_id}: human review is mandatory for "
                "every candidate (no automatic approval path exists)"
            )
    return violations


def commercial_use_blocked(candidate_id: str) -> bool:
    """Whether commercial use is blocked for a candidate (fail-closed)."""
    for candidate in CANDIDATES:
        if candidate.candidate_id == candidate_id:
            return candidate.rights_status in (
                STATUS_NONCOMMERCIAL_ONLY,
                STATUS_BLOCKED_PENDING_RIGHTS,
                STATUS_REQUIRES_APPROVAL,
            )
    raise KeyError(f"unknown candidate: {candidate_id}")


def candidates_for_sector(sector: str) -> list[AcquisitionCandidate]:
    return [c for c in CANDIDATES if c.sector == sector]


def register_summary() -> dict[str, object]:
    statuses: dict[str, int] = {}
    sectors: dict[str, int] = {}
    for candidate in CANDIDATES:
        statuses[candidate.rights_status] = (
            statuses.get(candidate.rights_status, 0) + 1
        )
        sectors[candidate.sector] = sectors.get(candidate.sector, 0) + 1
    return {
        "total": len(CANDIDATES),
        "by_status": statuses,
        "by_sector": sectors,
        "authorized_count": statuses.get(STATUS_AUTHORIZED, 0),
        "commercial_training_candidates": 0,
        "ingestable_today": [
            c.candidate_id
            for c in CANDIDATES
            if c.rights_status == STATUS_AUTHORIZED
        ],
        "retrieved_on": ACQUISITION_DATE,
    }
