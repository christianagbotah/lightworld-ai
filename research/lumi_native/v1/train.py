"""LUMI-NATIVE-001: from-random-initialization causal LM, CPU-only."""
from __future__ import annotations

import hashlib
import json
import math
import resource
import sys
import time
from pathlib import Path

import torch
from safetensors.torch import load_file, save_file
from tokenizers import Tokenizer, decoders, models, pre_tokenizers, trainers
from torch import nn
from torch.nn import functional as F

from corpus import build, canonical, sha

SEED = 20261202
STEPS = 600
BATCH = 16
CONTEXT = 96
WIDTH = 96
HEADS = 4
LAYERS = 3
VOCAB = 384
LR = 0.001


class Block(nn.Module):
    def __init__(self):
        super().__init__()
        self.norm1 = nn.LayerNorm(WIDTH)
        self.qkv = nn.Linear(WIDTH, 3 * WIDTH)
        self.proj = nn.Linear(WIDTH, WIDTH)
        self.norm2 = nn.LayerNorm(WIDTH)
        self.ff = nn.Sequential(nn.Linear(WIDTH, 4 * WIDTH), nn.GELU(),
                                nn.Linear(4 * WIDTH, WIDTH))

    def forward(self, x):
        b, n, d = x.shape
        q, k, v = self.qkv(self.norm1(x)).view(
            b, n, 3, HEADS, d // HEADS).permute(2, 0, 3, 1, 4).unbind(0)
        a = F.scaled_dot_product_attention(q, k, v, is_causal=True)
        x = x + self.proj(a.transpose(1, 2).reshape(b, n, d))
        return x + self.ff(self.norm2(x))


class NativeLM(nn.Module):
    def __init__(self, vocab):
        super().__init__()
        self.embedding = nn.Embedding(vocab, WIDTH)
        self.position = nn.Embedding(CONTEXT, WIDTH)
        self.blocks = nn.Sequential(*(Block() for _ in range(LAYERS)))
        self.norm = nn.LayerNorm(WIDTH)
        self.head = nn.Linear(WIDTH, vocab, bias=False)
        self.apply(self.init)
        self.head.weight = self.embedding.weight

    @staticmethod
    def init(module):
        if isinstance(module, (nn.Linear, nn.Embedding)):
            nn.init.normal_(module.weight, std=0.02)
            if getattr(module, "bias", None) is not None:
                nn.init.zeros_(module.bias)

    def forward(self, x):
        if x.shape[1] > CONTEXT:
            raise ValueError("context exceeded")
        z = self.embedding(x) + self.position(torch.arange(x.shape[1], device=x.device))
        return self.head(self.norm(self.blocks(z)))


def tokenizer_for(train):
    tok = Tokenizer(models.BPE(unk_token="<unk>"))
    tok.pre_tokenizer = pre_tokenizers.ByteLevel(add_prefix_space=False)
    tok.decoder = decoders.ByteLevel()
    tok.train_from_iterator(
        (r["prompt"] + r["answer"] + "\n" for r in train),
        trainers.BpeTrainer(vocab_size=VOCAB, min_frequency=2,
                            special_tokens=["<pad>", "<bos>", "<eos>", "<unk>"],
                            initial_alphabet=sorted(pre_tokenizers.ByteLevel.alphabet()),
                            show_progress=False),
    )
    return tok


def encode(tok, rows):
    bos, eos = tok.token_to_id("<bos>"), tok.token_to_id("<eos>")
    pad = tok.token_to_id("<pad>")
    records = []
    for r in rows:
        prompt = [bos, *tok.encode(r["prompt"]).ids]
        answer = [*tok.encode(r["answer"]).ids, eos]
        full = prompt + answer
        if len(full) > CONTEXT or tok.decode(full) != r["prompt"] + r["answer"]:
            raise ValueError("tokenizer roundtrip or context failure")
        records.append((prompt, answer, full))
    width = max(len(r[2]) for r in records)
    x = torch.tensor([r[2]+[pad]*(width-len(r[2])) for r in records])
    return x, records


@torch.no_grad()
def evaluate(model, x, records, tok):
    model.eval()
    pad = tok.token_to_id("<pad>")
    eos = tok.token_to_id("<eos>")
    loss_sum, tokens = 0.0, 0
    for batch in x.split(32):
        y = batch[:, 1:]
        loss_sum += F.cross_entropy(model(batch[:, :-1]).flatten(0,1), y.flatten(),
                                    ignore_index=pad, reduction="sum").item()
        tokens += (y != pad).sum().item()
    outputs, correct = [], 0
    for prompt, expected, _ in records:
        seq = list(prompt)
        generated = []
        for _ in range(8):
            nxt = int(model(torch.tensor([seq]))[0,-1].argmax())
            seq.append(nxt)
            generated.append(nxt)
            if nxt == eos or len(seq) >= CONTEXT:
                break
        ok = generated == expected
        correct += int(ok)
        outputs.append({"expected_ids": expected, "generated_ids": generated,
                        "expected": tok.decode(expected), "generated": tok.decode(generated),
                        "exact": ok})
    loss = loss_sum / tokens
    return {"loss": loss, "perplexity": math.exp(loss), "tokens": tokens,
            "correct": correct, "total": len(records), "outputs": outputs}


def state_digest(model):
    h = hashlib.sha256()
    for name, value in sorted(model.state_dict().items()):
        h.update(name.encode()+b"\0")
        h.update(value.detach().cpu().contiguous().numpy().tobytes())
    return h.hexdigest()


def main():
    out, weights = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=False)
    weights.mkdir(parents=True, exist_ok=False)
    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)
    torch.manual_seed(SEED)
    torch.use_deterministic_algorithms(True)
    data = build()
    (out/"corpus.json").write_bytes(canonical(data))
    tok = tokenizer_for(data["splits"]["train"])
    tok.save(str(out/"tokenizer.json"))
    encoded = {name: encode(tok, rows) for name,rows in data["splits"].items()}
    model = NativeLM(tok.get_vocab_size())
    initial_hash = state_digest(model)
    before = {name:evaluate(model,*encoded[name],tok) for name in ("validation","test")}
    optimizer = torch.optim.AdamW(model.parameters(), lr=LR, weight_decay=0.01)
    train = encoded["train"][0]
    pad = tok.token_to_id("<pad>")
    generator = torch.Generator().manual_seed(SEED+1)
    start = time.perf_counter()
    losses = []
    for step in range(STEPS):
        model.train()
        batch = train[torch.randint(len(train),(BATCH,),generator=generator)]
        y = batch[:,1:]
        loss = F.cross_entropy(model(batch[:,:-1]).flatten(0,1), y.flatten(),
                               ignore_index=pad)
        if not torch.isfinite(loss):
            raise RuntimeError("nonfinite training loss")
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        optimizer.step()
        losses.append(float(loss.detach()))
        if (step+1)%100 == 0:
            print("step",step+1,"mean_loss",sum(losses[-100:])/100,flush=True)
    elapsed=time.perf_counter()-start
    after = {name:evaluate(model,*encoded[name],tok) for name in ("validation","test")}
    final_hash = state_digest(model)
    # Safe tensor format; clone tied tensors so no shared-storage serialization.
    path=weights/"lumi-native-001.safetensors"
    save_file({k:v.detach().cpu().clone().contiguous() for k,v in model.state_dict().items()},str(path))
    restored=NativeLM(tok.get_vocab_size())
    restored.load_state_dict(load_file(str(path)),strict=True)
    same=state_digest(restored)==final_hash
    restored.eval();model.eval()
    with torch.no_grad():
        probe=train[:2,:-1]
        same_logits=torch.equal(model(probe),restored(probe))
    gate = {
        "validation_loss_reduced": after["validation"]["loss"] < before["validation"]["loss"]*0.8,
        "test_loss_reduced": after["test"]["loss"] < before["test"]["loss"]*0.8,
        "heldout_exact_improved": after["test"]["correct"] > before["test"]["correct"],
        "heldout_exact_at_least_50_percent": after["test"]["correct"] >= 36,
        "weights_changed": initial_hash != final_hash,
        "checkpoint_reload_exact": same and same_logits,
    }
    result = {
        "experiment":"LUMI-NATIVE-001","scope":"original synthetic contextual record task; not general intelligence",
        "seed":SEED,"device":"cpu","torch":str(torch.__version__),
        "parameters":sum(p.numel() for p in model.parameters()),
        "architecture":{"layers":LAYERS,"width":WIDTH,"heads":HEADS,"context":CONTEXT,"vocab":tok.get_vocab_size()},
        "training":{"steps":STEPS,"batch":BATCH,"lr":LR,"seconds":elapsed,
                    "first_50_mean":sum(losses[:50])/50,"last_50_mean":sum(losses[-50:])/50,
                    "losses":losses},
        "before":before,"after":after,"gates":gate,"all_gates_passed":all(gate.values()),
        "initial_tensor_sha256":initial_hash,"final_tensor_sha256":final_hash,
        "checkpoint_sha256":sha(path),"checkpoint_bytes":path.stat().st_size,
        "corpus_sha256":sha(out/"corpus.json"),"tokenizer_sha256":sha(out/"tokenizer.json"),
        "runner_sha256":sha(Path(__file__)),
        "protocol_sha256":sha(Path(__file__).with_name("PREREGISTRATION.md")),
        "peak_rss_kib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "pretrained_weights_used":False,"commercial_qualified":False,
        "weights_retained_in_public_artifacts":False,
    }
    (out/"result.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps({"parameters":result["parameters"],"gates":gate,
                      "before_test":before["test"]["correct"],"after_test":after["test"]["correct"]},indent=2))
    if not (same and same_logits):
        raise RuntimeError("checkpoint reload failed")


if __name__ == "__main__":
    main()
