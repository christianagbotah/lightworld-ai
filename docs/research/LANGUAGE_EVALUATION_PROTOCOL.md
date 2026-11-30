# Ghanaian Language Evaluation Protocol (DIRECTIVE 011 Task 4)

Status: ACTIVE PROTOCOL (process document, binding on all language
evaluation work). Owner: Lightworld Technologies Ltd.
Priority languages: Twi, Ewe, Ga, Fante, Dagbani.

## 1. Purpose

Lumi's Ghanaian-language intelligence must be evaluated with respect for
the people who own these languages and with evidence that can survive
audit. This protocol defines how evaluation datasets are created, how
native-speaker reviewers participate, how rights are verified, and how
confidentiality is maintained. It complements the acquisition registry
(DIRECTIVE 010 Task 2: artifact-specific rights verification with
candidate sources at `approved_uses == []` until reviewed) and the
capability evaluation harness (DIRECTIVE 010 Task 4).

## 2. Rights verification (artifact-specific, always)

* Every non-original evaluation item carries a source record: URL,
  publisher, license text, the specific artifact it was taken from, and
  the sha256 of that artifact at review time.
* A source grants NO use until a reviewer sets `approved_uses`
  explicitly (`approved_uses == []` and `reviewer == None` mean
  unverified). The registry refuses to serve or score unverified items.
* Machine-translated or AI-generated Ghanaian-language items are marked
  `synthetic` and are used ONLY for pipeline smoke tests — never for
  capability claims about real language competence.
* Original items (written by Lightworld reviewers, see §3) carry the
  reviewer identity, the review date, and the originality declaration.
  Original means authored for this corpus — not scraped, not copied,
  not machine-translated from another language and passed off.

## 3. Native-speaker review workflow

### 3.1 Recruitment and consent

* Reviewers are recruited per language (Twi, Ewe, Ga, Fante, Dagbani);
  they record: language, region/dialect, years of literacy, and a
  signed consent to (a) review items, (b) be named in the review log or
  remain pseudonymous (their choice, recorded).
* Compensation is agreed BEFORE the review (rate, scope, payment
  method); the agreement record is part of the review log. Review work
  is paid work, not donation.

### 3.2 Review tasks (per item)

1. Fluency: is the item natural in the reviewer's variety?
2. Correctness: is the expected answer right for the prompt?
3. Difficulty: is it trivial, suitable, or expert-only?
4. Sensitivity: does it carry private, sacred, or culturally
   restricted content that must be removed or gated?
5. Rights: does the item look copied from a public work the reviewer
   recognizes? (recognition is evidence; registry flags it)

Each task records accept/reject/revise with a reason string. Two
reviewers per language minimum; disagreements are resolved by a third
reviewer and the resolution is recorded.

### 3.3 Reviewer artifacts

* `reviews/YYYY-MM-<language>.jsonl`: per-item decisions with reviewer
  id (or pseudonym), timestamps, reasons.
* The review log is append-only; corrections are new entries, never
  edits.

## 4. Confidentiality and publication hygiene

* The CONFIDENTIAL evaluation corpora (including answer keys) live
  OUTSIDE the public repository, exactly like the DIRECTIVE 010 Task 3
  held-out capability axes. Nothing in this repository publishes
  confidential evaluation items, answer keys, or reviewer identities
  beyond what reviewers consented to.
* The PUBLIC repository carries: this protocol, the schema, the
  registry skeletons with no confidential content, the review WORKFLOW
  code, and aggregate statistics (counts per language, agreement
  rates) — never the items themselves.
* Evaluation outputs are artifact-bound (sha256 of the item registry,
  the runner, and the model) so results can be audited without
  publishing what was asked.

## 5. Dataset construction rules

* Coverage per language, minimum for beta readiness: everyday commerce
  (markets, pricing, cedi amounts), civic information (public service
  announcements style), arithmetic-in-language (counting, money math),
  conversational register, and one formal register (letter/notice
  style). Each category is labeled per item.
* Answer keys are written by the SAME review process as the items and
  are stored with the confidential registry.
* Every item has a stable id (`<lang>-<category>-<n>`), a difficulty
  label, and a provenance block (original/source + reviewer + date).
* No confidential item may ever be pasted into a public issue, PR,
  chat, or log — the registry tooling rejects writes that would place
  confidential content under the public tree.

## 6. Current status (honest)

* Registry skeletons and the evaluation harness exist
  (`src/lightworld_ai/languages/`); the confidential corpora and the
  native-speaker review panel are NOT yet stood up.
* DIRECTIVE 011 Task 3: the review WORKFLOW CODE this protocol §3-§5
  prescribes is now implemented in
  `src/lightworld_ai/languages/review_workflow.py` (reviewer recruitment
  with consent + paid compensation agreed before review; the five per-item
  review tasks with verdicts + reasons; two-reviewer agreement with
  third-reviewer resolution for disagreements; the append-only JSONL
  review log that REFUSES to operate inside the public repository tree;
  corpus item construction with stable ids, categories, difficulty
  labels, provenance blocks and the `approved_uses` rights gate; and the
  aggregate-only statistics). The status surface is
  `GET /api/v1/languages/evaluation/status` (authenticated, aggregate
  only).
* GENUINE BLOCKERS (recorded as data by that surface, per language):
  reviewer participation has not been recruited (no reviewer panel exists
  for any of the five languages) and no licensed dataset permission has
  been granted (no rights-verified corpus items exist). These are the
  honest reasons no native-speaker-reviewed evaluation has run; the
  blockers are not waiting on engineering work.
* No capability claim for any Ghanaian language is made or implied
  anywhere in this repository. Corpus-pending languages stay
  corpus-pending: preference selection never grants capability (see
  `languages/registry.py`).
