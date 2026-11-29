"""CPU-only miniature causal transformer; synthetic arithmetic-format corpus.
Not a Ghana knowledge model or meaningful foundation-model benchmark.
"""
import hashlib
import json
import math
import random
from pathlib import Path
import torch
from torch import nn

SEED = 20261129
STEPS = 160
BATCH = 32
D = 32
VOCAB = '0123456789+=' + '\n'
TOKEN = {c: i for i, c in enumerate(VOCAB)}


def dataset():
    # All ordered pairs 0..9; split disjointly before training.
    pairs = [(a, b) for a in range(10) for b in range(10)]
    random.Random(SEED).shuffle(pairs)
    rows = [f'{a}+{b}={a+b:02d}\n' for a, b in pairs]
    return rows[:80], rows[80:]


class TinyLM(nn.Module):
    def __init__(self):
        super().__init__()
        self.embedding = nn.Embedding(len(VOCAB), D)
        self.position = nn.Embedding(6, D)
        layer = nn.TransformerEncoderLayer(D, 4, 64, dropout=0.0, batch_first=True)
        self.encoder = nn.TransformerEncoder(layer, 2, enable_nested_tensor=False)
        self.head = nn.Linear(D, len(VOCAB))

    def forward(self, x):
        n = x.shape[1]
        z = self.embedding(x) + self.position(torch.arange(n))
        mask = torch.ones(n, n, dtype=torch.bool).triu(1)
        return self.head(self.encoder(z, mask=mask))


def encode(rows):
    return torch.tensor([[TOKEN[c] for c in row] for row in rows])


@torch.no_grad()
def evaluate(model, data):
    model.eval()
    logits = model(data[:, :-1])
    loss = nn.functional.cross_entropy(logits.flatten(0, 1), data[:, 1:].flatten()).item()
    x = data[:, :4]
    for _ in range(2):
        x = torch.cat((x, model(x)[:, -1].argmax(-1, keepdim=True)), dim=1)
    exact = (x[:, 4:6] == data[:, 4:6]).all(1).sum().item()
    return {'next_token_loss': round(loss, 6), 'perplexity': round(math.exp(loss), 4),
            'exact_sum_count': exact, 'examples': len(data)}


def main():
    torch.set_num_threads(1)
    torch.manual_seed(SEED)
    torch.use_deterministic_algorithms(True)
    train_rows, test_rows = dataset()
    assert not set(train_rows) & set(test_rows)
    train, test = encode(train_rows), encode(test_rows)
    model = TinyLM()
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.003)
    initial = evaluate(model, test)
    for _ in range(STEPS):
        model.train()
        batch = train[torch.randint(len(train), (BATCH,))]
        logits = model(batch[:, :-1])
        loss = nn.functional.cross_entropy(logits.flatten(0, 1), batch[:, 1:].flatten())
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()
    final = evaluate(model, test)
    state_hash = hashlib.sha256()
    for key, value in sorted(model.state_dict().items()):
        state_hash.update(key.encode())
        state_hash.update(value.detach().cpu().contiguous().numpy().tobytes())
    result = {'scope': 'synthetic causal transformer mechanics only', 'seed': SEED,
              'torch_version': str(torch.__version__), 'device': 'cpu', 'steps': STEPS,
              'batch_size': BATCH, 'learning_rate': 0.003, 'parameters': sum(p.numel() for p in model.parameters()),
              'train_examples': len(train), 'heldout_examples': len(test),
              'corpus_sha256': hashlib.sha256(''.join(train_rows + test_rows).encode()).hexdigest(),
              'script_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              'state_tensor_sha256': state_hash.hexdigest(), 'initial_heldout': initial,
              'final_heldout': final, 'final_train': evaluate(model, train),
              'commercial_model': False, 'checkpoint_saved': False}
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
