# LLAMACPP-PERF-001 - llama.cpp runtime measurements

Executed: 2026-12-01T01:52:12.300350+00:00
Model: qwen3-4b-gguf-q4km (artifact 3b1d96e3e47efb8b...)

## Environment
Constrained rehearsal sandbox: 2 vCPU, 3.9 GiB RAM, 4 GiB cgroup;
q8_0 KV cache, bounded batch buffers (256). Every number below is
measured on this host with the recorded argv - NOT comparable to
production-class hosts.

## Long-response generation

| run | prompt tokens | generated tokens | first delta (s) | total (s) | decode tok/s |
|---|---|---|---|---|---|
| 26 | 512 | 1.448 | 120.324 | 4.307 |
| 20 | 512 | 0.817 | 115.733 | 4.455 |
| 19 | 512 | 0.785 | 114.346 | 4.509 |

## Larger contexts

| target | prompt tokens | prefill+first delta (s) | total (s) |
|---|---|---|---|
| 135 | 135 | 4.104 | 10.654 |
| 445 | 445 | 11.796 | 18.341 |
| 817 | 817 | 19.378 | 26.569 |

## Sustained concurrency

- 2 concurrent clients x 60.0s against a 2-slot server
- requests completed: 6
- tokens generated: 384
- aggregate decode rate: 5.186 tok/s

## Resource consumption

- long_response: RSS min/max 2993760/3084116 KiB, VmHWM 3084116 KiB
- larger_contexts: RSS min/max 2991940/3029712 KiB, VmHWM 3031492 KiB
- sustained_concurrency: RSS min/max 2991464/3010188 KiB, VmHWM 3010188 KiB
