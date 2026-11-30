"""Download only a reviewed public snapshot into an ephemeral research runner."""
import argparse
import hashlib
import json
from pathlib import Path
import urllib.request

MODEL = "Qwen/Qwen3-0.6B"
REVISION = "c1899de289a04d12100db370d81485cdf75e47ca"
# Exact pinned publisher file sizes and Git blob / LFS SHA-256 digests.
FILES = {
    "LICENSE": (11343, "6634c8cc3133b3848ec74b9f275acaaa1ea618ab"),
    "README.md": (13965, "a50b19e76f5274f9ec99f5a5d99873dca5bff25e"),
    "config.json": (726, "f5c3703b78ae2a478ae15b247e9f855e0ce2107b"),
    "generation_config.json": (239, "20a8a9156fc8c3f25295ca067f61fdf120d517c5"),
    "merges.txt": (1671853, "31349551d90c7606f325fe0f11bbb8bd5fa0d7c7"),
    "model.safetensors": (1503300328, "f47f71177f32bcd101b7573ec9171e6a57f4f4d31148d38e382306f42996874b"),
    "tokenizer.json": (11422654, "aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4"),
    "tokenizer_config.json": (9732, "417d038a63fa3de29cfde265caedae14d1a58d92"),
    "vocab.json": (2776833, "4783fe10ac3adce15ac8f358ef5462739852c569"),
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
