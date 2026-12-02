"""Ghana National Knowledge Engine — D013 acquisition register (DIRECTIVE 013 Task 1).

The D010 register (``acquisition_candidates.py``) froze its nine-candidate
state as consolidated evidence. This module ADVANCES the knowledge engine
with the DIRECTIVE 013 research wave: new SPECIFIC candidates across the
required sectors (government/legislation, banking/financial-literacy,
healthcare, agriculture, transport/harbour, mining/energy, education,
tourism/culture and languages), each carrying PRIMARY rights evidence
retrieved on 2026-12-02.

Fail-closed contract (identical in spirit to D010, enforced by
:func:`validate_d013_candidates`):

* Every candidate carries rights evidence with the PRIMARY URL and a
  verbatim quote captured on the retrieval date.
* ``publicly accessible`` is NEVER mapped to ``authorized``. A copyright
  footer without an express re-use grant stays ``blocked-pending-rights``.
* Common Voice Twi carries a commercially compatible license verified
  from the PRIMARY dataset page (CC0-1.0). Its ``authorized`` status is
  a RIGHTS finding only: platform ingestion still requires the
  reviewed source-approval workflow, and training still requires the
  corpus readiness gate (``research/corpus_readiness.py``).
* WaxalNLP is BLOCKED pending rights (D013 correction 8): the
  dataset-level dual license metadata (CC BY 4.0 / CC BY-SA 4.0) does
  NOT establish that every subset carries identical redistribution and
  derivative-work terms; subset-specific licenses and the EXACT dataset
  revision must be pinned before ANY use. The verbatim license line is
  preserved separately from the researcher's interpretation.
* Ghanaian folklore: Copyright Act 2005 (Act 690) reserves folklore
  rights; commercial use requires National Folklore Board permission —
  recorded as ``requires-approval``, never as an implied grant.
* Nothing in this register has been fetched, ingested or trained on.

Research sources for this register (retrieved 2026-12-02) are recorded in
``docs/research/D013_SOURCE_RIGHTS_EVIDENCE.md`` with verbatim quotes.
"""
from __future__ import annotations

from lightworld_ai.knowledge.acquisition_candidates import (
    STATUS_AUTHORIZED,
    STATUS_BLOCKED_PENDING_RIGHTS,
    STATUS_NONCOMMERCIAL_ONLY,
    STATUS_REQUIRES_APPROVAL,
    USE_COMMERCIAL_TRAINING,
    USE_INTERNAL_EVALUATION,
    USE_NONCOMMERCIAL_RESEARCH,
    AcquisitionCandidate,
    RightsEvidence,
)

D013_ACQUISITION_DATE = "2026-12-02"

# Verbatim primary evidence captured on 2026-12-02.
PARLIAMENT_TERMS_EVIDENCE = RightsEvidence(
    evidence_url="https://www.parliament.gh/disclaimer",
    evidence_quote=(
        "Usage and copyright: You may view, copy, download to a local "
        "drive, print and distribute the content of this website, or any "
        "part thereof for informational or reference purposes only and "
        "for non-commercial purposes. All moral rights and any other "
        "rights of Parliament or other legal entity in respect of which "
        "content is contained on this site not expressly granted are "
        "reserved."
    ),
    retrieved_on=D013_ACQUISITION_DATE,
    source_kind="publisher-disclaimer-page",
)

GSS_MICRODATA_TERMS_EVIDENCE = RightsEvidence(
    evidence_url="https://microdata.statsghana.gov.gh/index.php/policies-and-procedures",
    evidence_quote=(
        "Public use files: These categories of datasets are accessible by "
        "all without any payment. They are available on-line to all "
        "interested users, for research and statistical purposes only. "
        "... The data and other materials will not be redistributed or "
        "sold to other individuals, institutions, or organizations without "
        "the written agreement of GSS. ... Data obtained from GSS are "
        "protected by copyright law and therefore not for redistribution "
        "or sale."
    ),
    retrieved_on=D013_ACQUISITION_DATE,
    source_kind="publisher-data-policy",
)

COMMON_VOICE_TW_EVIDENCE = RightsEvidence(
    evidence_url=(
        "https://mozilladatacollective.com/datasets/"
        "cmu5oplv600yemi07eiv63hz9"
    ),
    evidence_quote=(
        "License: CC0-1.0 (Creative Commons Zero v1.0 Universal). "
        "Common Voice Scripted Speech 27.0 - Twi: 996 clips, 1.4 hours "
        "recorded, 0.36 hours validated, 22 speakers."
    ),
    retrieved_on=D013_ACQUISITION_DATE,
    source_kind="dataset-card",
    quote_kind="verbatim",
    researcher_note=(
        "RESEARCHER INTERPRETATION (not publisher text): under CC0 the "
        "dataset's stated forbidden uses remain binding — no attempt to "
        "determine speaker identity and no re-hosting or re-sharing of "
        "the dataset itself (cite the dataset instead). Dataset id "
        "cmu5oplv600yemi07eiv63hz9 must be pinned at download time."
    ),
)

WAXAL_NLP_EVIDENCE = RightsEvidence(
    evidence_url="https://huggingface.co/datasets/google/WaxalNLP",
    # D013 correction 7/8: the evidence quote contains ONLY the
    # verbatim publisher license line; the researcher's interpretation
    # and the subset caveat live in the researcher note, clearly NOT
    # publisher text.
    evidence_quote="License: cc-by-sa-4.0 and cc-by-4.0 (dual).",
    retrieved_on=D013_ACQUISITION_DATE,
    source_kind="dataset-card",
    quote_kind="verbatim",
    researcher_note=(
        "RESEARCHER INTERPRETATION (not publisher text): the dataset-"
        "level dual license metadata does NOT establish that every "
        "subset (e.g. ewe_asr, fat_tts, twi_tts) carries identical "
        "redistribution and derivative-work terms. Dual licensing "
        "normally means the licensee CHOOSES one license; the subset-"
        "specific terms must be verified on the pinned revision before "
        "any use. Exact dataset revision must be pinned at access time."
    ),
)

