"""Verify exact publisher bytes before isolated execution."""
import hashlib
from pathlib import Path
import sys
import tarfile
from urllib.request import urlopen

from measure import BASE_REV, GGUF_REV, GGUF_SHA, RELEASE, RELEASE_SHA

root = Path(sys.argv[1])
root.mkdir(parents=True, exist_ok=False)


def download(url, path, size, expected):
    count = 0
    digest = hashlib.sha256()
    git = hashlib.sha1(usedforsecurity=False)
    git.update(f"blob {size}\x00".encode())
    with urlopen(url, timeout=120) as response, path.open("xb") as out:
        while chunk := response.read(1024 * 1024):
            count += len(chunk)
            if count > size:
                raise ValueError("size limit exceeded")
            digest.update(chunk)
            git.update(chunk)
            out.write(chunk)
    if count != size or (digest.hexdigest() if len(expected) == 64 else git.hexdigest()) != expected:
        raise ValueError(f"publisher digest mismatch: {path.name}")
    print("Verified", path.name, count, flush=True)


download(
    f"https://github.com/ggml-org/llama.cpp/releases/download/{RELEASE}/llama-{RELEASE}-bin-ubuntu-x64.tar.gz",
    root / "llama.tar.gz", 23596552, RELEASE_SHA,
)
with tarfile.open(root / "llama.tar.gz") as archive:
    archive.extractall(root / "runtime", filter="data")
download(
    f"https://huggingface.co/Qwen/Qwen3-4B-GGUF/resolve/{GGUF_REV}/Qwen3-4B-Q4_K_M.gguf",
    root / "model.gguf", 2497280256, GGUF_SHA,
)
reference = root / "reference"
reference.mkdir()
for name, size, expected in [
    ("config.json", 726, "e49eccdc32f36da9c09cfa0e737084f9e0105e5e"),
    ("tokenizer.json", 11422654, "aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4"),
    ("tokenizer_config.json", 9732, "417d038a63fa3de29cfde265caedae14d1a58d92"),
    ("merges.txt", 1671853, "31349551d90c7606f325fe0f11bbb8bd5fa0d7c7"),
    ("vocab.json", 2776833, "4783fe10ac3adce15ac8f358ef5462739852c569"),
]:
    download(f"https://huggingface.co/Qwen/Qwen3-4B/resolve/{BASE_REV}/{name}",
             reference / name, size, expected)
download(f"https://huggingface.co/Qwen/Qwen3-4B-GGUF/resolve/{GGUF_REV}/LICENSE",
         root / "LICENSE", 11544, "6f9739bb281a3d2ade8fb5f6dd6dde597a739c80")
