"""Provision a license-verified, hash-manifested model artifact locally.

DIRECTIVE 010 Task 1: the staging journey runs on VERIFIED PRETRAINED
WEIGHTS. This tool is the operator step that turns a public snapshot into
a locally attestable artifact WITHOUT ever shipping weights in the repo:

1. Resolves an explicit pinned revision of a Hugging Face snapshot.
2. Enforces the license allow-list BEFORE downloading (fail-closed): only
   permissively licensed families we have verified (Apache-2.0, MIT) are
   accepted. A model whose license is unknown or restrictive is refused.
3. Downloads the snapshot into the destination directory.
4. Independently hashes the weight files and tokenizer files using the
   same ``hash_weight_files``/``hash_tokenizer_files`` primitives the
   serving runtime enforces, and writes ``manifest.json`` with the full
   identity tuple the API gateway will require.
5. ``--verify`` re-checks an existing artifact directory offline against
   its manifest (for scheduled re-attestation).

Nothing here activates paid infrastructure: the download uses the public
Hugging Face hub over plain HTTPS. Weights stay out of git; the manifest
is what the repository records.

Usage:
    python scripts/provision_model_artifact.py \
        --model-id HuggingFaceTB/SmolLM2-135M-Instruct \
        --revision 12fd25f77366fa6b3b4b768ec3050bf629380bac \
        --dest artifacts/SmolLM2-135M-Instruct

    python scripts/provision_model_artifact.py --dest artifacts/SmolLM2-135M-Instruct --verify
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from lightworld_ai.gateway.weight_verification import (
    hash_tokenizer_files,
    hash_weight_files,
)

# Verified permissive licenses ONLY. Anything else is refused before any
# byte is downloaded (fail-closed licensing; publicly accessible is NOT
# licensed).
LICENSE_ALLOW_LIST: dict[str, str] = {
    "apache-2.0": "Apache License 2.0",
    "mit": "MIT License",
}

LICENSE_MARKERS: dict[str, tuple[str, ...]] = {
    "apache-2.0": ("apache license", "www.apache.org/licenses"),
    "mit": ("mit license", "permission is hereby granted"),
}


def _fail(message: str) -> None:
    print(f"REFUSED: {message}", file=sys.stderr)
    raise SystemExit(2)


def _resolve_license(model_id: str, revision: str) -> str:
    """Resolve the license family from the hub metadata (fail-closed)."""
    from huggingface_hub import HfApi

    info = HfApi().model_info(model_id, revision=revision)
    tags = [str(t).lower() for t in (info.tags or [])]
    licenses = [t.removeprefix("license:") for t in tags if t.startswith("license:")]
    if len(licenses) != 1:
        _fail(
            f"model {model_id}@{revision} declares {len(licenses)} licenses "
            f"({licenses}); exactly one allow-listed license is required"
        )
    family = licenses[0]
    if family not in LICENSE_ALLOW_LIST:
        _fail(
            f"license {family!r} is not on the verified allow-list "
            f"({sorted(LICENSE_ALLOW_LIST)}); refusing to provision"
        )
    return family


def _check_license_file(dest: Path, family: str) -> str:
    """Confirm the artifact itself EVIDENCES the declared license family.

    Preferred evidence: a LICENSE file whose text matches the family
    markers. Many permissively licensed repos (e.g. SmolLM2) ship the
    license statement inside README.md instead - that section is accepted
    as in-repo evidence and recorded explicitly. A snapshot with NEITHER
    is refused: the hub metadata tag alone is not in-repo evidence.
    """
    markers = LICENSE_MARKERS[family]
    candidates = [p for p in dest.iterdir() if p.name.upper().startswith("LICENSE")]
    if candidates:
        text = " ".join(p.read_text(errors="replace").lower() for p in candidates)
        if any(marker in text for marker in markers):
            return sorted(candidates)[0].name
        _fail(
            f"LICENSE file does not contain the expected {family} markers "
            f"({markers}); declared license is not evidenced by the artifact"
        )
    readme_candidates = [
        p for p in dest.iterdir() if p.name.upper().startswith("README")
    ]
    if readme_candidates:
        readme_text = " ".join(
            p.read_text(errors="replace").lower() for p in readme_candidates
        )
        if any(marker in readme_text for marker in markers):
            return sorted(readme_candidates)[0].name
    _fail(
        f"snapshot contains neither a LICENSE file nor a README license "
        f"section evidencing {family}; refusing to record provenance"
    )


def provision(model_id: str, revision: str, dest: Path) -> dict[str, object]:
    """Download + hash + manifest one pinned snapshot into ``dest``."""
    family = _resolve_license(model_id, revision)

    from huggingface_hub import snapshot_download

    print(f"downloading {model_id}@{revision} (license {family}) ...")
    snapshot_path = snapshot_download(
        repo_id=model_id,
        revision=revision,
        local_dir=str(dest),
        allow_patterns=[
            "*.json", "*.txt", "*.model", "*.safetensors", "*.merges",
            "*.vocab", "LICENSE*", "README*",
        ],
    )
    snapshot = Path(snapshot_path)
    license_path = _check_license_file(snapshot, family)

    weights = hash_weight_files(snapshot)
    tokenizer = hash_tokenizer_files(snapshot)
    if not weights.get("files"):
        _fail("snapshot contains no weight files; nothing to serve")
    if not tokenizer.get("files"):
        _fail("snapshot contains no tokenizer files; identity unverifiable")

    manifest: dict[str, object] = {
        "model_identity": model_id,
        "model_version": revision,
        "license_family": family,
        "license_file": license_path,
        "license_evidence": (
            "dedicated LICENSE file"
            if license_path.upper().startswith("LICENSE")
            else "license section inside the repository README"
        ),
        "license_hub_tag": f"license:{family} (declared in hub metadata)",
        "license_name": LICENSE_ALLOW_LIST[family],
        "artifact_sha256": weights["combined_sha256"],
        "artifact_file_count": weights["file_count"],
        "artifact_total_bytes": weights["total_bytes"],
        "artifact_files": weights["files"],
        "tokenizer_revision": revision,
        "tokenizer_sha256": tokenizer["combined_sha256"],
        "tokenizer_files": tokenizer["files"],
        "provisioned_by": "scripts/provision_model_artifact.py (DIRECTIVE 010 Task 1)",
    }
    manifest_path = snapshot / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    print("manifest written:", manifest_path)
    print("artifact sha256", weights["combined_sha256"])
    print("tokenizer sha256", tokenizer["combined_sha256"])
    return manifest


def verify(dest: Path) -> dict[str, object]:
    """Offline re-verification of an artifact directory against its manifest."""
    manifest_path = dest / "manifest.json"
    if not manifest_path.exists():
        _fail(f"{manifest_path} missing; run provisioning first")
    manifest = json.loads(manifest_path.read_text())

    weights = hash_weight_files(dest)
    if weights["combined_sha256"] != manifest["artifact_sha256"]:
        _fail("weight files no longer match the manifest hash (drift or tampering)")
    tokenizer = hash_tokenizer_files(dest)
    if tokenizer["combined_sha256"] != manifest["tokenizer_sha256"]:
        _fail("tokenizer files no longer match the manifest hash")
    license_path = _check_license_file(dest, str(manifest["license_family"]))
    if license_path != manifest["license_file"]:
        _fail("license evidence file changed since provisioning")
    print("VERIFIED: artifact, tokenizer and license all match the manifest")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-id", default="HuggingFaceTB/SmolLM2-135M-Instruct")
    parser.add_argument(
        "--revision", default="12fd25f77366fa6b3b4b768ec3050bf629380bac"
    )
    parser.add_argument("--dest", type=Path, required=True)
    parser.add_argument(
        "--verify", action="store_true", help="offline re-verification only"
    )
    args = parser.parse_args()
    if args.verify:
        verify(args.dest)
    else:
        provision(args.model_id, args.revision, args.dest)


if __name__ == "__main__":
    main()
