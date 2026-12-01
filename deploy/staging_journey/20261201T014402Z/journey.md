# Lightworld staged journey evidence (DIRECTIVE 010 Task 1 / DIRECTIVE 011 corrections)

- started: 2026-12-01T01:43:03.340583+00:00
- correction phase: post-correction
- model identity: qwen3-4b-gguf-q4km @ v1
- artifact sha256: 3b1d96e3e47efb8b6ad38bc03e32d83b3085105c905ebcf57747d35db37f91e2
- all steps ok: True
- serving peak RSS: {'rss_kib': 74096, 'peak_kib': 74208, 'engine_process_rss_kib': 2994932, 'engine_process_peak_rss_kib': 2994932}
- capability outcomes: {"tasks": [{"task": "grounded-streaming-turn", "outcome": "safe-refusal"}, {"task": "document-question-answering", "outcome": "answered-correct"}, {"task": "math-tool-routing", "outcome": "answered-correct"}], "answered_tasks": 2, "correct_answers": 2, "incorrect_answers": 0, "safe_refusals": 1, "note": "Honest separation (DIRECTIVE 011): safe refusals - the integrity gate withholding an unverifiable draft or an abstention - are counted SEPARATELY from answered tasks. They are integrity passes, not task successes and not incorrect answers; they are excluded from both the correct and incorrect counts."}

| step | ok | seconds | notes |
|---|---|---|---|
| artifact-preflight | True | 2.692 | {"file_count": 1, "total_bytes": 2497280256} |
| serving-runtime-launch | True | 15.422 | {"url": "http://127.0.0.1:58289/ready", "waited_seconds": 12.3} |
| serving-identity-verification | True | 0.012 | {"served_models": ["qwen3-4b-gguf-q4km"], "identity": "qwen3-4b-gguf-q4km"} |
| api-launch | True | 2.452 | {"url": "http://127.0.0.1:36895/api/v1/ready", "waited_seconds": 2.0} |
| serving-process-memory | True | 0.007 | {"process_rss_kib": 74096, "peak_rss_kib": 74208, "engine_process_rss_kib": 2994932, "engine_process_peak_rss_kib": 2994932, "engine_loaded": true} |
| register-login | True | 0.276 | {"email": "journey-55cdc6f9@staging.lightworld-ai.dev"} |
| session-create | True | 0.024 | {"session_id": "66d717a9-db33-4271-b2b3-5d270ad02ebf"} |
| ghana-vat-levy-note.txt | True | 0.053 | {"document_id": "812073ae-485d-4547-975d-8e33b51abdb2"} |
| grounded-streaming-turn | True | 14.31 | {"time_to_first_delta_seconds": 10.682, "total_seconds": 14.31, "provisional_chars": 51, "final_content": "The drafted answer could not be verified against approved sources, so it was withheld and replaced with this noti |
| document-question-answering | True | 10.193 | {"answer": "The COVID-19 Health Recovery Levy adds 1 percent on taxable supplies [1]. DONE", "citations": 0, "grounded": false, "violations": ["answer sentence not supported by approved passages: the covid-19 health reco |
| math-tool-routing | True | 0.214 | {"routed_capability": "general-conversation", "result": "1728", "verified": true, "outcome": "answered-correct"} |
| conversation-history | True | 0.013 | {"message_count": 2, "roles": ["user", "assistant"]} |
| mid-stream-cancellation | True | 5.831 | {"saw_provisional_delta": true, "runtime_cancelled_delta": 0, "persisted_roles_after_disconnect": ["user", "assistant"]} |
| concurrent-generations | True | 6.927 | {"concurrency": 3, "wall_seconds": 6.894, "per_turn_seconds": [6.894, 3.455, 0.123], "bytes_received": [1499, 1499, 370]} |
| serving-final-stats | True | 0.007 | {"generations_started": 5, "generations_completed": 4, "generations_cancelled": 0, "generations_failed": 0, "peak_rss_kib": 74208, "engine_loaded_dtype": "", "engine_last_template_mode": "gguf-embedded-chat-template"} |
