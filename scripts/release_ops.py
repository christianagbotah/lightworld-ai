"""Inspect local image records and render an isolated staging rehearsal overlay.

No live deployment or automatic rollback. Hosted rehearsal exercises image
switches separately. Operator-supplied schema/configuration evidence is not
a signed production approval.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from release_manifest import IMAGE, SERVICES, create, read, retention_plan, switch_plan, write_new


def output(cmd: list[str]) -> str:
    return subprocess.check_output(cmd, text=True).strip()  # noqa: S603


def inspect_image(reference: str, commit: str) -> str:
    if not reference or reference.startswith("-"):
        raise ValueError("invalid image reference")
    raw = json.loads(output(["docker", "image", "inspect", "--", reference]))
    if len(raw) != 1:
        raise ValueError("image must resolve uniquely")
    image = raw[0]
    if (image.get("Config", {}).get("Labels") or {}).get(
        "org.opencontainers.image.revision"
    ) != commit:
        raise ValueError("image revision label mismatch")
    return image["Id"]


def inspect_pair(record: dict) -> None:
    for service in SERVICES:
        expected = record[f"{service}_image"]
        if inspect_image(expected, record["source_commit"]) != expected:
            raise ValueError("local image identity mismatch")


def render(record: dict, destination: Path) -> None:
    inspect_pair(record)
    # No build instructions survive the overlay; Compose must use the exact
    # local image ID, never a mutable tag or automatic registry pull.
    lines = ["services:"]
    for service in SERVICES:
        lines += [
            f"  {service}:",
            f'    image: "{record[f"{service}_image"]}"',
            "    build: !reset null",
            "    pull_policy: never",
        ]
    with destination.open("x", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def referenced_images() -> set[str]:
    # Include stopped containers and other Compose projects. A manual
    # review must additionally cover release records, external jobs,
    # service units, and non-Docker dependencies.
    ids = output(["docker", "ps", "-aq", "--no-trunc"]).splitlines()
    if any(not IMAGE.fullmatch("sha256:" + item) for item in ids):
        raise ValueError("unexpected Docker container identity")
    refs = set()
    for i in range(0, len(ids), 100):
        rows = json.loads(output(["docker", "inspect", "--", *ids[i:i + 100]]))
        if len(rows) != len(ids[i:i + 100]):
            raise ValueError("incomplete container inspection")
        for row in rows:
            image = row["Image"]
            if not IMAGE.fullmatch(image):
                raise ValueError("unexpected referenced image identity")
            refs.add(image)
    return refs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    make = sub.add_parser("record")
    make.add_argument("--commit", required=True)
    make.add_argument("--api", required=True)
    make.add_argument("--web", required=True)
    make.add_argument("--schema", required=True)
    make.add_argument("--config-sha256", required=True)
    make.add_argument("--output", type=Path, required=True)
    overlay = sub.add_parser("overlay")
    overlay.add_argument("record", type=Path)
    overlay.add_argument("--output", type=Path, required=True)
    plan = sub.add_parser("switch-plan")
    plan.add_argument("active", type=Path)
    plan.add_argument("target", type=Path)
    plan.add_argument("--live-schema", required=True)
    plan.add_argument("--config-sha256", required=True)
    retention = sub.add_parser("retention-plan")
    retention.add_argument("--record", type=Path, action="append", required=True)
    retention.add_argument("--active", required=True)
    retention.add_argument("--previous")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.action == "record":
            record = create(args.commit, inspect_image(args.api, args.commit),
                            inspect_image(args.web, args.commit),
                            args.schema, args.config_sha256)
            write_new(args.output, record)
            print(record["release_id"])
        elif args.action == "overlay":
            render(read(args.record), args.output)
        elif args.action == "retention-plan":
            records = [read(path) for path in args.record]
            for record in records:
                if record["release_id"] in (args.active, args.previous):
                    inspect_pair(record)
            print(json.dumps(retention_plan(records, args.active, args.previous,
                                            referenced_images()), indent=2))
        else:
            active, target = read(args.active), read(args.target)
            inspect_pair(active)
            inspect_pair(target)
            print(json.dumps(switch_plan(active, target, args.live_schema,
                                         args.config_sha256), indent=2))
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        print("Release operation refused:", type(exc).__name__, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
