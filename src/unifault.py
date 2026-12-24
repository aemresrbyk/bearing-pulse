"""UniFault, a transformer pretrained on bearing data, as an extra method for src/benchmark.py.

Paper: Eldele et al., https://arxiv.org/abs/2504.01373 · Code (MIT, (c) 2025 Emadeldeen Eldele):
https://github.com/emadeldeen24/UniFault. This is a small PyTorch rewrite of its network with the same
layer names, so the published "tiny" checkpoint loads without the original's dependencies.

Read the result with care: the paper lists CWRU among its datasets and does not name it as held out, so
the published weights have probably seen the recordings we test on. That is why the benchmark also trains
the same network from random weights: only the difference between the two says what pretraining added,
and part of that difference may be memory.
"""
import argparse

import numpy as np
import torch
from scipy import signal
from torch import nn

SEQ, PATCH = 1024, 64              # fixed by the published weights
DIM, HEADS, DEPTH = 128, 4, 4      # "tiny", called Lite in the paper: 0.8 M parameters
SECONDS = 0.1                      # one input covers 0.1 s, whatever the sample rate was


class Attention(nn.Module):
    def __init__(self):
        super().__init__()
        self.query_projection = nn.Linear(DIM, DIM)
        self.key_projection = nn.Linear(DIM, DIM)
        self.value_projection = nn.Linear(DIM, DIM)
        self.out_projection = nn.Linear(DIM, DIM)

    def forward(self, x, drop):
        b, n, _ = x.shape
        q, k, v = (p(x).view(b, n, HEADS, -1).transpose(1, 2)
                   for p in (self.query_projection, self.key_projection, self.value_projection))
        out = nn.functional.scaled_dot_product_attention(q, k, v, dropout_p=drop if self.training else 0.0)
        return self.out_projection(out.transpose(1, 2).reshape(b, n, DIM))


class Layer(nn.Module):
    def __init__(self, drop):
        super().__init__()
        self.attention = Attention()
        self.conv1, self.conv2 = nn.Linear(DIM, 4 * DIM), nn.Linear(4 * DIM, DIM)
        self.norm1, self.norm2 = nn.LayerNorm(DIM), nn.LayerNorm(DIM)
        self.dropout = nn.Dropout(drop)

    def forward(self, x):
        x = self.norm1(x + self.dropout(self.attention(x, self.dropout.p)))
        y = self.dropout(self.conv2(self.dropout(nn.functional.silu(self.conv1(x)))))
        return self.norm2(x + y)


class UniFault(nn.Module):
    def __init__(self, classes=4, drop=0.3):
        super().__init__()
        self.patch_embed = nn.ModuleDict({"input_layer": nn.Linear(PATCH, DIM)})
        self.pos_embed = nn.Parameter(torch.zeros(1, SEQ // PATCH, DIM))
        self.dropout = nn.Dropout(drop)
        self.encoder = nn.ModuleDict({"attn_layers": nn.ModuleList(Layer(drop) for _ in range(DEPTH)),
                                      "norm": nn.LayerNorm(DIM)})
        self.head = nn.Linear(DIM, classes)

    def forward(self, x):                                  # x: (batch, 1024)
        x = self.dropout(self.patch_embed["input_layer"](x.unfold(-1, PATCH, PATCH)) + self.pos_embed)
        for layer in self.encoder["attn_layers"]:
            x = layer(x)
        return self.head(self.encoder["norm"](x).mean(1))

    def load_pretrained(self, path):
        """Every layer except the classifier head must be in the file with the right shape. The original
        script skips layers that don't match, which can quietly leave most of the network random."""
        with torch.serialization.safe_globals([argparse.Namespace]):       # weights only: runs no code from the file
            state = torch.load(path, map_location="cpu", weights_only=True)
        state = {k.removeprefix("model."): v for k, v in state.get("state_dict", state).items()}
        need = {k: v.shape for k, v in self.state_dict().items() if not k.startswith("head.")}
        wrong = [k for k, shape in need.items() if k not in state or state[k].shape != shape]
        if wrong:
            raise ValueError(f"{path} is not a UniFault tiny checkpoint: {len(wrong)} of {len(need)} layers "
                             f"missing or of another size, e.g. {wrong[0]}")
        self.load_state_dict({k: state[k].float() for k in need}, strict=False)


def inputs(block, fs=12_000):
    """One benchmark block (about 1 s) -> windows of 0.1 s, resampled to 1024 samples each."""
    n = round(SECONDS * fs)
    x = signal.resample_poly(np.ravel(block), SEQ, n)
    return x[: len(x) // SEQ * SEQ].reshape(-1, SEQ)


def device():
    if torch.cuda.is_available():
        return "cuda"
    return "mps" if torch.backends.mps.is_available() else "cpu"


def method(weights=None, epochs=200):
    """A benchmark method: fine-tune the pretrained network, or train it from scratch without weights.

    200 epochs as in the paper. Fewer is unfair to the scratch version: on synthetic data it had learned
    nothing after 30 epochs and got there only after about 90."""
    dev = device()

    def run(train, test, seed):
        torch.manual_seed(seed)
        X = [inputs(b["x"]) for b in train]
        y = torch.tensor(np.repeat([b["y"] for b in train], [len(x) for x in X]))
        X = np.concatenate(X)
        lo, hi = X.min(), X.max()                          # as in the original: scale taken from training data only

        def tensor(a):
            return torch.tensor((a - lo) / (hi - lo + 1e-6), dtype=torch.float32, device=dev)

        X, y, net = tensor(X), y.to(dev), UniFault()
        if weights:
            net.load_pretrained(weights)
        net.to(dev)
        balance = len(y) / (4 * torch.bincount(y, minlength=4).clamp(min=1).float())
        loss, opt = nn.CrossEntropyLoss(balance), torch.optim.AdamW(net.parameters(), 3e-4, weight_decay=1e-4)
        for _ in range(epochs):
            for idx in torch.randperm(len(y)).split(64):
                opt.zero_grad()
                loss(net(X[idx]), y[idx]).backward()
                opt.step()
        net.eval()
        with torch.no_grad():
            fit = (net(X).argmax(1) == y).float().mean().item()
            if fit < 0.9:
                print(f"  warning: UniFault {'fine-tuning' if weights else 'from scratch'} only reached {fit:.0%} on its "
                      "own training data, so this score says little")
            return np.array([net(tensor(inputs(b["x"]))).softmax(1).mean(0).argmax().item() for b in test])
    return run
