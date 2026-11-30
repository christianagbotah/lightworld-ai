#!/usr/bin/env python3
"""Lightworld AI resource sizing calculator (DIRECTIVE 009 Task 7).

Computes the honest resource budget for a staging/production stack from
the deployment CONFIGURATION: per-component CPU, RAM and disk
requirements, totals, and explicit warnings for every capability that is
disabled on the given configuration (a disabled capability contributes
zero resource requirements - it is not "sized" and must not be claimed).

The sizing model is deliberately conservative and versioned:
  * SIZING_MODEL_VERSION is recorded in every report so an operator can
    tell which model produced a budget.
  * Every component entry cites WHY it needs what it needs (weights
    size, working-memory multiplier, runtime overhead).
  * The local open-weight inference option is sized from the operator's
    declared weights size (default: Qwen3-1.7B BF16, ~3.4 GiB weights +
    runtime + activation headroom) - never from an assumed GPU.

Usage:
    python scripts/resource_sizing.py [--json] [--weights-gib N]
        [--training-workers N] [--media-adapter-count N]
"""
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, field

SIZING_MODEL_VERSION = "sizing-2026-11-30"


@dataclass
class ComponentBudget:
    component: str
    enabled: bool
    cpu_threads: float
    ram_gib: float
    disk_gib: float
    rationale: str
    notes: list[str] = field(default_factory=list)


def default_component_budgets(
    *,
    weights_gib: float,
    training_workers: int,
    media_adapter_count: int,
) -> list[ComponentBudget]:
    """The per-component sizing model for one deployment configuration."""
    budgets: list[ComponentBudget] = [
        ComponentBudget(
            component="postgresql-17",
            enabled=True,
            cpu_threads=1.0,
            ram_gib=1.5,
            disk_gib=10.0,
            rationale=(
                "OLTP workload for the platform schema (~17 tables); RAM "
                "covers shared_buffers + working set for staging volumes, "
                "disk covers database + WAL growth between backups."
            ),
        ),
        ComponentBudget(
            component="api (fastapi + uvicorn)",
            enabled=True,
            cpu_threads=1.0,
            ram_gib=1.0,
            disk_gib=2.0,
            rationale=(
                "The API process (one uvicorn worker, non-root container); "
                "RAM covers the app, SQLAlchemy pools and request buffers."
            ),
        ),
        ComponentBudget(
            component="web (next.js standalone)",
            enabled=True,
            cpu_threads=0.5,
            ram_gib=0.5,
            disk_gib=1.0,
            rationale=(
                "The Next.js standalone server serving the workspace UI."
            ),
        ),
        ComponentBudget(
            component="local-open-weight-inference",
            enabled=weights_gib > 0,
            cpu_threads=2.0,
            ram_gib=round(weights_gib + 2.0, 2) if weights_gib > 0 else 0.0,
            disk_gib=round(weights_gib * 2.0, 2) if weights_gib > 0 else 0.0,
            rationale=(
                "CPU inference for the locally served open weights: weights "
                "resident in RAM (+ runtime + activation headroom), and "
                "weights + checkpoint copies on disk. Sized from the "
                "operator-declared weights size (default Qwen3-1.7B BF16)."
            ),
            notes=[
                "disabled on this configuration: chat_provider is the "
                "deterministic development provider (weights_gib=0)"
            ]
            if weights_gib <= 0
            else [],
        ),
        ComponentBudget(
            component="training-workers",
            enabled=training_workers > 0,
            cpu_threads=float(training_workers) * 1.0 if training_workers else 0.0,
            ram_gib=float(training_workers) * 1.5 if training_workers else 0.0,
            disk_gib=float(training_workers) * 5.0 if training_workers else 0.0,
            rationale=(
                "Isolated single-job worker processes; each carries its own "
                "workdir (checkpoints, exports) and the genuine-ai ML "
                "runtime when the backend is the torch/peft stack."
            ),
            notes=[
                "disabled: no training workers on this configuration"
            ]
            if training_workers <= 0
            else [],
        ),
        ComponentBudget(
            component="media-adapter-runtimes",
            enabled=media_adapter_count > 0,
            cpu_threads=0.5 * media_adapter_count if media_adapter_count else 0.0,
            ram_gib=1.0 * media_adapter_count if media_adapter_count else 0.0,
            disk_gib=2.0 * media_adapter_count if media_adapter_count else 0.0,
            rationale=(
                "Local open-weight media adapters (OCR/speech/vision) sized "
                "per provisioned adapter; disabled adapters cost nothing "
                "(honesty: unavailable capabilities are not sized)."
            ),
            notes=[
                "disabled: no media adapters provisioned on this "
                "configuration (registry stays empty by default)"
            ]
            if media_adapter_count <= 0
            else [],
        ),
        ComponentBudget(
            component="headroom (30% safety margin)",
            enabled=True,
            cpu_threads=0.0,
            ram_gib=0.0,
            disk_gib=0.0,
            rationale=(
                "Applied as a multiplier on the TOTALS (not a component): "
                "burst traffic, migration locks, backup compression "
                "overlaps. Production sizing must keep this margin."
            ),
        ),
    ]
    return budgets