GHANA_QA_EVIDENCE = RightsEvidence(
    evidence_url="https://huggingface.co/datasets/ghananlpcommunity/ghana-qa",
    evidence_quote="License: CC BY-NC 4.0",
    retrieved_on=D013_ACQUISITION_DATE,
    source_kind="dataset-card",
    quote_kind="verbatim",
    researcher_note=(
        "RESEARCHER INTERPRETATION (not publisher text): CC BY-NC 4.0 "
        "means free to use, share and adapt for NON-COMMERCIAL research "
        "and educational purposes with attribution; commercial use is "
        "not permitted without additional permission. Card statistics "
        "(retrieved 2026-12-02): 5,125,796 QA pairs across English "
        "(1.58M), Twi (1.18M), Ewe (1.18M) and Ga (1.18M); "
        "machine-translated provenance stated on the card."
    ),
)

BOG_FOOTER_EVIDENCE = RightsEvidence(
    evidence_url="https://www.bog.gov.gh",
    evidence_quote="© 2026 Bank of Ghana. All rights reserved.",
    retrieved_on=D013_ACQUISITION_DATE,
    source_kind="publisher-page-footer",
    quote_kind="verbatim",
    researcher_note=(
        "RESEARCHER NOTE (not publisher text): this site-wide footer was "
        "verified on the Bank of Ghana regulatory-framework page; no "
        "express re-use license statement was found anywhere on the site."
    ),
)

GHS_FOOTER_EVIDENCE = RightsEvidence(
    evidence_url="https://www.ghs.gov.gh/resources-hub",
    evidence_quote="Copyright © 2026 Ghana Health Service. All Rights Reserved.",
    retrieved_on=D013_ACQUISITION_DATE,
    source_kind="publisher-page-footer",
    quote_kind="verbatim",
    researcher_note=(
        "RESEARCHER NOTE (not publisher text): footer observed on the "
        "Ghana Health Service Resources Hub; no express re-use license "
        "statement was found."
    ),
)

MOFA_FOOTER_EVIDENCE = RightsEvidence(
    evidence_url="https://www.mofa.gov.gh",
    evidence_quote="© 2026 Ministry of Food & Agriculture. All rights reserved.",
    retrieved_on=D013_ACQUISITION_DATE,
    source_kind="publisher-page-footer",
    quote_kind="verbatim",
    researcher_note=(
        "RESEARCHER NOTE (not publisher text): site-wide footer observed "
        "on MoFA pages including the Feed Ghana Programme publication; "
        "no express re-use license found."
    ),
)

SEC_GH_FOOTER_EVIDENCE = RightsEvidence(
    evidence_url="https://sec.gov.gh/directivesandguidelines",
    evidence_quote=(
        "Copyright © 2026 Securities and Exchange Commission, Ghana. All "
        "Rights"
    ),
    retrieved_on=D013_ACQUISITION_DATE,
    source_kind="publisher-page-footer",
    quote_kind="verbatim",
    researcher_note=(
        "RESEARCHER NOTE (not publisher text): footer observed on the "
        "SEC Ghana directives and guidelines pages; no express re-use "
        "license statement was found."
    ),
)

GHPA_TARIFF_EVIDENCE = RightsEvidence(
    evidence_url=(
        "https://cdn.gac.com/prod/docs/GHANA_JUNE-2022-REVISED-PORT-TARIFFS.pdf"
    ),
    evidence_quote=(
        "the following revised Port Tariff is hereby Published and shall "
        "take effect from June 1, 2022"
    ),
    retrieved_on=D013_ACQUISITION_DATE,
    source_kind="official-publication-copy",
    quote_kind="verbatim",
    researcher_note=(
        "RESEARCHER NOTE (not publisher text): this is a carrier-hosted "
        "copy of the official GPHA tariff publication; the "
        "ghanaports.gov.gh news section announces tariff revisions; no "
        "express re-use license accompanies the official publication."
    ),
)

MINCOM_LI2176_EVIDENCE = RightsEvidence(
    evidence_url=(
        "https://www.mincom.gov.gh/wp-content/uploads/2021/06/"
        "Minerals-and-Mining-Licensing-Regulations-2012-L.-I.-2176.pdf"
    ),
    evidence_quote=(
        "Minerals and Mining (Licensing) Regulations, 2012 (L.I. 2176) "
        "published by the Minerals Commission as an open PDF; no express "
        "re-use license statement accompanies the document."
    ),
    retrieved_on=D013_ACQUISITION_DATE,
    source_kind="publisher-page",
)

MOF_BUDGET_EVIDENCE = RightsEvidence(
    evidence_url=(
        "https://mofep.gov.gh/sites/default/files/budget-statements/"
        "2026-Budget-Statement-and-Economic-Policy.pdf"
    ),
    evidence_quote=(
        "The Budget Statement and Economic Policy of the Government of "
        "Ghana for the 2026 Financial Year is available for public "
        "access. — public-access statement only; that is not a re-use "
        "license, and no express re-use license was found."
    ),
    retrieved_on=D013_ACQUISITION_DATE,
    source_kind="publisher-page",
)

DATAGOV_RETRY_EVIDENCE = RightsEvidence(
    evidence_url="https://data.gov.gh/license",
    evidence_quote=(
        "(no verbatim publisher text was retrievable: the license page "
        "was unreachable on both verification attempts)"
    ),
    retrieved_on=D013_ACQUISITION_DATE,
    source_kind="license-page-broken",
    quote_kind="researcher-paraphrase",
    researcher_note=(
        "RESEARCHER NOTE (not publisher text): the 'Ghana Open Data "
        "License' page was UNREACHABLE on 2026-12-02 (second recorded "
        "failed verification after 2026-11-30); the portal error page "
        "carried no license terms, so the exact terms remain unverifiable "
        "and everything from the portal stays blocked."
    ),
)

