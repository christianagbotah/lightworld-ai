# Owner-only browser Alpha

The shared VPS failed the capacity gate (4 CPUs, load 11.60, swap full,
5.3 GiB available RAM, 50 GB free disk). Do not install model weights or
serve inference on it. This independent Alpha uses static HTTPS assets
and actual WebLLM 0.2.89 inference on the visitor's WebGPU device.
Explicit load/download consent, bounded prompts and generated tokens,
worker termination, local history and clearly unverified response labels.
No simulated inference; no backend, payment, accounts or document upload.
The production workspace remains unchanged.

Pinned MLC conversion repositories:
- mlc-ai/Qwen3-4B-q4f16_1-MLC at a5c9fab855e3ccbdfed2e7e69683d75f30332161.
- mlc-ai/Qwen3-0.6B-q4f32_1-MLC at 9b4f0b05b08c692ea86fe151ea878406ad22f428.
- binary-mlc-llm-libs at 5b7251f3bdce957be2a7bf73a6f6c560d9874df4.
The original Qwen models declare Apache-2.0. Conversion repository
metadata did not declare a separate license; private experimentation
only, no redistribution of weights, no commercial release approval.
Pinned revision is not independently verified artifact equivalence.
Actual WebGPU inference must be tested on a compatible physical device.
The hosted UI smoke test does not load weights or certify inference.

Access: isolated /alpha/ location, unique HTTP Basic Auth, no cache,
restrict external connections to artifact publishers; no server-side
prompt processing. History is browser-local, not a secure account store.
The public visual preview stays at /. Server-backed Alpha remains
blocked by capacity, model qualification and host approval.

## Hosted verification and owner deployment — 2026-12-02

Runtime commit 8916b40c6ea4aea6f3973fe57722a56873c2ea53.
Foundation CI 46873712266 and dedicated browser Alpha build/smoke
46873712192 passed. Artifact SHA256:
6739c99c613d6152a3fa739f3bd2c4c1c240100b13c5a832b4c1515a0449a35c.
Validated archive paths, types, size, checksum and source identity;
deployed only static assets (6.9 MiB) under /var/www/lumi-alpha.
Nginx HTTPS /alpha/ route requires Basic Auth for HTML and all assets;
unauthenticated origin and Cloudflare edge returned 401, with private
no-store caching. Public preview returned 200, API returned 404.
CSP permits only specified artifact-publisher connections and WebAssembly;
no server inference, external API or model weights on the VPS.

The password verifier starts empty: no login is accepted until the
owner provisions a unique password locally via the root terminal.
Use OpenSSL's interactive SHA-512 crypt password prompt; do not put a
password on a command line, in source, chat, logs or public CI.
The verifier is root:nobody mode 0640 in the Nginx configuration
directory. No plaintext password is retained. Do not weaken permissions
or remove authentication to bypass setup. Owner must verify successful
authenticated access and actual WebGPU model download/generation. The
hosted smoke test did not load model weights or execute GPU inference.
