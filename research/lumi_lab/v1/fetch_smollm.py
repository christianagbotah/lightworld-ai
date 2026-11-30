"""Download only a reviewed public snapshot into an ephemeral research runner."""
import argparse
import hashlib
import json
from pathlib import Path
import urllib.request

MODEL = "HuggingFaceTB/SmolLM2-135M-Instruct"
REVISION = "12fd25f77366fa6b3b4b768ec3050bf629380bac"
# Publisher metadata reviewed at the immutable revision. Non-LFS entries
# use the Git blob digest; the weights have an upstream LFS SHA-256.
FILES = {
    "README.md": (6772, "d168166639f4dec33a0d0bb5f8e7d4e20d9d52ac"),
    "config.json": (861, "36293b6099200eb8aeb55ae2c01bca2ba46d80d0"),
    "generation_config.json": (132, "da6c4d71a43aa7e6f785bdbb28ea5025438a73fa"),
    "model.safetensors": (269060552, "5af571cbf074e6d21a03528d2330792e532ca608f24ac70a143f6b369968ab8c"),
    "special_tokens_map.json": (655, "44719d2e365acac0637fd25a3acf46494ca45940"),
    "tokenizer.json": (2104556, "f922b1797f0c88e71addc8393787831f2477a4bd"),
    "tokenizer_config.json": (3764, "8c7b22013909450429303ed10be4398bd63f5457"),
}


def fetch(root, manifest_path):
    root.mkdir(parents=True, exist_ok=False)
    hashes = {}
    for name, (size, expected) in FILES.items():
        url = f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{name}"
        sha256 = hashlib.sha256()
        git_blob = hashlib.sha1(usedforsecurity=False)
        git_blob.update(f"blob {size}\x00".encode())
        count = 0
        with urllib.request.urlopen(url, timeout=90) as response, (root / name).open("xb") as out:
            while chunk := response.read(1024 * 1024):
                count += len(chunk)
                if count > size:
                    raise ValueError(f"unexpected file size: {name}")
                sha256.update(chunk)
                git_blob.update(chunk)
                out.write(chunk)
        actual = sha256.hexdigest() if len(expected) == 64 else git_blob.hexdigest()
        if count != size or actual != expected:
            raise ValueError(f"publisher digest or size mismatch: {name}")
        hashes[name] = sha256.hexdigest()
        print(f"Verified {name}: {count} bytes", flush=True)
    if "license: apache-2.0" not in (root / "README.md").read_text().lower():
        raise ValueError("expected model-card license declaration missing")
    manifest = {"model_id": MODEL, "revision": REVISION, "license": "Apache-2.0", "files": hashes}
    with manifest_path.open("x") as handle:
        json.dump(manifest, handle, indent=2)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("snapshot", type=Path)
    p.add_argument("manifest", type=Path)
    a = p.parse_args()
    fetch(a.snapshot, a.manifest)
