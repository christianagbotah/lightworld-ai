# Lumi Lab v1 — independent research track
2026-11-29. Isolated from Z.ai's P0/P1 code to avoid parallel edits.
No paid compute, no approved real data or trained commercial model.

## Model shortlist
Start with a stable comparison rather than chasing release names:
- Qwen3-4B and Qwen3-8B, Apache-2.0 per publisher: https://huggingface.co/Qwen/Qwen3-4B and https://huggingface.co/Qwen/Qwen3-8B
- Qwen3.5-4B and Qwen3.5-4B-Base, Apache-2.0 per publisher, multimodal architecture; verify training/serving compatibility: https://huggingface.co/Qwen/Qwen3.5-4B and https://huggingface.co/Qwen/Qwen3.5-4B-Base
- Gemma 3 4B IT, comparator only pending commercial terms review: https://huggingface.co/google/gemma-3-4b-it
- SmolLM2-135M-Instruct, Apache-2.0, pipeline smoke baseline only: https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct

No winner chosen before measured Ghana evaluation. Pin revision, weight hashes, tokenizer and library versions before download/run. Compare original instruct model with RAG, then LoRA adaptation with and without RAG. Base and instruct checkpoints answer different research questions. A 4B model's BF16 weights alone are about 8 GB (decimal); 8B about 16 GB; 4-bit nominal weights about 2/4 GB, not including metadata, vision components, KV cache, activations or runtime. 16–24 GB VRAM is a planning target for constrained 4B adaptation experiments, not a guarantee. No model download to the shared VPS.

## Data discovery
sources.json records discovery metadata only. No document ingested. All candidate uses default denied until dataset-specific rights, privacy and reviewer evidence are recorded. Ghana Open Data FAQ describes ODC-BY with exceptions; do not apply blanket permission. GhanaNLP's catalog states each dataset/model has separate terms. Inspect data rights, third-party origin, redistribution, commercial training, consent and PII for each artifact. Preserve document version/effective dates and supersession. Human experts and native speakers must review factual and language evaluation.
- https://data.gov.gh/faq
- https://github.com/GhanaNLP/ghanaian-nlp-datasets-models

## Benchmark
Public development smoke suite, not a hidden evaluation or Ghana expertise certification. Original hypothetical calculations and evidence-constrained prompts, no claims about current Ghana regulations. Exact match is deliberately narrow: only short numeric/choice/ABSTAIN responses. Run with same prompt/decoding across candidates. Report per-domain scores; no fabricated scores for unrun models.
```sh
python3 research/lumi_lab/v1/bench.py validate
python3 research/lumi_lab/v1/bench.py self-test
python3 research/lumi_lab/v1/bench.py prompts > prompts.jsonl
python3 research/lumi_lab/v1/bench.py score predictions.jsonl
```
Predictions JSONL: one object per case, fields id and answer; missing cases count as failures; unexpected/duplicate IDs rejected. Self-test exercises the scorer with known answers, NOT an inference result. Store real run manifests separately: exact weight hash, dataset hash, prompt template, decoding seed/settings, runtime, latency, peak memory and errors. Do not put confidential held-out cases in public dev artifacts.

## Next gates
1. License/privacy approval per actual artifact; versioned factual sources, sector expert and native-speaker review.
2. Collect independently authored held-out sets (not in training, not this public suite); split by document/topic family and detect duplicates; evaluate citation entailment, abstention, privacy and safety; manually adjudicate long-form cases.
3. Run baseline on isolated CPU/GPU with approved resources; report accuracy and latency by sector/language; no commercial promotion from smoke data.
4. Compare RAG vs LoRA with held-out test; only promote exact evaluated checkpoint with verified rights and safety.
5. Expand language benchmark with Twi, Ewe, Ga reviewers; medical/legal/tax answers require dated authoritative sources.

## Experiment LUMI-SMOKE-001 (executed)
Ran train_smoke.py in ChatGPT's isolated CPU environment (not the VPS), using preinstalled PyTorch 2.10.0+cpu. Output is train_smoke_result.json. SHA-256 of committed script checked against captured execution hash. Randomly initialized 18,125-parameter causal transformer, 160 optimizer steps on 80 generated addition strings; 20 disjoint ordered-pair examples reserved for evaluation. Held-out next-token loss fell 2.583025 -> 0.964055; train exact answer 60/80, held-out exact answer 0/20. Training mechanics exercised; generalization failed. This is not a Ghana language model, not a Qwen run, and not an acceptable model for any production use. No checkpoint persisted, no GPU or external data used. Reproduce in isolated environment with the recorded PyTorch version by running python research/lumi_lab/v1/train_smoke.py; numerical differences across platforms are possible. Do not tune against this test set; use a fresh held-out set for subsequent experiments. The next meaningful model experiment is a pinned upstream instruct baseline, not scaling this toy.

## Offline baseline runner
baseline.py supports the text-only SmolLM2 and Qwen3 candidates. The Qwen3.5 multimodal path needs a separate processor/model implementation; not supported here. Provide a materialized local snapshot and a separately reviewed JSON manifest containing model_id, full 40-hex upstream revision, license (Apache-2.0) and files (relative paths mapped to SHA-256). Obtain and verify artifact hashes against the publisher through a trusted download process; the local integrity check alone does not prove publisher authenticity or licensing. No symlinks, unexpected files, pickle or remote code are accepted. Runtime needs PyTorch and compatible Transformers installed in an isolated environment; pin exact versions in the run environment. Use --verify-only first, then --output result.json --device cpu or cuda. Greedy decode, 24 output tokens by default, all responses recorded without rewriting; strict scorer may penalize verbose but correct answers. No genuine model was executed in this increment: isolated runtime lacks Transformers, network DNS access and cached weights; shared VPS remains free of model downloads. See DATA_RIGHTS_REVIEW.md for the commercial dataset restrictions.

## Data, tokenization and adaptation planning
- data_prepare.py validates synthetic-only rights metadata, exact artifact identities, normalized deduplication, and split/group isolation. It generates an integrity report, not a signed approval or cleaned training corpus. It cannot verify legal rights or detect every form of near-duplicate leakage; real data remains disabled.
- tokenizer_audit.py evaluates tokens per word/character, unknown tokens and exact NFC roundtrips using a verified local snapshot. No language quality or native-speaker approval is inferred. Fake-tokenizer unit tests are not real model measurements.
- training_plan.py records a bounded LoRA/QLoRA configuration matched to the dataset and baseline model revision/digest. It estimates nominal weight bytes only and grants neither training nor spending authority. Baseline and rights records must come from trusted verified workflows; hash matching does not authenticate self-supplied records. Actual PEFT execution, checkpoint saving and isolated GPU/CPU trials are separate pending work.
Run python3 -m unittest discover -s research/lumi_lab/v1 -v from the repository root.
