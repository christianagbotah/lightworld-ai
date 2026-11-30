# Commercial Infrastructure (DIRECTIVE 010 Task 7)

Controlled-beta commercial primitives built on the existing billing stack
(plan catalog, usage metering, settlement-gated subscriptions, Hubtel
production-readiness gate). Nothing here opens a live-payment path: the
settlement and readiness gates from DIRECTIVE 006/009 remain the ONLY
route to entitlement activation and paid invoices.

## Invoice engine (`billing/invoices.py`, tables `invoices` / `invoice_lines`)

Lifecycle: `draft -> issued -> paid` and `draft | issued -> void`.
Fail-closed properties enforced in code:

* **One path to `paid`.** The generic transition machinery refuses `paid`
  outright; only `mark_paid()` can set it, and it requires a linked
  payment transaction that (a) belongs to the same tenant, (b) is
  `confirmed`, (c) is `settlement_verified` through an independently
  verified channel, and (d) is not already bound to another non-void
  invoice. Unverified settlement can never produce a paid invoice — the
  same gate that protects subscription entitlements.
* **No double billing.** Every metered line records the source
  usage-event ids; invoice generation excludes events attached to any
  non-void invoice of the tenant. Voiding releases its events (a
  corrected re-issue is possible); issued/paid keep them locked.
* **No invented tax.** `tax_rate_bps` (0..3000) is explicit input per
  invoice with a recorded `tax_label` naming its origin. A non-zero rate
  without a label is refused. The platform never hardcodes a statutory
  rate; setting the rate is a reviewed finance decision recorded on the
  invoice itself (and in the audit trail).
* **No fabricated pricing.** Metered unit prices come from the reviewed
  catalog in `METERED_UNIT_PRICES`. Today `chat_message` is 0.0 GHS —
  chat messages are included in plan quotas, and the metered line
  documents volume for capacity planning WITHOUT double-billing. Any
  future non-zero price is an explicit catalog change visible on the
  invoice line.
* **Audited.** Generation, issue, settle-paid and void each write an
  immutable audit event with the invoice identity and the decision
  inputs (totals, tax rate/label, settlement channel; the audit trail
  never contains invite codes or document content).

Invoice numbers are `INV-YYYYMM-NNNNN`, sequential per billing month and
unique-constrained in SQL (concurrent allocation fails honestly instead
of colliding). Money is computed with Decimal arithmetic, 2dp, half-up.

Routes (prefix `/api/v1/commercial`): `GET /invoices` and
`GET /invoices/{id}` (+ `/lines`) are tenant-scoped reads (cross-tenant
reads return 404 unless the caller is a platform admin);
`POST /invoices/generate|{id}/issue|{id}/paid|{id}/void` are
platform-admin only.

## Controlled-beta program (`billing/beta_program.py`, tables
`beta_invites` / `beta_participations`)

* Admins mint cohort-scoped invite codes (`BETA-` + 128-bit secret) with
  an explicit redemption cap and optional expiry; invites can be revoked.
  Redemption is capped, expiry-checked and revocation-checked at redeem
  time.
* Redemption REQUIRES acceptance of the current pinned terms version
  (`BETA_TERMS_VERSION = "beta-terms-2026-11-30-v1"`, text in
  `docs/BETA_TERMS.md`); a mismatched acceptance is refused naming the
  required version. Consent is pinned per participant — the answer to
  "which terms did this user accept" is a query, not a guess.
* One active participation per user (unique constraint). Leaving is
  recorded (`status=left`, `left_at`), never erased.
* Every mutation (invite created/revoked, redeemed, left) is audited;
  audit details reference the INVITE ID, never the code value.

Routes: `POST/GET /beta/invites`, `POST /beta/invites/{id}/revoke`,
`GET /beta/participants` are platform-admin; `POST /beta/redeem`,
`GET /beta/status`, `POST /beta/leave` are authenticated-user.

## Deliberately out of scope (honest boundaries)

* No live payments, no statutory tax rates, no legal-entity invoicing
  details (VAT registration numbers, e-invoicing formats) — these are
  recorded as open commercial decisions for the production-readiness
  review, not simulated in code.
* Beta admission is enforced at redemption/consent; open registration is
  unchanged, and abuse stays bounded by the existing distributed rate
  limits, quotas and serving budgets.
* The capability report (Task 5) and language coverage (Task 4) remain
  the honesty source for what is sold: nothing is marketed that the
  evaluation gates have not verified.