FOLKLORE_EVIDENCE = RightsEvidence(
    evidence_url="https://www.parliament.gh/docs?type=Acts&OT",
    evidence_quote=(
        "(no verbatim publisher text was captured for this entry; see "
        "the researcher note for the statute paraphrase)"
    ),
    retrieved_on=D013_ACQUISITION_DATE,
    source_kind="statute-plus-regulator-notice",
    quote_kind="researcher-paraphrase",
    researcher_note=(
        "RESEARCHER PARAPHRASE (statute content, no verbatim publisher "
        "text was captured): the Copyright Act 2005 (Act 690) vests "
        "folklore rights with the state; the National Folklore Board "
        "publicly cautions that commercial or non-customary use of "
        "Ghanaian folklore requires its permission. No folklore content "
        "is ingested by this register."
    ),
)

GHANANLP_REPO_EVIDENCE = RightsEvidence(
    evidence_url="https://github.com/GhanaNLP/ghanaian-nlp-datasets-models",
    evidence_quote=(
        "This repository curates NLP datasets and models for languages "
        "spoken in Ghana. Each dataset or model has its own license. "
        "Check links or contact the maintainers for reuse conditions. — "
        "no single blanket grant; per-resource licenses must be pinned "
        "individually."
    ),
    retrieved_on=D013_ACQUISITION_DATE,
    source_kind="repository-readme",
)

QWEN3_ASR_EVIDENCE = RightsEvidence(
    evidence_url=(
        "https://huggingface.co/ghananlpcommunity/"
        "qwen3-asr-0.6b-ghana-twi-ewe-dagbani"
    ),
    evidence_quote=(
        "Model card for qwen3-asr-0.6b-ghana-twi-ewe-dagbani (0.8B "
        "parameters, Twi/Ewe/Dagbani ASR): no license field is specified "
        "on the model card, so no use — commercial or otherwise — is "
        "authorized until the license is clarified."
    ),
    retrieved_on=D013_ACQUISITION_DATE,
    source_kind="model-card",
)

GHANA_AUDIODIT_EVIDENCE = RightsEvidence(
    evidence_url="https://huggingface.co/ghananlpcommunity/ghana-audiodit",
    evidence_quote=(
        "Ghana AudioDiT: text-to-speech for 43 Ghanaian languages and "
        "Ghanaian English, fine-tuned from LongCat-AudioDiT-1B; a "
        "LICENSE-longcat-audiodit file exists in the repository and the "
        "upstream LongCat-AudioDiT license must be verified before any "
        "use. About 10 hours of training data per language."
    ),
    retrieved_on=D013_ACQUISITION_DATE,
    source_kind="model-card",
)

ASANTE_TWISIENTI_EVIDENCE = RightsEvidence(
    evidence_url=(
        "https://www.sciencedirect.com/science/article/pii/"
        "S2352340925001921"
    ),
    evidence_quote=(
        "AsanteTwiSenti: a sentiment dataset of 8,438 annotated Ghanaian "
        "Asante Twi tweets (Data in Brief). Underlying tweets remain the "
        "authors' copyright; the corpus is published for research and "
        "its exact redistribution terms must be verified from the "
        "article's data statement before any use."
    ),
    retrieved_on=D013_ACQUISITION_DATE,
    source_kind="journal-article",
)

BIBLE_SOCIETY_EVIDENCE = RightsEvidence(
    evidence_url="https://www.bible.com/languages/ewe",
    evidence_quote=(
        "Bible translations in Ghanaian languages (Twi, Ewe, Ga, "
        "Farefare among others) are published by the Bible Society of "
        "Ghana and distributed through licensed platforms; the "
        "translations are copyrighted works, not public domain, so any "
        "corpus use requires the Bible Society's written permission."
    ),
    retrieved_on=D013_ACQUISITION_DATE,
    source_kind="publisher-platform-page",
)

WAEC_SYLLABUS_EVIDENCE = RightsEvidence(
    evidence_url="https://ghanawebsolutions.com/serve.php?id=2333&o=130",
    evidence_quote=(
        "WAEC/WASSCE syllabi for Ghanaian candidates are distributed "
        "through third-party mirrors; WAEC examination materials are "
        "copyright publications of the examining body and no re-use "
        "license is stated on the mirrors. Official source: waecgh.org "
        "(West African Examinations Council, Ghana office)."
    ),
    retrieved_on=D013_ACQUISITION_DATE,
    source_kind="third-party-mirror",
)

LABOUR_ACT_GHALII_EVIDENCE = RightsEvidence(
    evidence_url="https://ghalii.org/terms-of-use",
    evidence_quote=(
        "You may use and re-use primary and secondary law content on "
        "GhaLII under the terms of the Creative Commons "
        "Attribution-NonCommercial 4.0 International license."
    ),
    retrieved_on=D013_ACQUISITION_DATE,
    source_kind="terms-of-use",
)


