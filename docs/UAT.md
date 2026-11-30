# Lightworld AI — Comprehensive UAT Runbook

**Status: STAGING PREPARATION ONLY.** User acceptance testing is executed
against the staging rehearsal stack (never production). Release
candidate UAT evidence lives under `deploy/uat/<stamp>/` and is produced
by `scripts/uat.sh` plus the hosted CI browser suite. No UAT claim is
ever made without recorded evidence (DIRECTIVE 009 Task 7).

---

## 1. UAT gates (all mandatory before any release candidate)

| # | Gate | Evidence | Executor |
|---|------|----------|----------|
| 1 | Platform gates | `/health` liveness + `/ready` readiness PASS with recorded JSON | `scripts/uat.sh` |
| 2 | Account journey | register + login + token issue + session create PASS | `scripts/uat.sh` |
| 3 | Chat journey | one grounded chat turn with `route` + `done` SSE frames; the answer is grounded or abstains honestly | `scripts/uat.sh` |
| 4 | Document journey | upload through the scan + provenance pipeline; provider-backed question answering returns the citation-guard verdict | `scripts/uat.sh` |
| 5 | Commerce surface | billing plans catalogue reachable; NO paid activation anywhere (sandbox only) | `scripts/uat.sh` |
| 6 | Browser journeys | register, login, streaming conversation, abstention, attachment upload, capability panel — in a REAL browser against a REAL server | hosted CI `tests/browser` |
| 7 | Manual acceptance | the checklist below signed per item by the named acceptance owner | operator |

## 2. Running the automated UAT driver

```bash
# against a running staging stack (default http://localhost:8000):
scripts/uat.sh http://localhost:8000/api/v1
# exit code 0 only when every automated check passes; evidence (JSON,
# SSE transcripts, per-check results + summary) lands in deploy/uat/<stamp>/
```

Every check records PASS/FAIL/SKIP with a timestamped evidence artifact
in `deploy/uat/<stamp>/`: `results.txt` (name|status|detail lines),
`summary.txt` (counts), plus the raw JSON/SSE payloads per check. A FAIL
never blocks the run's remaining checks; the exit code is the verdict.

## 3. Manual acceptance checklist (per release candidate)

Each item records: acceptance owner, date, PASS/FAIL, and the evidence
pointer (UAT stamp, CI run, or screenshot/URL).

### 3.1 Workspace + conversation
- [ ] Register a new account; verify the welcome state and quota meter.
- [ ] Login failure shows a non-leaky error; success lands in the workspace.
- [ ] Streaming conversation shows PROVISIONAL deltas that are confirmed
      only by the done frame (unverified drafts render as such).
- [ ] An out-of-corpus question renders an honest abstention (never a
      fabricated answer), with the capability panel reflecting routing.

### 3.2 Documents
- [ ] Upload a text document; verify scan + provenance recorded.
- [ ] Ask a document question; the answer carries the citation-guard
      verdict (grounded answers cite the document).
- [ ] Attach a document to a chat turn by its REAL document id; the route
      frame records the verified attachment metadata.
- [ ] Cross-tenant document references are refused.

### 3.3 Billing (sandbox only)
- [ ] The plans catalogue renders with prices and quota features.
- [ ] A sandbox subscribe creates a PENDING subscription and transaction
      with sandbox labels everywhere (never presented as real payment).
- [ ] The billing summary (admin) reconciles counts and amounts.
- [ ] NO production paid activation is possible (the readiness gate is
      closed until a review is recorded).

### 3.4 Knowledge administration (platform admin)
- [ ] Source review records sector, license reference and the
      commercial-use determination.
- [ ] Content review records the hash-bound approval; serving is closed
      until the hash matches.
- [ ] Acquisition monitoring lists due sources; a refresh beat reports
      honestly (the refusing fetcher when none is wired).
- [ ] Benchmark suites register; held-out compositions are withheld;
      contamination scans report; the qualification gate refuses
      synthetic-only evidence.

### 3.5 Languages
- [ ] Language preference selection records Twi/Ewe/Ga/Fante/Dagbani with
      the honest corpus-pending status.
- [ ] Ghanaian speech requests refuse with the declared-coverage reason
      (no fabricated capability).

## 4. UAT acceptance record

The release candidate is accepted only when the automated driver exited
0, the hosted browser suite is green on the release commit, every
manual checklist item is signed, and the evidence directory is retained
with the release record. Any FAIL item blocks the candidate; re-running
UAT after a fix produces a NEW stamp (evidence is never overwritten).
