# PR #6 — P2 commercial release: DIRECTIVE 006 Tasks 1–6

Branch: `feat/p2-commercial-release` (stacked on `feat/p1-research-foundation`,
which now integrates PR #5's commercial-safety guardrails via fast-forward —
all ChatGPT commits preserved verbatim: 8ac7f80, da1a001, 83b6911).

## Summary

Implements all six DIRECTIVE 006 tasks with the platform's fail-closed,
anti-simulation discipline maintained throughout, plus the release
infrastructure needed to rehearse (never yet perform) a production
deployment.

## Task 1 — Complete commercial application
- Payment transaction lifecycle: pending → confirmed | failed | expired |
  cancelled; confirmed → refunded. Append-only status history; illegal
  transitions refused.
- **Settlement-gated entitlements**: paid subscriptions stay `pending` until
  settlement is independently verified (HMAC webhook or sandbox-ledger
  channel; production refuses both until the Hubtel contract is verified).
  Unconfirmed payments can never lift a quota.
- Tenant-scoped idempotency keys (replay returns the original transaction),
  reconciliation sweep (stale checkouts expire).
- Session revocation after password changes (credential-epoch `ver` claim —
  deterministic at any clock precision); outstanding reset tokens invalidated.
- Login (identity + IP) and recovery (IP, every admitted request counts)
  abuse throttles with escalating lockouts.
- Configurable secure email delivery: console mailer (transmits nothing) vs
  SMTP built only with full config + operator verification; recovery gate
  fail-closed.
- Admin billing dashboards (summary + global ledger, platform-admin only).
- Frontend: subscription management, account/security settings, password
  recovery dialog; Ghana cedi ₵ throughout.

## Task 2 — Document intelligence
PDF/Word/Excel/CSV/text/image uploads; tenant-isolated content-addressed
storage; size limits; extension+magic-byte validation; malware-scanner
interfaces (honest `none` default; ClamAV INSTREAM opt-in; unreachable
scanner quarantines); real parsing; deletion; immutable provenance;
prompt-injection detection, neutralization and untrusted-content wrappers.

## Task 3 — AI workspace expansion
Eight modular Lumi workspaces with **computed honest availability**:
Lumi Chat available; Lumi Documents/Research partial (explicit "not yet
available" statements); Lumi Code/Vision/Studio/Voice/Agents labelled
unavailable with concrete reasons — nothing simulated as a working service.

## Task 4 — Model inference and training integrity
A verified served model NAME can never be mistaken for independent weights
verification: every claim carries an EvidenceTier; `weights_independently_
verified` is off by default and unreachable by a name check. Reproducible
runtime manifests (canonical JSON + sha256), tokenizer identity live probe,
model-server authentication enforcement probe. Training jobs require
validated manifests (artifact binding, permissions, resource caps) AND
explicit execution authorization (per-job + platform flag, both off).
Production promotion restrictions preserved.

## Task 5 — Ghanaian language architecture
Registry: English + Twi, Ewe, Ga, Fante, Dagbani (corpus-pending, native
names recorded, zero claimed capabilities). Per-user preferences; multilingual
chat routing with honest instructions; unverified-language responses audited.
Evaluation contract refuses metrics without verified items — **no fabricated
accuracy results**. Speech interfaces declared, honestly unimplemented.

## Task 6 — Production infrastructure preparation (staging only)
Docker packaging (non-root, health-checked), staging compose stack, staged
configuration template, extended /ready subsystem checks, deploy/backup/
restore/rollback/monitor scripts, global per-IP rate limiter, and
docs/PRODUCTION_READINESS.md with nine mandatory release gates. **Production
deployment remains blocked.**

## CI / verification

- 361 backend tests green locally; frontend tsc/eslint/next build green.
- Hosted CI failure at 2dce83e diagnosed and fixed (python-multipart pin;
  pypdf/python-multipart upgraded to pip-audit-clean versions at 7f89f96).
- Full-history credential scan clean; public-repo hygiene maintained.

## Honest limits

No verified Ghanaian data ingested (synthetic fixtures only, labelled). No
model trained. No paid services, GPU rentals, live payments, or production
deployment. ChatGPT's independent Lumi Lab research (PR #3) untouched.
