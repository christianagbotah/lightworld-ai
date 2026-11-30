# Lightworld Controlled Beta Terms

Version: `beta-terms-2026-11-30-v1` (the exact string pinned by
`billing/beta_program.py`; users must accept THIS version at redemption —
an out-of-date acceptance is refused, never silently upgraded).

## 1. What the controlled beta is

The controlled beta is a limited-availability evaluation of the Lightworld
AI platform in Ghana. Admission requires a platform-issued invite code
with a redemption cap, and explicit acceptance of these terms at
redemption. Participation is personal to the invited account, is
recorded with the accepted terms version, and can be left at any time
(the leave action is recorded, never erased).

## 2. What the product genuinely does today (capability honesty)

The platform does NOT overstate its intelligence, and the beta terms bind
us to the same honesty as the codebase:

* Grounded chat runs on genuinely served open-weight models (Apache-2.0 /
  MIT families only), with a fail-closed citation guard: an answer whose
  citations cannot be verified against tenant evidence is refused rather
  than presented.
* Document intelligence (upload, malware scanning, isolated parsing,
  retrieval) operates on tenant documents only.
* OCR and text-to-speech are executed through real engines (tesseract,
  espeak-ng). Speech recognition, vision inference, image generation and
  video generation are UNAVAILABLE and are labelled unavailable with
  reasons in the capability report; no capability is pretended.
* Ghanaian-language coverage is currently limited: only Twi has a
  commercially permitted resource registered today. Ga, Fante and Dagbani
  references are refused until native-speaker-authored references exist.
  No language capability is fabricated while the evaluation evidence is
  pending.

## 3. Beta limitations

* The beta is for evaluation. Availability, latency and quality targets
  of a production release do NOT apply during the beta.
* Daily message quotas apply per plan (free / pro / business). Chat
  messages are included in the plan quotas; no separate metered charge
  applies during the beta.
* Paid subscriptions are created only through settlement-gated checkout;
  entitlements activate only after independently verified settlement.
  Production payment channels stay closed until the commercial contract
  verification review is recorded and approved.

## 4. Data, privacy and feedback

* Tenant documents and conversations are tenant-isolated; platform
  administrators cannot browse tenant content through product surfaces.
* Users may submit feedback and incident reports from the product; these
  are authenticated, audited and used to improve the platform. Submitting
  confidential material in free-text feedback fields is discouraged.
* Account data can be deleted with the account; audit records remain as
  immutable security history (they carry no document or conversation
  content).

## 5. Termination and changes

Lightworld may end the beta or a participant's admission with notice
through the product. Material changes to these terms are issued as a NEW
terms version (a new pinned string); continued participation after a new
version requires explicit re-acceptance — the platform never treats an
old acceptance as consent to new terms.
