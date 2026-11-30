# Lightworld staged journey evidence (DIRECTIVE 010 Task 1)

- started: 2026-11-30T09:24:33.689132+00:00
- model identity: HuggingFaceTB/SmolLM2-135M-Instruct @ 12fd25f77366fa6b3b4b768ec3050bf629380bac
- artifact sha256: dddd734b48baae7a629da3471e649861b018a507129700837d7b1be358b66504
- all steps ok: True
- serving peak RSS: {'rss_kib': 1056496, 'peak_kib': 1577072}

| step | ok | seconds | notes |
|---|---|---|---|
| artifact-preflight | True | 0.199 | {"file_count": 1, "total_bytes": 269060552} |
| serving-runtime-launch | True | 8.464 | {"url": "http://127.0.0.1:47375/ready", "waited_seconds": 8.3} |
| serving-identity-verification | True | 0.014 | {"served_models": ["HuggingFaceTB/SmolLM2-135M-Instruct"], "identity": "HuggingFaceTB/SmolLM2-135M-Instruct"} |
| api-launch | True | 2.342 | {"url": "http://127.0.0.1:55303/api/v1/ready", "waited_seconds": 2.0} |
| serving-process-memory | True | 0.014 | {"process_rss_kib": 1056496, "peak_rss_kib": 1577072, "engine_loaded": true} |
| register-login | True | 0.234 | {"email": "journey-3cfd634e@staging.lightworld-ai.dev"} |
| session-create | True | 0.034 | {"session_id": "0a1c7c34-5bec-44b6-b08f-73f1cff87a75"} |
| ghana-vat-levy-note.txt | True | 0.047 | {"document_id": "634d7850-e992-47c4-9914-947a0fdb899d"} |
| grounded-streaming-turn | True | 4.184 | {"time_to_first_delta_seconds": 0.792, "total_seconds": 4.183, "provisional_chars": 226, "final_content": "The drafted answer could not be verified against approved sources, so it was withheld and replaced with this noti |
| document-question-answering | True | 3.835 | {"answer": "\nThe COVID-19 Health Recovery Levy is a levy on taxable supplies.\nThe COVID-19 Health Recovery Levy is a levy on taxable supplies.\nThe COVID-19 Health Recovery Levy is a levy on taxable supplies.\nThe COVI |
| math-tool-routing | True | 0.136 | {"routed_capability": "general-conversation", "result": "1728", "verified": true} |
| conversation-history | True | 0.014 | {"message_count": 2, "roles": ["user", "assistant"]} |
| mid-stream-cancellation | True | 5.462 | {"saw_provisional_delta": true, "runtime_cancelled_delta": 0, "persisted_roles_after_disconnect": ["user", "assistant"]} |
| concurrent-generations | True | 7.986 | {"concurrency": 3, "wall_seconds": 7.939, "per_turn_seconds": [7.896, 7.908, 0.084], "bytes_received": [3692, 3692, 370]} |
| serving-final-stats | True | 0.028 | {"generations_started": 5, "generations_completed": 4, "generations_cancelled": 0, "generations_failed": 0, "peak_rss_kib": 1577072} |
