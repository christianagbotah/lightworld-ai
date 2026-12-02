# D013 source rights evidence — Ghana National Knowledge Engine research wave

Status: RESEARCH RECORD (retrieved 2026-12-02, web-verified primary
evidence). Nothing on this page is ingested, approved or served. The
machine-readable register is
`src/lightworld_ai/knowledge/acquisition_candidates_d013.py`
(26 candidates); tests in `tests/test_acquisition_candidates_d013.py`.

## Method

1. For every candidate the rights statement was read from the PRIMARY
   source (publisher disclaimer, data-use policy, dataset card, footer,
   or statute) — never from a third-party summary.
2. Verbatim quotes, URLs and the retrieval date (2026-12-02) are
   recorded in the register; this document preserves the research trail.
3. `publicly accessible` is NEVER mapped to `authorized`.
4. Two commercially compatible language datasets were verified from
   their primary dataset pages (Common Voice Twi = CC0-1.0; Google
   WaxalNLP = CC BY 4.0 / CC BY-SA 4.0). Their authorization is a
   RIGHTS finding only; ingestion still requires the platform
   source-approval workflow and training still requires the corpus
   readiness gate.

## Verified primary evidence (2026-12-02)

### Parliament of Ghana — website usage terms (non-commercial)

Source: https://www.parliament.gh/disclaimer

> "You may view, copy, download to a local drive, print and distribute
> the content of this website, or any part thereof for informational or
> reference purposes only and for non-commercial purposes. All moral
> rights and any other rights of Parliament or other legal entity in
> respect of which content is contained on this site not expressly
> granted are reserved."

Finding: Parliament's own site terms grant NON-COMMERCIAL reuse only.
The underlying enactments are state works (Copyright Act 690), which is
not an express commercial re-use license. Register:
GH-GOV-PARLIAMENT-SITE-CONTENT (noncommercial-only).

### Ghana Statistical Service — microdata data-use policy (research-only)

Source: https://microdata.statsghana.gov.gh/index.php/policies-and-procedures

> "Public use files: These categories of datasets are accessible by all
> without any payment. They are available on-line to all interested
> users, for research and statistical purposes only."
> "The data and other materials will not be redistributed or sold to
> other individuals, institutions, or organizations without the written
> agreement of GSS."
> "Data obtained from GSS are protected by copyright law and therefore
> not for redistribution or sale."

Finding: GSS public-use microdata = research/statistical purposes only,
no redistribution or sale without written agreement, mandatory citation
and copies of resulting publications to GSS. Register:
GH-ECON-GSS-MICRODATA-PUBLIC-USE-FILES (noncommercial-only).

### Mozilla Common Voice — Twi scripted speech (CC0-1.0)

Source: https://mozilladatacollective.com/datasets/cmu5oplv600yemi07eiv63hz9

> "License: CC0-1.0 (Creative Commons Zero v1.0 Universal). Common
> Voice Scripted Speech 27.0 - Twi: 996 clips, 1.4 hours recorded, 0.36
> hours validated, 22 speakers. Forbidden to attempt to determine the
> identity of speakers. Forbidden to re-host or re-share this dataset."

Finding: commercially compatible (CC0) for training and evaluation;
binding conditions: no speaker re-identification, no re-hosting or
re-sharing of the dataset. Small seed corpus (0.36 validated hours).
Register: GH-LANG-COMMON-VOICE-TWI-27 (rights-authorized).

### Google WaxalNLP — African speech corpus (CC BY 4.0 / CC BY-SA 4.0)

Source: https://huggingface.co/datasets/google/WaxalNLP

> "License: cc-by-sa-4.0 and cc-by-4.0 (dual)."
> Akan/Twi, Ewe (ewe_asr subset, 203k rows) and Fante (fat_tts subset,
> 1.17k rows) among the covered languages.

Finding: commercial use permitted with attribution (CC BY 4.0);
share-alike obligations under CC BY-SA 4.0. Register:
GH-LANG-WAXAL-NLP-SPEECH (rights-authorized).

### Ghana NLP Community — ghana-qa (CC BY-NC 4.0)

Source: https://huggingface.co/datasets/ghananlpcommunity/ghana-qa

