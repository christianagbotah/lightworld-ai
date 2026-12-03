# Independent execution — D014 snapshot 7b98e98

2026-12-03. Dedicated standard GitHub-hosted CPU jobs, no Central CI
or VPS training. Snapshot 7b98e984776c03454b03903de3e63144f775acdc.
Frozen source hashes recorded before dispatch; no change to the suites,
expected answers, rubric or gates. Z.ai's working branch remains untouched.
LUMI-EVID-002 uses deterministic synthetic fixtures and a real chat
pipeline, not a trained model. LUMI-MATH-003 uses the already verified
publisher GGUF/llama.cpp CPU route with its own frozen runner.
Keep failure evidence; execution does not qualify a model.
Six offline v3 test functions independently passed. Foundation 47097110836
failed browser abstention wording at tests/browser/test_browser_e2e.py:199;
old workflow 47097110737 executed v1, not v3.
Both remain unqualified pending actual evidence and review.
