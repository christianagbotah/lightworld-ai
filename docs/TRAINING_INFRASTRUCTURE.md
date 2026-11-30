# Model Training Infrastructure (P1-C)

`src/lightworld_ai/research/training/` is Lightworld's reproducible,
provider-independent training pipeline PREPARATION. It exists so that the
moment training budget, hardware and approved datasets align, the exact
configuration is already specified, validated, hash-pinned and testable.

**Status: NOT ACTIVATED.** No paid GPU infrastructure is used, no training
has been performed, and nothing in this package claims otherwise. Every
rendered artifact (model cards, CLI output) states that training has not
been executed.

## Components

| Component | Module | What it does |
|---|---|---|
| Open-weight model registration | `research/registry.py` + `model_registry` table | Registers base models with license records, version and immutable artifact hash; refuses unevidenced `lightworld-trained` claims |
| Licensing records | `model_registry.license_reference` | Every registered model carries a license reference |
| Dataset validation & preparation | `research/datasets.py` | Content-addressed manifests (per-item sha256 + artifact hash), versioning, provenance, permitted-use verification (TRAINING requires an approved source that permits it), integrity re-verification |
| Tokenization | `training/tokenization.py` | Tokenizer configuration (vocab size, special tokens, max sequence length, target languages incl. Twi/Ewe/Ga/Dagbani) + deterministic script-coverage statistics |
| LoRA / QLoRA configuration | `training/adapters.py` | Validated LoRA (rank/alpha/dropout/target modules/rslora) and QLoRA (4/8-bit NF4/INT4, double quantization, paged optimizers) configs + trainable-parameter estimation |
| Training configuration manifests | `training/plans.py` | `TrainingPlan`: base model id + artifact hash + parameter count, dataset id/version/hash, adapter config, hyperparameters (epochs/batch/accumulation/LR/scheduler/warmup/seed), tokenizer config; deterministic `manifest_hash()` and JSON round-trip |
| GPU memory estimation | `training/memory.py` | Formula-based estimates for full fine-tune, LoRA and QLoRA (weights, optimizer states, gradients, activation heuristic with checkpointing) - clearly labelled ESTIMATES, never measured-usage claims |
| Checkpoint management | `training/checkpoints.py` | Content-addressed checkpoint manifests (sha256), verification, retention policy (keep best + rolling last-N) |
| Evaluation & comparison | `research/evaluation.py`, `research/lumibench/`, `training/compare.py` | Bound evaluation runs (P1-A binding) + run comparison refusing cross-benchmark deltas |
| Experiment tracking | `model_registry` tables + `TrainingPlan.manifest_hash` | Experiment manifests pin dataset version, model, config and seed |
| Model cards | `training/model_card.py` | Cards with base model, license, dataset binding, bound evaluation runs, intended use, limitations, out-of-scope uses and the mandatory `Training executed: NO` line (flips only with real evidence) |
| Quantization & inference export | `training/quantization.py` | int8/int4/GGUF-Q4_K_M/NF4/AWQ/GPTQ configs, KV-cache dtype, calibration dataset requirements, export manifests traceable to the exact base artifact hash |
| CLI | `python -m lightworld_ai.research.training.plan_cli --plan plan.json` | Validates a plan manifest, prints the manifest hash, memory estimate and an honest model card draft; `--demo` shows a complete example |

## Honest constraints

1. Everything is stdlib-only: no training library is imported anywhere.
2. Memory numbers are labelled estimates produced by documented formulas;
   they are capacity-planning aids, not measurements.
3. The CLI never starts a run. Its output always contains
   `"executed": false`.
4. A future training run must: reference an approved TRAINING dataset
   (which requires a verified source permitting training - none exists
   today), pin the exact base artifact hash, and record checkpoints with
   content hashes. Model cards may only state `Training executed: YES` when
   bound artifacts and evaluation runs exist.
5. Paid GPU infrastructure is not activated by this repository. No GitHub
   minutes were purchased and no production runners were installed.

## DIRECTIVE 009 Task 1 — dataset split binding + contamination detection

`research/training/integrity.py` (new):

* **Immutable split binding** — the approved train/validation/test
  assignment is hashed canonically (per-split sorted ordinals, compact
  sorted-keys JSON) into `dataset_splits_sha256`, recorded in the
  validated training manifest and re-verified at BOTH the submission
  gate (genuine backends require the field, well-formed) and at begin()
  (the shipped payload must hash to the binding). The items-only
  `dataset_artifact_sha256` could not detect a split swap; the binding
  closes that hole: moving an evaluation item into training now refuses
  execution (`splits binding mismatch`, fail-closed).
* **Cross-boundary contamination detection** — duplicates
  (sha256-identical) and near-duplicates (combined word-set + word-shingle
  Jaccard >= 0.8, case/punctuation normalization included) crossing
  train/validation/test boundaries are detected before any token is
  trained on; execution refuses with the contamination records (kind,
  both ordinals + splits, similarity, previews). Same-split repetition
  is not contamination (no evaluation leakage).
* `TrainingPlan` carries `dataset_splits_sha256` (optional at plan
  drafting; required by the execution gates for genuine jobs).