> "CC BY-NC 4.0 … non-commercial research and educational purposes with
> attribution. Commercial use is not permitted without additional
> permission. 5,125,796 QA pairs across English, Twi, Ewe and Ga."

Finding: non-commercial only; machine-translated provenance (quality
must be independently evaluated). Register: GH-LANG-GHANA-QA.

### Copyright-only footers (no express re-use license found)

| Publisher | Verbatim footer evidence | Register id |
|---|---|---|
| Bank of Ghana | "© 2026 Bank of Ghana. All rights reserved." | GH-BANK-BOG-REGULATORY-PUBLICATIONS |
| SEC Ghana | "Copyright © 2026 Securities and Exchange Commission, Ghana. All Rights" | GH-BANK-SEC-GH-DIRECTIVES |
| Ghana Health Service | "Copyright © 2026 Ghana Health Service. All Rights Reserved." | GH-HEALTH-GHS-RESOURCES-HUB |
| MoFA | "© 2026 Ministry of Food & Agriculture. All rights reserved." | GH-AGRI-MOFA-FEED-GHANA-PROGRAMME, GH-AGRI-MOFA-FACTS-FIGURES-2021 |
| Ministry of Finance | "available for public access" (access statement, not a license) | GH-GOV-MOFEP-BUDGET-2026 |

Finding: copyright-only footers or public-access statements are BLOCKED
pending rights — public accessibility is not authorization.

### Ghana Open Data portal — second failed license verification

https://data.gov.gh/license was unreachable on 2026-12-02 (second
recorded failure after 2026-11-30); the error page carried no license
terms. Register: GH-PS-DATAGOV-LICENSE-RETRY (blocked).

### Ghanaian folklore — statutory permission requirement

Ghana's Copyright Act 2005 (Act 690) vests folklore (literary, artistic
and scientific expressions belonging to the cultural heritage of Ghana)
with the state; the National Folklore Board publicly cautions that
commercial or non-customary use of folklore requires its permission.
Register: GH-TOURISM-FOLKLORE-NFB (requires-approval). No folklore
content is ingested.

### Language-model cards with no usable license statement

- ghananlpcommunity/qwen3-asr-0.6b-ghana-twi-ewe-dagbani (0.8B ASR,
  Twi/Ewe/Dagbani): no license field on the model card → BLOCKED until
  clarified (GH-LANG-QWEN3-ASR-GHANA).
- ghananlpcommunity/ghana-audiodit (TTS, 43 Ghanaian languages,
  fine-tuned from LongCat-AudioDiT-1B): LICENSE-longcat-audiodit file
  present but the upstream LongCat-AudioDiT license must be verified →
  BLOCKED (GH-LANG-GHANA-AUDIODIT-TTS).
- GhanaNLP/ghanaian-nlp-datasets-models and ghana-corpus-builder
  (GitHub): "Each dataset or model has its own license" → per-resource
  pinning required (GH-LANG-GHANANLP-CORPUS-BUILDER).
- Bible translations (Twi/Ewe/Ga/Farefare, Bible Society of Ghana):
  copyrighted translations → written permission required
  (GH-LANG-BIBLE-SOCIETY-TRANSLATIONS).
- AsanteTwiSenti (8,438 annotated Asante Twi tweets, Data in Brief):
  tweet copyright remains with authors; data-statement terms must be
  verified → requires-approval (GH-LANG-ASANETWISIENTI).

## License-status summary (26 candidates)

| Status | Count | Meaning |
|---|---:|---|
| blocked-pending-rights | 13 | publicly accessible, NO verified license (or license page broken) |
| noncommercial-only | 4 | CC BY-NC / research-only terms (GhaLII, GSS, Parliament, ghana-qa) |
| requires-approval | 5 | sold/licensed standards (WAEC, Bible Society), folklore (NFB), tweet corpora |
| authorized (rights only) | 2 | Common Voice Twi (CC0-1.0), WaxalNLP (CC BY/CC BY-SA) |

Zero Ghanaian government/regulatory publications are ingestable today.
The two authorized language datasets carry attribution and
no-re-hosting obligations respectively, and platform ingestion still
requires the reviewed source-approval workflow.
