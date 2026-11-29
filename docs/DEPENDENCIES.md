# Dependencies, licenses and security audit record

Recorded: 2026-11-29 (UTC+8). Audit tool: `pip-audit 2.10.1` (OSV/PyPIAdvisory DB), audited against the pinned runtime set in `requirements.txt`.

## Result after remediation

```
$ pip-audit -r requirements.txt
No known vulnerabilities found
```

The initial pin set produced **30 advisories in 3 packages** (pyjwt 2.12.1,
pydantic-settings 2.13.1, starlette 0.50.0 via fastapi 0.128.0). All three
packages were upgraded to patched releases and the audit now reports zero
known vulnerabilities for the pinned runtime set.

## Pinned runtime dependencies

| Package | Version | License | Role in system |
|---|---|---|---|
| fastapi | 0.165.0 | MIT | Authoritative HTTP API framework |
| starlette (transitive) | 1.10.0 | BSD-3-Clause | ASGI foundation for FastAPI |
| uvicorn | 0.44.0 | BSD-3-Clause | ASGI server for local/production serving |
| pydantic | 2.14.4 | MIT | Request/response validation |
| pydantic-settings | 2.16.3 | MIT | Environment configuration with fail-closed rules |
| SQLAlchemy | 2.1.9 | MIT | ORM / data access (async) |
| alembic | 1.20.1 | MIT | Database migrations |
| psycopg[binary] | 3.3.9 | LGPL-3.0 | PostgreSQL adapter (psycopg3) |
| aiosqlite | 0.22.1 | MIT | SQLite async driver for tests/dev |
| PyJWT | 2.15.1 | MIT | JWT issue/verify (HS256) |
| argon2-cffi | 25.1.0 | MIT | Password hashing (argon2id) |
| httpx | 0.28.1 | BSD-3-Clause | Test client (ASGI) + optional external provider transport |
| email-validator | 2.3.0 | MIT | EmailStr validation |
| pypdf | 6.21.4 | BSD-3-Clause | Bounded PDF parsing (document intelligence) |
| python-docx | 1.2.0 | MIT | Bounded Word document parsing |
| lxml | 6.0.2 | BSD-3-Clause | Pinned transitive dep of python-docx (unpinned upstream bound; 6.2.1 shipped source-only and broke CI installs on 2026-11-29) |
| python-multipart | 0.31 | Apache-2.0 | Multipart upload handling |
| openpyxl | 3.1.5 | MIT | Bounded Excel parsing and spreadsheet calculation analysis |

Licenses verified via package metadata (`pip show`); all permissive
(MIT/BSD-3-Clause/Apache-2.0/LGPL-3.0). LGPL applies to psycopg (dynamically
linked, no relicensing impact for service use).

## Dev/test-only dependencies (not shipped)

pytest 9.0.2 (MIT), pytest-asyncio 1.3.0 (MIT), ruff 0.17.6 (MIT), mypy 2.4.1
(MIT), pip-audit 2.10.1 (Apache-2.0, transitively), pgserver 0.1.4 (PostgreSQL
licence binaries) for the local real-PostgreSQL integration tests.

## Vendor independence statement

- No vendor AI SDK is a dependency of this repository in any layer.
- The optional external provider (`gateway/external.py`) is an HTTP client to
  an OpenAI-compatible endpoint (typically a self-hosted open-weight inference
  server such as vLLM), activated only through explicit settings
  (`LIGHTWORLD_CHAT_PROVIDER=openai-compatible` + endpoint + key + model).
  Fail-closed validation refuses partial configuration, and the deterministic
  offline provider remains the only default.
- The default chat path performs zero network calls.

## Maintenance policy

- `pip-audit -r requirements.txt` runs in CI on every push/PR.
- Pin changes require re-running: unit suite, integration suite, mypy, ruff
  and the audit; record results here.
