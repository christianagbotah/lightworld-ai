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

## Owner-reported generation failure — 2026-12-02

Owner screenshots demonstrated successful model loading but a failed
generation, with the original generic error hiding the worker rejection.
Inspection of pinned WebLLM 0.2.89 confirmed that the worker serializes
exceptions to strings and the client rejects with that string. The
former UI recognized only Error objects. The actual GPU failure cause
was not recoverable from the screenshot.

Runtime fix: preserve string diagnostics, genuine streamed warm-up before
ready, explicit model ID, 2048-token context and preflight token budget,
bounded token/initialization/load deadlines, restore failed drafts, and
terminate a failed or cancelled worker. Four dependency-free regression
tests (14 assertions) passed; TypeScript and production build passed.

Hosted Actions remains disabled. A resource-capped static-only VPS build
first reached its 360-second timeout after compilation and prerendering.
Second bounded attempt completed successfully (CPU quota 1 core,
memory cap 1800 MiB, no swap, peak 770.5 MiB). No weights or inference
were loaded on VPS. Artifact SHA256:
1fe79e0f31655d738ca5bd6c3212a2300997fd6c6351b95478b15297d2f78e63.
Exact runtime 6da8107087c9770fd3c06b33fe55668d07c72a05, 36 entries,
7097286 bytes; all 9 HTML asset references validated. Atomically switched
/var/www/lumi-alpha/current; retained prior 8916b40 release. No deletion.
Public preview 200; Alpha HTML and source metadata anonymous 401; Cloudflare
401 private/no-store/DYNAMIC; API 404. Auth unchanged.
Owner must reload browser, load a model, complete actual warm-up and
verify response generation. The GPU failure itself is NOT resolved or
qualified until that test succeeds. Browser Alpha stays experimental.

## Physical-device acceptance observation — 2026-12-02
Owner-provided screenshot confirms the repaired 0.6B browser runtime
completed the streamed readiness probe and returned visible text for
a user turn. This is first observed device-side generation, not a
controlled GPU benchmark. The 4B runtime remains unverified.
The generated response falsely named a fictional character as Ghana's
current president. Classified as a factual hallucination on an
unqualified, ungrounded experimental model. No live source retrieval
or model qualification was present; the warning label was visible.
Current official presidential profile:
https://presidency.gov.gh/biography/
Official press release dated 2026-11-17:
https://presidency.gov.gh/au-commission-chairperson-pays-courtesy-call-on-president-mahama/
The owner screenshot and any conversation history are not published.
Do not treat this public test observation as training data, a new
independent benchmark, or approval to ingest publisher content.
Priority: distinguish time-sensitive facts from general conversation,
refuse unverifiable current facts in disconnected mode, and integrate
permission-checked, date-aware evidence retrieval and citations before
making Ghana-specific factual accuracy claims. No per-question
hardcoded answer substitution. Retest 4B and record latency/device
diagnostics separately. Hosted Actions remains disabled.

## Offline factual safety and basic calculation — 2026-12-02
Runtime dbf26cd implements conservative offline request gating. The
platform refuses unsupported factual questions before any model call;
current/sensitive fact keywords are denied even in otherwise allowed
tasks. The limited allowlist covers simple greetings, creative writing,
code prompts and explicitly supplied text transformations. This is a
heuristic, not comprehensive intent classification or truth verification:
mixed requests and unseen phrasing can be misclassified. Unsupported
non-factual requests can also be refused. Allowed model responses remain
unverified. Historical unverified answers are excluded from new model
context; follow-up conversation context is temporarily unavailable.
Prior local history stays visible and is not silently deleted.

A separate exact BigInt tool supports one bounded two-integer operation
(add, subtract, multiply, divide), reduced fractions and division-by-zero
refusal. No eval, model generation, word-problem or financial verification
claim. Policy and arithmetic responses are labeled platform-authored;
both work without a loaded model.

30 targeted Bun tests (52 assertions), production type/lint/build passed.
Actions remains disabled. Static-only build used existing locked
dependency workspace with resource caps; no model weights loaded on VPS.
Artifact SHA256 b374bfd300a247161e468ce67029881579091a3d777631743850593c815a5acf;
36 entries, 7100985 bytes, 9 verified HTML asset references. Atomically
switched protected Alpha to dbf26cdad1b6395005957b11c687d8cde3c8833c.
Origin / 200, Alpha routes 401 anonymous, /api/v1/health 404,
Cloudflare Alpha 401. Auth unchanged. Previous 6da8107 retained for
rollback. Old inactive 8916b40 moved (not deleted) to root-only temporary
recovery storage outside active releases, leaving two release directories.
No claim of actual user-device retest, full E2E or source-grounded facts.
