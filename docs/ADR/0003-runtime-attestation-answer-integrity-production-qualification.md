# ADR 0003: Runtime attestation, fail-closed answer integrity, production qualification

Status: accepted (2026-11-29, DIRECTIVE 004)
Scope: both `feat/p0-foundation-grounded-chat` (chat pipeline) and
`feat/p1-research-foundation` (research stack), on top of the P0-A/P0-B/P0-C
corrections from the first independent review.

## Context

The independent reviewer verified the DIRECTIVE 003 corrections on GitHub
but held merge approval pending four deeper integrity gaps:

1. **Evaluation attribution**: `run_eval`/`run_benchmark` accepted an
   arbitrary `model_id`, looked up registry metadata, then executed
   `app.state.chat_provider` and copied the *requested* registry hashes into
   the run's evidence. A deterministic rule-engine run could therefore be
   attributed to unrelated registered weights.
2. **Streaming answer finalization**: the chat route yielded every raw
   `DeltaEvent` before the citation guard ran, then persisted and confirmed
   the original terminal content even when the guard reported unsupported
   evidence - invalid content could be displayed/persisted merely with
   `grounded=false`. The completion flag was set after the post-commit
   yields, so a disconnect after the DB commit could create a duplicate
   interrupted marker message.
3. **Production qualification**: the production gate checked only
   `dataset.synthetic`, so a synthetic-only benchmark linked to a
   caller-labelled non-synthetic dataset could qualify for production;
   LumiBench's nested metrics were cast to float by the gate evaluator.
4. **Verification honesty**: `verify_all.sh` reported skips as non-failures,
   no genuine browser-to-FastAPI E2E existed, and the frontend had no
   dependency security audit.

## Decisions

### D1 — Runtime attestation is the only trusted executing identity (004-A)

`ChatProvider.attestation()` returns a `RuntimeAttestation` (identity,
implementation sha256, kind, version, tokenizer) produced by the runtime
itself. An evaluation run binds ONLY to the attested identity: the model
record must declare the same `runtime_identity` AND carry the same artifact
hash. The deterministic provider attests its module-source hash; the
external HTTP provider attests an EMPTY artifact hash so it can never be
bound at all. Binding verification (`research/binding.py`) runs BEFORE any
benchmark case executes and rejects (coded `BindingError`): unrelated
weights, spoofed identities, retired models, non-live datasets, malformed
hashes, mismatched experiment manifests and synthetic-benchmark-on-verified-
dataset combinations. Benchmark content hashes and scopes (synthetic-only /
mixed / verified-only) are recorded on every run.

Consequence: a deterministic provider run can now only ever be recorded
against a model record that *is* the deterministic runtime. Attributing it
to unrelated weights is structurally impossible, not merely discouraged.

### D2 — Streamed answers are provisional until the integrity gate confirms (004-C/004-D)

Delta frames are explicitly `provisional: true`. Before anything is
persisted or confirmed, the citation guard validates the FULL terminal
content (verbatim evidence support, citation validation, bounded output) and
the concatenated deltas must equal the terminal content. A rejected draft
is never finalized: the server replaces it with a platform-authored
withheld-answer notice (+ the mandatory synthetic caution when synthetic
material was involved), emits a `replaced` frame so clients withdraw the
provisional text, persists only the replacement, and audits
`chat.answer_replaced`. Clean provider abstentions are preserved. The
completion flag is set immediately after the successful DB commit, before
the first post-commit yield, so a disconnect after commit cannot create a
duplicate interrupted marker. The same evidence-validation engine grades
benchmark evaluation (both runners).

### D3 — Production promotion is disabled until independently verified (004-B)

A settings flag `production_promotion_enabled` (default **false**) gates the
production stage. Even with the flag enabled, production requires a
verified-only benchmark scope, a verified (non-synthetic) dataset, passing
VERIFIED-subset metrics (typed metric schema; nested LumiBench metrics are
projected, bookkeeping counters filtered, nothing is ever cast from a
non-numeric value), and dataset version/hash/status/rights re-checks at
decision time. Verified dataset eligibility is DERIVED from an approved
non-synthetic source, never from a caller flag; dataset versions are
immutable. An invalid promotion attempt (cross-model run, stale artifact,
gone dataset) is recorded as rejected but never mutates the legitimate
model's status; platform-level refusals do not either.

### D4 — Skipped gates are release failures (004-E)

`scripts/verify_all.sh` gains `VERIFY_STRICT=1`: missing tools
(pip-audit/bun/Playwright/Chromium), skipped PostgreSQL integration or
browser E2E, skipped production build or dependency audits FAIL the
release run. Genuine browser-to-FastAPI E2E runs a real uvicorn subprocess
and a real Chromium over loopback HTTP. The frontend dependency audit
(`bun audit`) found and fixed two real high-severity PostCSS advisories via
a `resolutions` pin.

### D5 — Research consolidation has a single authority (004-F)

The independent research line (`research/lumi_lab/v1/`, PR #3) is preserved
verbatim as standalone tools. Its verified results flow into the CENTRAL
model registry through `research/contrib.py`, which verifies the artifact's
hash chain against the preserved script before recording model, dataset and
run rows; externally executed runs are marked `external_execution` and can
never promote any model until platform-bound re-evaluation.

## Consequences

- Unbound evaluation runs are no longer creatable; legacy rows remain
  unpromotable.
- External providers can never be evaluation-bound until independently
  verified (fail-closed by empty attestation hash).
- Streaming UX stays live (provisional deltas) but unverified content is
  structurally unable to reach a finalized state.
- Enabling production promotion requires explicit operator action plus
  verified-only evidence; the flag documents the evidence checklist.
