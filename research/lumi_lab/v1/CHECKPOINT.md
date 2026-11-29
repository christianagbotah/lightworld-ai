# Independent research checkpoint
- [x] Candidate model shortlist with publisher model-card references.
- [x] 14 discovery-only candidate source entries; zero permitted artifacts.
- [x] Public 24-case exact-match dev benchmark and scorer; 7 tests pass.
- [x] LUMI-SMOKE-001 isolated CPU training; mechanics verified, held-out arithmetic failed (0/20).
- [ ] Review source artifact permissions and verify provenance.
- [ ] Obtain expert-reviewed Ghana factual and language evaluation; holdout separate from training.
- [ ] Pin compatible upstream model/tokenizer revisions and hashes, evaluate actual instruct baseline with isolated approved compute.
- [ ] Train Lightworld adapter only after permission-reviewed dataset and verified baseline.
- [ ] Integrate research assets with app P1 after security review; no changes to Z.ai branches.
- [ ] CI independent verification remains pending (GitHub budget); no production release.

## Baseline preparation follow-up
- [x] Offline local snapshot verification and text baseline runner, strict exact-match evaluation and run identity metadata.
- [x] Preliminary license screen of three specific Ghanaian language datasets (two commercial-use denials; one pending rights/quality review).
- [ ] Run genuine upstream weights: isolated execution environment has no Hugging Face DNS access, Transformers or cached weights; do not run model workloads on shared production VPS.
- [ ] Add separate multimodal Qwen3.5 adapter and environment lock after compatible runtime verification.

## Data and training-plan increment
- [x] Synthetic-only data manifest validation, rights metadata checks, deterministic hashes and split leakage checks.
- [x] Tokenizer audit runner with per-language metrics and fake-tokenizer regression tests.
- [x] LoRA/QLoRA experiment planner linking model snapshot, dataset and baseline benchmark, enforcing bounded settings and no spending authority.
- [x] 29 offline unit tests pass.
- [ ] Real tokenizer/PEFT execution: isolated runtime checked, torch and safetensors present; transformers, peft, datasets, HF cache absent; Hugging Face and PyPI DNS unavailable. No production VPS model workload.
- [ ] Independently approve factual sources, native-speaker samples, authentic baseline evidence and isolated training environment.
