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

## Executed results, 2026-12-03
Hosted run 47124314500 retained both measured results. Frozen hashes and
Math 003 aggregate recomputation verified independently. Evidence 002
passed 9/10, not qualified. Math 003 direct 3/24 answerable and 6/6 missing;
assisted 11/24 answerable and 0/6 missing. Five wrong arithmetic-verified
answers, five operand conflicts; demonstration 5/6. Closure recount
missed none, but overall research gate failed. No retuning or promotion.
Raw synthetic evidence retained in the corresponding evidence directories.
