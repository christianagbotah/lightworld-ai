"""Download only a reviewed public snapshot into an ephemeral research runner."""
import argparse
import hashlib
import json
from pathlib import Path
import urllib.request

MODEL = "Qwen/Qwen3-4B"
REVISION = "1cfa9a7208912126459214e8b04321603b3df60c"
FILES = {
    "LICENSE": (11343, "6634c8cc3133b3848ec74b9f275acaaa1ea618ab"),
    "README.md": (16857, "2de5ee7eee214bb55ea33ec7505c5838a7adf7f6"),
    "config.json": (726, "e49eccdc32f36da9c09cfa0e737084f9e0105e5e"),
    "generation_config.json": (239, "20a8a9156fc8c3f25295ca067f61fdf120d517c5"),
    "merges.txt": (1671853, "31349551d90c7606f325fe0f11bbb8bd5fa0d7c7"),
    "model-00001-of-00003.safetensors": (3957900840, "328a91d3122359d5547f9d79521205bc0a46e1f79a792dfe650e99fc2d651223"),
    "model-00002-of-00003.safetensors": (3987450520, "6cd087b316306a68c562436b5492edbcf6e16c6dba3a1308279caa5a58e21ca5"),
    "model-00003-of-00003.safetensors": (99630640, "e4bf436957184f4eeb86a80e9db394503f1f56446b2e6b7edeac5b81470f4ca1"),
    "model.safetensors.index.json": (32819, "95c0a0059df040d75dc6c396b174382cf61d2f91"),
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