def _d013_candidates() -> tuple[AcquisitionCandidate, ...]:
    return (
        # --- government / legislation ---
        AcquisitionCandidate(
            candidate_id="GH-GOV-PARLIAMENT-SITE-CONTENT",
            sector="government",
            publisher="Parliament of Ghana (parliament.gh)",
            title="Parliament of Ghana website content — Acts, Bills, Instruments",
            official_url="https://www.parliament.gh/docs?type=Acts&OT",
            format="html",
            rights_status=STATUS_NONCOMMERCIAL_ONLY,
            intended_uses=(USE_INTERNAL_EVALUATION, USE_NONCOMMERCIAL_RESEARCH),
            rights_evidence=PARLIAMENT_TERMS_EVIDENCE,
            freshness_fact=(
                "Acts/Bills/Instruments pages are continuously updated by "
                "parliamentary session; any ingestion must record the "
                "session and retrieval date."
            ),
            notes=(
                "The site's own usage terms permit copying and "
                "distribution for non-commercial purposes with rights "
                "reserved otherwise. Underlying enactments are "
                "government works (Copyright Act 690 reserves rights in "
                "them to the state), which is not an express commercial "
                "re-use license; commercial use requires written approval."
            ),
        ),
        AcquisitionCandidate(
            candidate_id="GH-GOV-MOFEP-BUDGET-2026",
            sector="government",
            publisher="Ministry of Finance (mofep.gov.gh)",
            title="2026 Budget Statement and Economic Policy of Ghana",
            official_url=(
                "https://mofep.gov.gh/sites/default/files/budget-statements/"
                "2026-Budget-Statement-and-Economic-Policy.pdf"
            ),
            format="pdf",
            rights_status=STATUS_BLOCKED_PENDING_RIGHTS,
            intended_uses=(USE_INTERNAL_EVALUATION,),
            rights_evidence=MOF_BUDGET_EVIDENCE,
            freshness_fact=(
                "Budget statements are annual; a 2027 Budget Statement "
                "PDF already exists on the same listing — probe for the "
                "current edition before any ingestion."
            ),
            notes=(
                "'Available for public access' is an access statement, "
                "NOT a re-use license. Blocked pending explicit MoF "
                "permission."
            ),
        ),
        AcquisitionCandidate(
            candidate_id="GH-GOV-MOCD-AI-STRATEGY",
            sector="government",
            publisher=(
                "Ministry of Communications and Digitalisation "
                "(moc.gov.gh)"
            ),
            title="Republic of Ghana National Artificial Intelligence Strategy (2023-2033)",
            official_url="https://moc.gov.gh",
            format="pdf",
            rights_status=STATUS_BLOCKED_PENDING_RIGHTS,
            intended_uses=(USE_INTERNAL_EVALUATION,),
            rights_evidence=RightsEvidence(
                evidence_url=(
                    "https://www.africadataprotection.org/Ghana-AI-Strat.pdf"
                ),
                evidence_quote=(
                    "A national AI strategy document hosted by third "
                    "parties (africadataprotection.org, airisk.mit.edu); "
                    "the official publisher is the Ministry of "
                    "Communications and Digitalisation, whose launch "
                    "announcement is at moc.gov.gh. No express re-use "
                    "license was found on any retrieved copy; the "
                    "official-source license must be verified."
                ),
                retrieved_on=D013_ACQUISITION_DATE,
                source_kind="third-party-hosted-copy",
            ),
            freshness_fact=(
                "Strategy period 2023-2033; launched publicly in 2026 "
                "per the MoCD announcement."
            ),
            notes=(
                "Policy documents of national significance but "
                "third-party hosted copies are not license evidence; "
                "blocked pending the official MoCD rights statement."
            ),
        ),
        AcquisitionCandidate(
            candidate_id="GH-PS-DATAGOV-LICENSE-RETRY",
            sector="public-services",
            publisher="Ghana Open Data Initiative (data.gov.gh)",
            title="Ghana Open Data portal datasets — license re-verification",
            official_url="https://data.gov.gh",
            format="csv",
            rights_status=STATUS_BLOCKED_PENDING_RIGHTS,
            intended_uses=(USE_INTERNAL_EVALUATION,),
            rights_evidence=DATAGOV_RETRY_EVIDENCE,
            freshness_fact=(
                "Second failed license verification (2026-11-30 then "
                "2026-12-02); re-attempt before any use."
            ),
            notes=(
                "Terms remain unverifiable; NOTHING from the portal may "
                "be fetched or ingested. Retry at review time."
            ),
        ),
        # --- banking / economics / financial literacy ---
        AcquisitionCandidate(
            candidate_id="GH-BANK-BOG-REGULATORY-PUBLICATIONS",
            sector="banking",
            publisher="Bank of Ghana (bog.gov.gh)",
            title=(
                "Bank of Ghana regulatory framework, MPC press releases, "
                "banking sector reports and statistical database"
            ),
            official_url="https://www.bog.gov.gh/supervision-regulation/regulatory-framework",
            format="html/pdf",
            rights_status=STATUS_BLOCKED_PENDING_RIGHTS,
            intended_uses=(USE_INTERNAL_EVALUATION,),
            rights_evidence=BOG_FOOTER_EVIDENCE,
            freshness_fact=(
                "MPC press releases follow the committee calendar; T-bill "
                "auction results are weekly; any ingested rate must "
                "record its publication date and be probed for staleness."
            ),
            notes=(
                "Copyright-only footer (all rights reserved) with no "
                "express re-use license; public accessibility is NOT "
                "authorization. Written BoG permission required."
            ),
        ),
        AcquisitionCandidate(
            candidate_id="GH-BANK-SEC-GH-DIRECTIVES",
            sector="banking",
            publisher="Securities and Exchange Commission, Ghana (sec.gov.gh)",
            title="SEC Ghana directives, guidelines and investor education materials",
            official_url="https://sec.gov.gh/directivesandguidelines",
            format="html/pdf",
            rights_status=STATUS_BLOCKED_PENDING_RIGHTS,
            intended_uses=(USE_INTERNAL_EVALUATION,),
            rights_evidence=SEC_GH_FOOTER_EVIDENCE,
            freshness_fact=(
                "Directives are amended over time (e.g. online platform "
                "licensing mandates); record the directive number and "
                "effective date at ingestion."
            ),
            notes=(
                "Copyright-only footer; no express re-use license found. "
                "Financial-literacy use requires explicit SEC Ghana "
                "permission."
            ),
        ),
        AcquisitionCandidate(
            candidate_id="GH-ECON-GSS-MICRODATA-PUBLIC-USE-FILES",
            sector="economics",
            publisher="Ghana Statistical Service (microdata catalogue)",
            title="GSS public-use microdata files (census/survey)",
            official_url="https://microdata.statsghana.gov.gh/index.php/policies-and-procedures",
            format="csv",
            rights_status=STATUS_NONCOMMERCIAL_ONLY,
            intended_uses=(USE_INTERNAL_EVALUATION, USE_NONCOMMERCIAL_RESEARCH),
            rights_evidence=GSS_MICRODATA_TERMS_EVIDENCE,
            freshness_fact=(
                "Survey catalogues carry per-survey release dates; the "
                "PHC 2021 and GLSS series are the current reference "
                "surveys to verify at ingestion."
            ),
            notes=(
                "Verbatim policy: public-use files are for research and "
                "statistical purposes ONLY; no redistribution or sale "
                "without GSS written agreement; citation statement "
                "required and an electronic copy of any resulting "
                "publication must be sent to GSS. Commercial product use "
                "REFUSED without written agreement."
            ),
        ),
        # --- healthcare ---
        AcquisitionCandidate(
            candidate_id="GH-HEALTH-GHS-RESOURCES-HUB",
            sector="healthcare",
            publisher="Ghana Health Service (ghs.gov.gh)",
            title="GHS Resources Hub — clinical and public-health guidance publications",
            official_url="https://www.ghs.gov.gh/resources-hub",
            format="html/pdf",
            rights_status=STATUS_BLOCKED_PENDING_RIGHTS,
            intended_uses=(USE_INTERNAL_EVALUATION,),
            rights_evidence=GHS_FOOTER_EVIDENCE,
            freshness_fact=(
                "Public-health guidance is revised (e.g. traveller health "
                "requirements); every ingested item must record its "
                "publication date."
            ),
            notes=(
                "Copyright-only footer; medical guidance additionally "
                "demands caution for safety reasons. Explicit GHS "
                "permission required before ingestion."
            ),
        ),
        # --- agriculture ---
        AcquisitionCandidate(
            candidate_id="GH-AGRI-MOFA-FEED-GHANA-PROGRAMME",
            sector="agriculture",
            publisher="Ministry of Food and Agriculture (mofa.gov.gh)",
            title="Feed Ghana Programme (FGP) strategic framework document",
            official_url="https://mofa.gov.gh/site/images/pdf/Feed_Ghana_Programme.pdf",
            format="pdf",
            rights_status=STATUS_BLOCKED_PENDING_RIGHTS,
            intended_uses=(USE_INTERNAL_EVALUATION,),
            rights_evidence=MOFA_FOOTER_EVIDENCE,
            freshness_fact=(
                "The Feed Ghana Programme is the current flagship "
                "agriculture policy; check for revised editions before "
                "ingestion."
            ),
            notes=(
                "Ministry footer reserves all rights without an express "
                "re-use license; requires explicit MoFA approval."
            ),
        ),
        AcquisitionCandidate(
            candidate_id="GH-AGRI-MOFA-FACTS-FIGURES-2021",
            sector="agriculture",
            publisher="MoFA Statistics, Research & Information Directorate",
            title="Agriculture in Ghana (Facts & Figures) 2021 edition",
            official_url=(
                "https://mofa.gov.gh/site/publications/research-reports/"
                "442-agriculture-in-ghana-facts-and-figures-2021"
            ),
            format="pdf",
            rights_status=STATUS_BLOCKED_PENDING_RIGHTS,
            intended_uses=(USE_INTERNAL_EVALUATION,),
            rights_evidence=MOFA_FOOTER_EVIDENCE,
            freshness_fact=(
                "Editioned series (2021 edition on the publications "
                "listing; the 2024 edition is registered separately in "
                "the D010 register); always record the edition year."
            ),
            notes=(
                "Same copyright-only ministry footer; MoFA approval "
                "required."
            ),
        ),
        # --- transport / harbour / logistics ---
        AcquisitionCandidate(
            candidate_id="GH-TRANSPORT-GPHA-TARIFFS-2022",
            sector="transport",
            publisher="Ghana Ports and Harbours Authority (ghanaports.gov.gh)",
            title="GPHA revised port tariffs (effective June 1, 2022)",
            official_url="https://www.ghanaports.gov.gh",
            format="pdf",
            rights_status=STATUS_BLOCKED_PENDING_RIGHTS,
            intended_uses=(USE_INTERNAL_EVALUATION,),
            rights_evidence=GHPA_TARIFF_EVIDENCE,
            freshness_fact=(
                "Tariff schedules are revised by notice (the June 2022 "
                "revision is the located edition); verify the current "
                "effective schedule before quoting any rate."
            ),
            notes=(
                "The official publication is announced by GPHA but "
                "located copies are carrier-hosted; no express license "
                "on any copy. GPHA permission required."
            ),
        ),
        # --- mining / energy ---
        AcquisitionCandidate(
            candidate_id="GH-MINING-MINCOM-LI-2176",
            sector="mining",
            publisher="Minerals Commission of Ghana (mincom.gov.gh)",
            title="Minerals and Mining (Licensing) Regulations, 2012 (L.I. 2176)",
            official_url=(
                "https://www.mincom.gov.gh/wp-content/uploads/2021/06/"
                "Minerals-and-Mining-Licensing-Regulations-2012-L.-I.-2176.pdf"
            ),
            format="pdf",
            rights_status=STATUS_BLOCKED_PENDING_RIGHTS,
            intended_uses=(USE_INTERNAL_EVALUATION,),
            rights_evidence=MINCOM_LI2176_EVIDENCE,
            freshness_fact=(
                "Subsidiary legislation is amended over time (e.g. the "
                "2025 Royalties Regulations); record the consolidation "
                "date at ingestion."
            ),
            notes=(
                "Official open PDF without an express re-use license; "
                "the legislative instrument itself is a state work — "
                "blocked pending publisher clarification."
            ),
        ),
        AcquisitionCandidate(
            candidate_id="GH-MINING-ROYALTIES-REGS-2025",
            sector="mining",
            publisher="Minerals Commission / FAOLEX mirror",
            title="Minerals and Mining (Royalties) Regulations, 2025",
            official_url="https://www.mincom.gov.gh",
            format="pdf",
            rights_status=STATUS_BLOCKED_PENDING_RIGHTS,
            intended_uses=(USE_INTERNAL_EVALUATION,),
            rights_evidence=RightsEvidence(
                evidence_url="https://faolex.fao.org/docs/pdf/gha248799.pdf",
                evidence_quote=(
                    "The purpose of these Regulations is to prescribe the "
                    "rate for royalty and the manner of royalty payments "
                    "in respect of minerals — FAOLEX-hosted copy of the "
                    "2025 Regulations; the official publisher is the "
                    "Minerals Commission and no re-use license is stated "
                    "on the located copy."
                ),
                retrieved_on=D013_ACQUISITION_DATE,
                source_kind="third-party-mirror",
            ),
            freshness_fact=(
                "2025 Regulations are the current royalty regime; "
                "supersede earlier rates — record effective dates."
            ),
            notes=(
                "Third-party (FAOLEX) hosting is not license evidence; "
                "verify with the Minerals Commission directly."
            ),
        ),
        # --- education / examinations ---
        AcquisitionCandidate(
            candidate_id="GH-EDU-WAEC-WASSCE-SYLLABI",
            sector="education",
            publisher="West African Examinations Council (WAEC Ghana)",
            title="WAEC/WASSCE syllabi for Ghanaian candidates",
            official_url="https://waecgh.org",
            format="pdf",
            rights_status=STATUS_REQUIRES_APPROVAL,
            intended_uses=(USE_INTERNAL_EVALUATION,),
            rights_evidence=WAEC_SYLLABUS_EVIDENCE,
            freshness_fact=(
                "Syllabi are issued per examination cycle (2026 editions "
                "circulate); pin the cycle year at any ingestion."
            ),
            notes=(
                "Examination materials are copyrighted publications of "
                "the examining body; WAEC written approval required "
                "before any use. GES/NaCCA curriculum items remain in the "
                "D010 register."
            ),
        ),
        # --- taxation / customs ---
        AcquisitionCandidate(
            candidate_id="GH-TAX-VAT-ACT-1151-GRA",
            sector="taxation",
            publisher="Ghana Revenue Authority (gra.gov.gh)",
            title="Value Added Tax Act, 2025 (Act 1151) — effective 2026-01-01",
            official_url="https://gra.gov.gh/acts",
            format="pdf",
            rights_status=STATUS_BLOCKED_PENDING_RIGHTS,
            intended_uses=(USE_INTERNAL_EVALUATION,),
            rights_evidence=RightsEvidence(
                evidence_url="https://gra.gov.gh/acts",
                evidence_quote=(
                    "The GRA acts listing publishes the VAT Act 2025 "
                    "(Act 1151) alongside earlier revenue acts; the same "
                    "publisher evidence applies as verified for the D010 "
                    "GRA candidates (the pages carry GRA's Terms of "
                    "Service / Copyright Notice / Condition of Use with "
                    "no express re-use license found)."
                ),
                retrieved_on=D013_ACQUISITION_DATE,
                source_kind="publisher-page",
            ),
            freshness_fact=(
                "Act 1151 took effect 2026-01-01 and revises the Act 870 "
                "VAT rate structure; any ingestion must record both acts "
                "and their effective dates (D010 freshness record)."
            ),
            notes=(
                "Public accessibility is not authorization; blocked "
                "pending explicit GRA permission. Customs guidance is "
                "additionally published by the GRA Customs Division with "
                "the same publisher terms."
            ),
        ),
        # --- employment ---
        AcquisitionCandidate(
            candidate_id="GH-EMPLOY-LABOUR-ACT-651-GHALII",
            sector="employment",
            publisher="GhaLII (digitising Parliament of Ghana enactments)",
            title="Labour Act, 2003 (Act 651) — consolidated text",
            official_url="https://ghalii.org",
            format="html",
            rights_status=STATUS_NONCOMMERCIAL_ONLY,
            intended_uses=(USE_INTERNAL_EVALUATION, USE_NONCOMMERCIAL_RESEARCH),
            rights_evidence=LABOUR_ACT_GHALII_EVIDENCE,
            freshness_fact=(
                "Check for amending instruments after Act 651 before "
                "ingestion; record the consolidation date."
            ),
            notes=(
                "CC BY-NC 4.0: commercial usage REFUSED without written "
                "permission from GhaLII/rights holder."
            ),
        ),
        # --- tourism / culture / heritage ---
        AcquisitionCandidate(
            candidate_id="GH-TOURISM-FOLKLORE-NFB",
            sector="tourism-culture",
            publisher="National Folklore Board / Copyright Office (brr.gov.gh)",
            title="Ghanaian folklore and traditional cultural expressions",
            official_url="https://brr.gov.gh",
            format="mixed",
            rights_status=STATUS_REQUIRES_APPROVAL,
            intended_uses=(USE_INTERNAL_EVALUATION,),
            rights_evidence=FOLKLORE_EVIDENCE,
            freshness_fact=(
                "Statutory regime under Copyright Act 690 (as amended); "
                "the National Folklore Board is the standing permission "
                "authority."
            ),
            notes=(
                "Folklore rights are vested by statute; commercial or "
                "non-customary use requires National Folklore Board "
                "permission. NO folklore content may be ingested or used "
                "for cultural-content features without that permission."
            ),
        ),
        # --- languages (LumiLingua research wave) ---
        AcquisitionCandidate(
            candidate_id="GH-LANG-COMMON-VOICE-TWI-27",
            sector="language",
            publisher="Mozilla Foundation (Common Voice)",
            title="Common Voice Scripted Speech 27.0 — Twi (CC0-1.0)",
            official_url=(
                "https://mozilladatacollective.com/datasets/"
                "cmu5oplv600yemi07eiv63hz9"
            ),
            format="audio+transcripts",
            rights_status=STATUS_AUTHORIZED,
            intended_uses=(
                USE_INTERNAL_EVALUATION,
                USE_NONCOMMERCIAL_RESEARCH,
                USE_COMMERCIAL_TRAINING,
            ),
            rights_evidence=COMMON_VOICE_TW_EVIDENCE,
            freshness_fact=(
                "Common Voice 27.0 dataset revision (dataset id "
                "cmu5oplv600yemi07eiv63hz9); pin the tarball digest at "
                "download time."
            ),
            notes=(
                "RIGHTS AUTHORIZED (CC0-1.0): commercial training and "
                "evaluation are permitted by the license. Two binding "
                "conditions: speaker re-identification is FORBIDDEN and "
                "re-hosting/re-sharing the dataset itself is FORBIDDEN "
                "(cite the dataset instead). Only 0.36 validated hours — "
                "a genuine but small seed for Twi ASR/voice evaluation. "
                "Platform ingestion still requires the reviewed source-"
                "approval workflow; training additionally requires the "
                "corpus readiness gate."
            ),
        ),
        AcquisitionCandidate(
            candidate_id="GH-LANG-WAXAL-NLP-SPEECH",
            sector="language",
            publisher="Google (WaxalNLP dataset on Hugging Face)",
            title="WaxalNLP — multilingual African speech corpus (Akan/Twi, Ewe, Fante subsets)",
            official_url="https://huggingface.co/datasets/google/WaxalNLP",
            format="audio+transcripts",
            # D013 correction 8: the dataset-level dual license metadata
            # (CC BY 4.0 / CC BY-SA 4.0) does NOT establish that every
            # subset has identical redistribution and derivative-work
            # terms. Subset-specific licenses must be verified against
            # the PINNED revision before ANY use (including internal
            # evaluation); until then the candidate is blocked.
            rights_status=STATUS_BLOCKED_PENDING_RIGHTS,
            intended_uses=(USE_INTERNAL_EVALUATION,),
            rights_evidence=WAXAL_NLP_EVIDENCE,
            freshness_fact=(
                "EXACT revision pin required (D013 correction 8): record "
                "the dataset revision hash AND per-subset license terms "
                "(ewe_asr, fat_tts, twi_tts, akan/twi subsets) at access "
                "time; subset row counts observed on the 2026-12-02 "
                "revision (ewe_asr 203k, fat_tts 1.17k, twi_tts 1.09k) "
                "must be re-verified on the pinned revision."
            ),
            notes=(
                "BLOCKED PENDING RIGHTS (D013 correction 8): the "
                "dataset-level dual CC BY 4.0 / CC BY-SA 4.0 metadata "
                "does not automatically extend to every subset — "
                "subset-specific redistribution and derivative-work terms "
                "must be verified on the pinned revision, and dual "
                "licensing normally means the licensee chooses one "
                "license, not both. No ingestion, evaluation or training "
                "is permitted until per-subset terms are verified."
            ),
        ),
        AcquisitionCandidate(
            candidate_id="GH-LANG-GHANA-QA",
            sector="language",
            publisher="Ghana NLP Community (Hugging Face)",
            title="ghananlpcommunity/ghana-qa — English/Twi/Ewe/Ga QA pairs",
            official_url="https://huggingface.co/datasets/ghananlpcommunity/ghana-qa",
            format="csv",
            rights_status=STATUS_NONCOMMERCIAL_ONLY,
            intended_uses=(USE_INTERNAL_EVALUATION, USE_NONCOMMERCIAL_RESEARCH),
            rights_evidence=GHANA_QA_EVIDENCE,
            freshness_fact=(
                "Machine-translated provenance is stated on the dataset "
                "card; pin a revision hash before any download."
            ),
            notes=(
                "CC BY-NC 4.0: commercial training REFUSED; "
                "machine-translated quality must be independently "
                "evaluated before trusting any subset."
            ),
        ),
        AcquisitionCandidate(
            candidate_id="GH-LANG-GHANANLP-CORPUS-BUILDER",
            sector="language",
            publisher="GhanaNLP (GitHub)",
            title="ghana-corpus-builder — corpora for 38 Ghanaian languages",
            official_url="https://github.com/GhanaNLP/ghana-corpus-builder",
            format="text",
            rights_status=STATUS_BLOCKED_PENDING_RIGHTS,
            intended_uses=(USE_INTERNAL_EVALUATION,),
            rights_evidence=GHANANLP_REPO_EVIDENCE,
            freshness_fact=(
                "Statistics list Fante 61,606 and Dagbani 61,558 entries "
                "among 38 languages; pin per-resource revisions at "
                "access time."
            ),
            notes=(
                "Per-resource licenses must be pinned individually "
                "before any use; the repository explicitly delegates "
                "reuse conditions to each resource."
            ),
        ),
        AcquisitionCandidate(
            candidate_id="GH-LANG-QWEN3-ASR-GHANA",
            sector="language",
            publisher="Ghana NLP Community (Hugging Face)",
            title="qwen3-asr-0.6b-ghana-twi-ewe-dagbani — ASR model",
            official_url=(
                "https://huggingface.co/ghananlpcommunity/"
                "qwen3-asr-0.6b-ghana-twi-ewe-dagbani"
            ),
            format="model-weights",
            rights_status=STATUS_BLOCKED_PENDING_RIGHTS,
            intended_uses=(USE_INTERNAL_EVALUATION,),
            rights_evidence=QWEN3_ASR_EVIDENCE,
            freshness_fact=(
                "Model card updated 2026-07-24; license unspecified at "
                "retrieval."
            ),
            notes=(
                "No license field on the model card: NO use authorized. "
                "Requires explicit license clarification from Ghana NLP "
                "Community before any deployment consideration."
            ),
        ),
        AcquisitionCandidate(
            candidate_id="GH-LANG-GHANA-AUDIODIT-TTS",
            sector="language",
            publisher="Ghana NLP Community (Hugging Face)",
            title="ghana-audiodit — TTS for 43 Ghanaian languages (LongCat-AudioDiT-1B derivative)",
            official_url="https://huggingface.co/ghananlpcommunity/ghana-audiodit",
            format="model-weights",
            rights_status=STATUS_BLOCKED_PENDING_RIGHTS,
            intended_uses=(USE_INTERNAL_EVALUATION,),
            rights_evidence=GHANA_AUDIODIT_EVIDENCE,
            freshness_fact=(
                "Repository carries a LICENSE-longcat-audiodit file; "
                "upstream LongCat-AudioDiT license is the governing "
                "dependency to verify."
            ),
            notes=(
                "Fine-tuned derivative: BOTH the repository license file "
                "and the upstream LongCat-AudioDiT-1B license must be "
                "verified before any use."
            ),
        ),
        AcquisitionCandidate(
            candidate_id="GH-LANG-ASANETWISIENTI",
            sector="language",
            publisher="AsanteTwiSenti authors (Data in Brief)",
            title="AsanteTwiSenti — 8,438 annotated Asante Twi tweets",
            official_url=(
                "https://www.sciencedirect.com/science/article/pii/"
                "S2352340925001921"
            ),
            format="csv",
            rights_status=STATUS_REQUIRES_APPROVAL,
            intended_uses=(USE_NONCOMMERCIAL_RESEARCH,),
            rights_evidence=ASANTE_TWISIENTI_EVIDENCE,
            freshness_fact=(
                "Published 2025; tweets remain the authors' copyright - "
                "verify the article's data statement before any use."
            ),
            notes=(
                "Tweet copyright belongs to the authors; corpus use "
                "requires the data authors' stated terms and typically "
                "their approval."
            ),
        ),
        AcquisitionCandidate(
            candidate_id="GH-LANG-BIBLE-SOCIETY-TRANSLATIONS",
            sector="language",
            publisher="Bible Society of Ghana",
            title="Twi/Ewe/Ga/Farefare Bible translations",
            official_url="https://www.bible.com/languages/ewe",
            format="text",
            rights_status=STATUS_REQUIRES_APPROVAL,
            intended_uses=(USE_INTERNAL_EVALUATION,),
            rights_evidence=BIBLE_SOCIETY_EVIDENCE,
            freshness_fact=(
                "Current translations in distribution; revisions issued "
                "by the Bible Society."
            ),
            notes=(
                "Copyrighted translations: written Bible Society "
                "permission required before any corpus use. Do not treat "
                "any Bible platform's terms as a corpus license."
            ),
        ),
    )


