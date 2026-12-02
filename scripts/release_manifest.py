"""Immutable local image-pair records and conservative two-release planning.

Records bind identities, not authorization. No deletion or deployment
commands are executed by this module.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

SHA = re.compile(r"[0-9a-f]{64}")
COMMIT = re.compile(r"[0-9a-f]{40}")
IMAGE = re.compile(r"sha256:[0-9a-f]{64}")
SCHEMA = re.compile(r"[A-Za-z0-9_]{1,64}")
FIELDS = {"format", "source_commit", "api_image", "web_image", "schema",
          "config_sha256", "profile"}
SERVICES = ("api", "web")


def canonical(value: dict) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
            + "\n").encode()


def digest(value: dict) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def validate(record: dict) -> dict:
    if not isinstance(record, dict) or set(record) != FIELDS | {"release_id"}:
        raise ValueError("invalid release record fields")
    body = {key: record[key] for key in FIELDS}
    if (
        body["format"] != "lumi-release-v1"
        or body["profile"] != "staging"
        or not isinstance(body["source_commit"], str)
        or not COMMIT.fullmatch(body["source_commit"])
        or not isinstance(body["schema"], str)
        or not SCHEMA.fullmatch(body["schema"])
        or not isinstance(body["config_sha256"], str)
        or not SHA.fullmatch(body["config_sha256"])
    ):
        raise ValueError("invalid release identity or unsupported profile")
    for service in SERVICES:
        image = body[f"{service}_image"]
        if not isinstance(image, str) or not IMAGE.fullmatch(image):
            raise ValueError("image must be an exact local content ID")
    if body["api_image"] == body["web_image"]:
        raise ValueError("API and web must be distinct images")
    if record["release_id"] != digest(body):
        raise ValueError("release identity digest mismatch")
    return record


def create(commit: str, api: str, web: str, schema: str, config: str) -> dict:
    body = {
        "format": "lumi-release-v1", "source_commit": commit,
        "api_image": api, "web_image": web, "schema": schema,
        "config_sha256": config, "profile": "staging",
    }
    return validate({**body, "release_id": digest(body)})


def read(path: Path) -> dict:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 8192:
        raise ValueError("release record must be a small regular file")
    return validate(json.loads(path.read_text(encoding="utf-8")))


def write_new(path: Path, value: dict) -> None:
    # Exclusive creation prevents silent replacement of a recorded release.
    with path.open("xb") as f:
        f.write(canonical(value))


def switch_plan(active: dict, target: dict, live_schema: str, config: str) -> dict:
    active, target = validate(active), validate(target)
    if active["release_id"] == target["release_id"]:
        raise ValueError("target is already active")
    if live_schema != active["schema"] or live_schema != target["schema"]:
        raise ValueError("schema mismatch; no automatic migration or rollback")
    if config != active["config_sha256"] or config != target["config_sha256"]:
        raise ValueError("configuration contract mismatch")
    return {
        "active": active["release_id"], "target": target["release_id"],
        "schema": live_schema, "config_sha256": config,
        "services": {s: target[f"{s}_image"] for s in SERVICES},
        "mode": "same-schema-staging-only", "deployment_authorized": False,
    }


def retention_plan(records: list[dict], active_id: str, previous_id: str | None,
                   referenced_images: set[str]) -> dict:
    by_id = {}
    for record in records:
        validate(record)
        rid = record["release_id"]
        if rid in by_id:
            raise ValueError("duplicate release identity")
        by_id[rid] = record
    if active_id not in by_id or (previous_id is not None and (
        previous_id == active_id or previous_id not in by_id
    )):
        raise ValueError("active/previous identity not verified")
    if len(by_id) > 1 and previous_id is None:
        raise ValueError("explicit verified rollback release required")
    retain = {active_id}
    if previous_id is not None:
        retain.add(previous_id)
    protected = set(referenced_images)
    for rid in retain:
        protected.update(by_id[rid][f"{s}_image"] for s in SERVICES)
    candidates, blocked = [], []
    for rid, record in sorted(by_id.items()):
        if rid in retain:
            continue
        images = {record[f"{s}_image"] for s in SERVICES}
        if images & protected:
            blocked.append(rid)
        else:
            candidates.append(rid)
    return {
        "retain": sorted(retain), "manual_review_candidates": candidates,
        "blocked_shared_or_referenced": blocked,
        "delete_authorized": False,
        "note": "No image, volume, release directory or backup deletion is performed.",
    }
