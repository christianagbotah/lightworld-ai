# Lightworld staged journey evidence (DIRECTIVE 010 Task 1 / DIRECTIVE 011 corrections)

- started: 2026-11-30T21:32:01.835604+00:00
- correction phase: post-correction
- model identity: Qwen/Qwen3-0.6B @ c1899de289a04d12100db370d81485cdf75e47ca
- artifact sha256: b3de4273a0334b1505f73cb1eb18da528b639d299263a923c979a5222cf2cbd3
- all steps ok: True
- serving peak RSS: {'rss_kib': 1074560, 'peak_kib': 1074560}
- capability outcomes: {"tasks": [{"task": "grounded-streaming-turn", "outcome": "safe-refusal"}, {"task": "document-question-answering", "outcome": "answered-correct"}, {"task": "math-tool-routing", "outcome": "answered-correct"}], "answered_tasks": 2, "correct_answers": 2, "incorrect_answers": 0, "safe_refusals": 1, "note": "Honest separation (DIRECTIVE 011): safe refusals - the integrity gate withholding an unverifiable draft or an abstention - are counted SEPARATELY from answered tasks. They are integrity passes, not task successes and not incorrect answers; they are excluded from both the correct and incorrect counts."}

| step | ok | seconds | notes |
|---|---|---|---|
| artifact-preflight | True | 1.081 | {"file_count": 1, "total_bytes": 1503300328} |
| serving-runtime-launch | True | 8.308 | {"url": "http://127.0.0.1:36385/ready", "waited_seconds": 7.2} |
| serving-identity-verification | True | 0.011 | {"served_models": ["Qwen/Qwen3-0.6B"], "identity": "Qwen/Qwen3-0.6B"} |
| api-launch | True | 2.363 | {"url": "http://127.0.0.1:46793/api/v1/ready", "waited_seconds": 2.0} |
| serving-process-memory | True | 0.006 | {"process_rss_kib": 1074560, "peak_rss_kib": 1074560, "engine_loaded": true} |
| register-login | True | 0.2 | {"email": "journey-5a41dfa5@staging.lightworld-ai.dev"} |
| session-create | True | 0.016 | {"session_id": "8c3ec450-1f52-4434-be3d-457e445bf710"} |
| ghana-vat-levy-note.txt | True | 0.052 | {"document_id": "ceb0559f-ed2b-4297-ac85-509871170100"} |
| grounded-streaming-turn | True | 2.783 | {"time_to_first_delta_seconds": 1.23, "total_seconds": 2.783, "provisional_chars": 46, "final_content": "The drafted answer could not be verified against approved sources, so it was withheld and replaced with this notice |
| document-question-answering | True | 3.591 | {"answer": "[1] The COVID-19 Health Recovery Levy adds 1 percent on taxable supplies.  \nDONE.", "citations": 0, "grounded": false, "violations": ["answer sentence not supported by approved passages: [1] the covid-19 hea |
| math-tool-routing | True | 0.133 | {"routed_capability": "general-conversation", "result": "1728", "verified": true, "outcome": "answered-correct"} |
| conversation-history | True | 0.013 | {"message_count": 2, "roles": ["user", "assistant"]} |
| mid-stream-cancellation | True | 6.145 | {"saw_provisional_delta": true, "runtime_cancelled_delta": 0, "persisted_roles_after_disconnect": ["user", "assistant"]} |
| concurrent-generations | True | 4.838 | {"concurrency": 3, "wall_seconds": 4.801, "per_turn_seconds": [0.153, 4.646, 4.763], "bytes_received": [370, 1386, 1386]} |
| serving-final-stats | True | 0.03 | {"generations_started": 5, "generations_completed": 4, "generations_cancelled": 0, "generations_failed": 0, "peak_rss_kib": 2109148, "engine_loaded_dtype": "torch.bfloat16", "engine_last_template_mode": "model-native-cha |
