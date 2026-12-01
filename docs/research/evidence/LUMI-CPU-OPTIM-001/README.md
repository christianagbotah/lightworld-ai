# LUMI-CPU-OPTIM-001 — completed measured experiment

Hosted run 46463724166 at fab06bc:
https://github.com/christianagbotah/lightworld-ai/actions/runs/46463724166

Publisher Qwen3-4B Q4_K_M GGUF, immutable revision bc640142c66e1fdd12af0bd68f40445458f3869b. Verified weight digest and release archive, llama.cpp b12864, authenticated loopback server, exact parity on nine plain-text probes and rendered benchmark prompts. The publisher GGUF is not independently proven to be converted from the exact historical BF16 revision.

24 frozen public synthetic cases, 21 exact matches, zero missing. Mean elapsed generation 1.631011s, mean first visible content 1.422681s, peak server RSS 4661560 KiB (4.446 GiB). Mean per-request decoding rate 13.644940 tokens/s. Two short concurrent requests: 3.092594s wall time, 2.263472 aggregate generated tokens/s including prompt overhead. Two CPU threads, two parallel slots, total context 2048, 24 new tokens max.

Compared to earlier BF16 evidence (21/24, 35.440s, 8.022 GiB process RSS), equal observed strict score with lower observed latency and RSS. Different runtime, threads, runner and weight format; not a controlled quantization-only comparison. Very short outputs, no long-context or load-test guarantees. No Ghana language proficiency, production qualification or beta approval.

Downloaded evidence independently rescored, runner and benchmark hashes checked, probe identities and reported averages recomputed. Runtime authentication and file digests are hosted-run observations. No weights, secrets or private data retained. Earlier failed attempts remain recorded in ATTEMPTS.md.
