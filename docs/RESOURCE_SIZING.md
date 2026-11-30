# Lightworld AI — Resource Sizing Runbook

**Status: staging/production sizing guidance.** The sizing model is
executable (`scripts/resource_sizing.py`), versioned
(`sizing-2026-11-30`), and honest: every disabled capability contributes
ZERO to the budget and is listed as disabled — an unavailable capability
is never sized and never claimed (DIRECTIVE 009 Task 7).

---

## 1. Running the sizing calculator

```bash
# Human-readable table (default: Qwen3-1.7B local inference + 1 training
# worker, no media adapters):
python scripts/resource_sizing.py

# Machine-readable report (JSON) for deployment planning records:
python scripts/resource_sizing.py --json > deploy/resource-sizing.json

# Alternate configurations:
python scripts/resource_sizing.py --weights-gib 0        # deterministic dev provider
python scripts/resource_sizing.py --weights-gib 8.4      # Qwen3-4B BF16
python scripts/resource_sizing.py --training-workers 0    # no training on the host
python scripts/resource_sizing.py --media-adapter-count 2 # OCR + one more adapter
```

## 2. The sizing model (per component)

| Component | CPU threads | RAM | Disk | Rationale |
|---|---|---|---|---|
| postgresql-17 | 1.0 | 1.5 GiB | 10 GiB | OLTP for the platform schema; shared buffers + working set; DB + WAL growth between backups |
| api (fastapi + uvicorn) | 1.0 | 1.0 GiB | 2 GiB | One non-root API worker: app, SQLAlchemy pools, request buffers |
| web (next.js standalone) | 0.5 | 0.5 GiB | 1 GiB | The workspace UI server |
| local-open-weight-inference | 2.0 | weights + 2.0 GiB | weights x2 | Weights resident in RAM + runtime + activation headroom; weights + checkpoint copies on disk. Disabled (0) with the deterministic development provider |
| training-workers (per worker) | 1.0 | 1.5 GiB | 5.0 GiB | Isolated single-job worker processes with private workdirs (checkpoints, adapter exports) |
| media-adapter-runtimes (per adapter) | 0.5 | 1.0 GiB | 2.0 GiB | Local open-weight media adapters; unprovisioned adapters cost nothing |
| headroom | — | +30% on totals | +30% on totals | Burst traffic, migration locks, backup compression overlap. The margin is stated explicitly, never silently inflated |

### Default configuration (Qwen3-1.7B BF16 local inference, 1 training worker)

```
MINIMUM:     5.5 CPU threads,  9.9 GiB RAM, 24.8 GiB disk
RECOMMENDED: 7.15 CPU threads, 12.87 GiB RAM, 32.24 GiB disk  (+30% margin)
```

A 4-core/8 GiB host is sufficient ONLY for the deterministic
development provider (`--weights-gib 0`): the local inference option
requires the weights to be resident and is sized from the operator's
DECLARED weights size, never from an assumed GPU. No GPU is purchased
or assumed anywhere in this model.

## 3. Operator rules

1. **Size from the deployment configuration** — the calculator's
   parameters must match the `.env.staging` values that will actually
   run (`chat_provider`, `payment_provider`, training worker count,
   provisioned media adapters).
2. **Disabled = zero = honest** — every component the configuration
   disables is listed in `disabled_capabilities`; the release record
   must never claim a capability that was not sized AND provisioned.
3. **Keep the 30% margin** — the recommended figures are the minimum
   production floor; sizing below them removes the safety margin that
   migrations, backups and traffic bursts rely on.
4. **Disk includes growth** — the database and document-store budgets
   are between-backup growth budgets; long-retention deployments scale
   them with retention policy, not with this baseline.
5. **Re-run at every release candidate** — the sizing report is
   evidence for the release record (see docs/UAT.md) and is versioned
   by the model version stamped in every report.
