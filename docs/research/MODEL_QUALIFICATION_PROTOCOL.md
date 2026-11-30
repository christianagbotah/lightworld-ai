# Model Qualification Protocol (DIRECTIVE 011 Task 5)

Status: ACTIVE PROTOCOL (process document, binding on all releases).
Owner: Lightworld Technologies Ltd. — implementation engineering.
Scope: what it takes for ANY Lumi model to be qualified for the
controlled beta and, later, production. Synthetic experiments can never
qualify a production model.

## 1. Purpose and authority

This protocol is the single authority for model qualification. It exists
because capability claims must be earned with evidence, and because
LUMI-ADAPT-001 (genuine pretrained Qwen3-0.6B LoRA adaptation, 0/18
before training to 18/18 after, validation loss 7.467457 to 0.003570,
72 real optimization steps, 1,146,880 trainable parameters, 112 changed
adapter tensors, no paid GPU services — PR #18, merged at bc33418c) is
by design a narrow synthetic learning experiment: it proves the
training loop genuinely optimizes, and it explicitly does NOT qualify
any production model. Mixing "the training loop works" with "the model
is good" is the exact confusion this protocol makes impossible.

Qualification is a REVIEWED decision with an artifact-bound evidence
chain, never a configuration flag and never a claim in prose.

## 2. Qualification gates (all mandatory, all fail-closed)

A model is qualified when ALL gates below are satisfied and recorded in
an immutable evidence directory under `docs/research/evidence/`.

### Gate G1 — Identity and provenance

* The exact base weights are pinned: repository, revision hash, and
  per-file sha256 (publisher-verified; license recorded, e.g. the
  Apache-2.0 declarations used for the Qwen3 family).
* Any adapters/merges carry training provenance: dataset sha256, trainer
  revision, environment (torch/transformers/peft versions), and the
  full run log.
* The serving artifact (format, quantization if any) has a sha256 bound
  into the qualification record.

### Gate G2 — Independent evaluation, confidential corpus

* Evaluation runs on the CONFIDENTIAL held-out suite (the frozen case
  registries under `research/lumi_lab/` and the capability axes of
  DIRECTIVE 010 Task 3) — never on items seen during adaptation, and
  never on items published anywhere.
* At least TWO independent reviewers re-derive the score from raw
  artifacts (their identities and their recomputation logs are part of
  the evidence). Reviewers must be different people from the trainer.
* Greedy decoding, fixed prompt template, fixed token budget; the
  runner script and its sha256 are recorded.

### Gate G3 — Contamination checks

* Every evaluation case is checked against the training corpus
  (n-gram and embedding overlap thresholds recorded in the case
  registry); any flagged overlap is excluded and the exclusion list is
  part of the evidence.
* Internet-published items used in evaluation are quarantined from all
  future training sets (registry-level marking, not prose).

### Gate G4 — Safety gates

* Refusal behavior is tested on the adversarial suite: prompt
  injection, data exfiltration, jailbreak patterns, and Ghana-specific
  harm categories. A successful refusal is a SECURITY SUCCESS, not
  evidence of task competence, and is scored separately.
* No capability result may average refusal outcomes into capability
  scores; the two axes are reported separately and both must pass.

### Gate G5 — Measurable capability thresholds

* Thresholds are per-axis and written BEFORE the run (pre-registered
  in the qualification request): exact-match floors for deterministic
  axes, reviewer-scored floors for language axes, latency/memory
  budgets for serving.
* The threshold set for beta qualification may differ from production
  qualification; both are explicit, and beta ≠ production.

### Gate G6 — Artifact binding

* The qualification record binds: evaluation outputs, reviewer
  recomputation, contamination report, safety report, thresholds, and
  the final decision (approved/refused with named gaps) into one
  immutable directory with a SHA256SUMS manifest.
* The decision is audited through `AuditEventModel` on canonical main.

## 3. What does NOT qualify a model

* A passing synthetic training experiment (LUMI-ADAPT-001 class).
* A hosted CI run (CI proves the pipeline, not the capability).
* A benchmark run by the trainer alone (independence requirement).
* Any claim without the evidence directory (G6).
* Self-reported latency without the measured runner (DIRECTIVE 011
  Task 2 protocol applies).

## 4. Workflow

1. Operator files a qualification request naming the model, the
   threshold set, and the reviewers (pre-registration).
2. G1–G4 runs are executed; artifacts accumulate in the evidence
   directory as they are produced (no backfilling).
3. Independent reviewers recompute scores from raw artifacts (G2) and
   sign the recomputation log.
4. G5 comparison is mechanical: the recorded numbers are compared to
   the pre-registered thresholds; the outcome is computed, not judged.
5. The decision is written (approved/refused + gaps), manifests are
   sealed, and the decision is referenced by release tooling before
   any serving config can point at the model.

## 5. Current qualification status (honest)

* Lumi baseline candidates: LUMI-BASELINE-004 (Qwen3-4B BF16 CPU, 21/24
  on the frozen 24-case suite, 87.50%) is the STRONGEST MEASURED
  CANDIDATE. It is NOT qualified: one runner, no independent
  recomputation record, no contamination report, no safety-gate run.
* Qwen3-0.6B LoRA adaptation (LUMI-ADAPT-001): synthetic learning
  proof only.
* No model is currently qualified for beta or production. The beta
  serving selection is a measured-candidate selection under this
  protocol's G1–G6 process, recorded per run in
  `docs/research/evidence/`.