def size_stack(
    *,
    weights_gib: float,
    training_workers: int,
    media_adapter_count: int,
) -> dict[str, object]:
    """Compute the full sizing report for one configuration."""
    budgets = default_component_budgets(
        weights_gib=weights_gib,
        training_workers=training_workers,
        media_adapter_count=media_adapter_count,
    )
    enabled = [b for b in budgets if b.enabled and b.component != "headroom"]
    cpu_total = sum(b.cpu_threads for b in enabled)
    ram_total = sum(b.ram_gib for b in enabled)
    disk_total = sum(b.disk_gib for b in enabled)
    safety = 0.30
    return {
        "sizing_model_version": SIZING_MODEL_VERSION,
        "configuration": {
            "local_open_weight_inference": weights_gib > 0,
            "weights_gib": weights_gib,
            "training_workers": training_workers,
            "media_adapter_count": media_adapter_count,
        },
        "components": [
            {
                "component": b.component,
                "enabled": b.enabled,
                "cpu_threads": b.cpu_threads,
                "ram_gib": b.ram_gib,
                "disk_gib": b.disk_gib,
                "rationale": b.rationale,
                "notes": b.notes,
            }
            for b in budgets
        ],
        "totals": {
            # The safety margin applies to the totals, stated explicitly
            # (never silently inflated): recommended = minimum * 1.30.
            "cpu_threads_minimum": round(cpu_total, 2),
            "ram_gib_minimum": round(ram_total, 2),
            "disk_gib_minimum": round(disk_total, 2),
            "cpu_threads_recommended": round(cpu_total * (1 + safety), 2),
            "ram_gib_recommended": round(ram_total * (1 + safety), 2),
            "disk_gib_recommended": round(disk_total * (1 + safety), 2),
            "safety_margin": safety,
        },
        "disabled_capabilities": [
            b.component for b in budgets if not b.enabled
        ],
    }


def _render_table(report: dict[str, object]) -> str:
    lines: list[str] = []
    lines.append(
        f"Lightworld AI resource sizing ({report['sizing_model_version']})"
    )
    lines.append("=" * 64)
    lines.append(
        f"{'component':32} {'cpu':>5} {'ram_gib':>9} {'disk_gib':>9}  enabled"
    )
    for component in report["components"]:
        lines.append(
            f"{component['component']:32} {component['cpu_threads']:>5} "
            f"{component['ram_gib']:>9} {component['disk_gib']:>9}  "
            f"{component['enabled']!s:>7}"
        )
    totals = report["totals"]
    lines.append("-" * 64)
    lines.append(
        f"MINIMUM:    cpu {totals['cpu_threads_minimum']} threads, "
        f"RAM {totals['ram_gib_minimum']} GiB, "
        f"disk {totals['disk_gib_minimum']} GiB"
    )
    lines.append(
        f"RECOMMENDED (+30% margin): cpu {totals['cpu_threads_recommended']} "
        f"threads, RAM {totals['ram_gib_recommended']} GiB, "
        f"disk {totals['disk_gib_recommended']} GiB"
    )
    disabled = report["disabled_capabilities"]
    if disabled:
        lines.append(
            "DISABLED (not sized - never claimed): " + ", ".join(disabled)
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="lightworld-resource-sizing",
        description="Compute the staging/production resource budget.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit the machine-readable sizing report as JSON",
    )
    parser.add_argument(
        "--weights-gib",
        type=float,
        default=3.4,
        help=(
            "size of the locally served open weights in GiB (default 3.4 "
            "= Qwen3-1.7B BF16; 0 disables local inference sizing)"
        ),
    )
    parser.add_argument(
        "--training-workers",
        type=int,
        default=1,
        help="isolated training worker processes to size (default 1)",
    )
    parser.add_argument(
        "--media-adapter-count",
        type=int,
        default=0,
        help="provisioned local media adapters (default 0: none)",
    )
    args = parser.parse_args(argv)

    report = size_stack(
        weights_gib=max(0.0, args.weights_gib),
        training_workers=max(0, args.training_workers),
        media_adapter_count=max(0, args.media_adapter_count),
    )
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(_render_table(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