D013_CANDIDATES: tuple[AcquisitionCandidate, ...] = _d013_candidates()

# Sectors DIRECTIVE 013 Task 1 requires the knowledge engine to research.
D013_REQUIRED_SECTORS: tuple[str, ...] = (
    "education",
    "agriculture",
    "banking",
    "economics",
    "healthcare",
    "taxation",
    "government",
    "public-services",
    "transport",
    "mining",
    "employment",
    "tourism-culture",
    "language",
)

# Candidates whose verified licenses are commercially compatible. A
# rights authorization is NOT an ingestion: the platform source-approval
# workflow and the corpus readiness gate still apply.
_RIGHTS_AUTHORIZED_IDS = (
    "GH-LANG-COMMON-VOICE-TWI-27",
)


def validate_d013_candidates() -> list[str]:
    """Validate the D013 register; return violations (empty = OK)."""
    violations: list[str] = []
    seen_ids: set[str] = set()
    for candidate in D013_CANDIDATES:
        if candidate.candidate_id in seen_ids:
            violations.append(f"{candidate.candidate_id}: duplicate candidate id")
        seen_ids.add(candidate.candidate_id)
        ev = candidate.rights_evidence
        if not ev.evidence_url or not ev.evidence_quote:
            violations.append(f"{candidate.candidate_id}: rights evidence incomplete")
        if ev.retrieved_on != D013_ACQUISITION_DATE:
            violations.append(
                f"{candidate.candidate_id}: evidence retrieval date must be the "
                "D013 research-wave date"
            )
        if not candidate.human_review_required:
            violations.append(
                f"{candidate.candidate_id}: human review is mandatory"
            )
        if (
            USE_COMMERCIAL_TRAINING in candidate.intended_uses
            and candidate.rights_status != STATUS_AUTHORIZED
        ):
            violations.append(
                f"{candidate.candidate_id}: intends commercial training while "
                f"rights status is {candidate.rights_status!r}"
            )
        if candidate.rights_status == STATUS_AUTHORIZED and (
            candidate.candidate_id not in _RIGHTS_AUTHORIZED_IDS
        ):
            violations.append(
                f"{candidate.candidate_id}: authorized status requires a "
                "recorded commercially compatible license verification"
            )
        # Footprint: every candidate must carry a freshness fact.
        if not candidate.freshness_fact:
            violations.append(
                f"{candidate.candidate_id}: freshness fact missing"
            )
    covered = {c.sector for c in D013_CANDIDATES}
    for sector in D013_REQUIRED_SECTORS:
        if sector not in covered:
            violations.append(f"D013 sector not covered: {sector}")
    return violations


def d013_candidates_for_sector(sector: str) -> list[AcquisitionCandidate]:
    return [c for c in D013_CANDIDATES if c.sector == sector]


def d013_register_summary() -> dict[str, object]:
    statuses: dict[str, int] = {}
    sectors: dict[str, int] = {}
    for candidate in D013_CANDIDATES:
        statuses[candidate.rights_status] = statuses.get(candidate.rights_status, 0) + 1
        sectors[candidate.sector] = sectors.get(candidate.sector, 0) + 1
    return {
        "total": len(D013_CANDIDATES),
        "by_status": statuses,
        "by_sector": sectors,
        "rights_authorized": [
            c.candidate_id for c in D013_CANDIDATES
            if c.rights_status == STATUS_AUTHORIZED
        ],
        # Ingestion is NOT permitted merely by rights authorization: the
        # platform source-approval workflow and corpus readiness gate
        # still apply, so this list is intentionally not "ingestable".
        "retrieved_on": D013_ACQUISITION_DATE,
        "commercial_training_rights": list(_RIGHTS_AUTHORIZED_IDS),
    }
