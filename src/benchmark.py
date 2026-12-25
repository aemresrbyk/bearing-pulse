"""Which method survives a change of conditions? Several methods on the same CWRU data and the same splits.

    python src/benchmark.py                 # needs data/raw (see data/README.md)
    pip install torch                       # optional: adds the CNN
    python src/benchmark.py --unifault pretrain-epoch=1.ckpt    # also UniFault, see src/unifault.py

    physics      src/diagnose.py: fault frequencies + envelope, never trained
    RF 17        Random Forest on all Phase 1 features
    RF env       Random Forest on the 3 envelope features
    CNN          small 1-D network on the raw signal
    UF scratch   UniFault's transformer from random weights
    UF pretr.*   the same network, published weights, fine-tuned. * has probably seen CWRU already

Every method decides on the same blocks of about 1 s (6 windows of 2048 samples; UniFault
cuts the same block into 0.1 s windows). The trained ones
average their window probabilities over the block. Reported: mean of the per-class accuracies, so
always answering one class scores 0.25. The physics settings were fixed before running this.
"""
import argparse
import json

import numpy as np
from sklearn.ensemble import RandomForestClassifier

import bearing
import diagnose

SIZE, PER_BLOCK = 2048, 6
ALL_FILES = {**bearing.FILES, **bearing.FILES_014, **bearing.FILES_021}
SEVERITY = {n: s for s, d in ((7, bearing.FILES), (14, bearing.FILES_014), (21, bearing.FILES_021)) for n in d}


def blocks():
    out = []
    for num, (cond, load) in ALL_FILES.items():
        x, rpm = bearing.load(num)
        n = SIZE * PER_BLOCK
        for i, b in enumerate(x[: len(x) // n * n].reshape(-1, n)):
            W = b.reshape(PER_BLOCK, SIZE)
            out.append(dict(x=W, y=bearing.CLASSES.index(cond), load=load, sev=SEVERITY[num], rpm=rpm, i=i,
                            F=np.array([bearing.features(w, rpm) for w in W])))
    return out


def physics(train, test, seed):
    pred = []
    for b in test:
        verdict, _, _ = diagnose.diagnose(b["x"].ravel(), bearing.FS, diagnose.fault_freqs(b["rpm"]))
        pred.append(bearing.CLASSES.index(verdict or "normal"))
    return np.array(pred)


def forest(columns):
    def run(train, test, seed):
        clf = RandomForestClassifier(200, class_weight="balanced", random_state=seed)
        clf.fit(np.concatenate([b["F"][:, columns] for b in train]), np.repeat([b["y"] for b in train], PER_BLOCK))
        p = clf.predict_proba(np.concatenate([b["F"][:, columns] for b in test]))
        return clf.classes_[p.reshape(len(test), PER_BLOCK, -1).mean(1).argmax(1)]
    return run


def cnn(train, test, seed, epochs=30):
    import torch
    from torch import nn
    torch.manual_seed(seed)

    def tensor(bs):          # each window scaled to unit variance: the network must use shape, not loudness
        X = np.concatenate([b["x"] for b in bs])
        X = (X - X.mean(1, keepdims=True)) / X.std(1, keepdims=True)
        return torch.tensor(X[:, None], dtype=torch.float32)

    def conv(i, o, k, s):
        return [nn.Conv1d(i, o, k, s, k // 2), nn.BatchNorm1d(o), nn.ReLU()]

    net = nn.Sequential(*conv(1, 16, 64, 8), nn.MaxPool1d(2), *conv(16, 32, 5, 1), nn.MaxPool1d(2),
                        *conv(32, 64, 3, 1), nn.AdaptiveAvgPool1d(1), nn.Flatten(), nn.Dropout(0.3), nn.Linear(64, 4))
    X, y = tensor(train), torch.tensor(np.repeat([b["y"] for b in train], PER_BLOCK))
    weight = len(y) / (4 * torch.bincount(y, minlength=4).clamp(min=1).float())
    loss, opt = nn.CrossEntropyLoss(weight), torch.optim.Adam(net.parameters(), 1e-3)
    for _ in range(epochs):
        for idx in torch.randperm(len(y)).split(64):
            if len(idx) > 1:                              # batch norm needs more than one sample
                opt.zero_grad()
                loss(net(X[idx]), y[idx]).backward()
                opt.step()
    net.eval()
    with torch.no_grad():
        p = net(tensor(test)).softmax(1).numpy()
    return p.reshape(len(test), PER_BLOCK, -1).mean(1).argmax(1)


def cross_check(test, forest_pred):
    """Physics rule and forest together. Answer only when both say the same, otherwise "not sure" (-1).
    A physics peak below diagnose.STRONG names no part, so it can't agree with anything."""
    out = np.full(len(test), -1)
    for i, b in enumerate(test):
        verdict, ev, _ = diagnose.diagnose(b["x"].ravel(), bearing.FS, diagnose.fault_freqs(b["rpm"]))
        if verdict is None or ev[0].ratio >= diagnose.STRONG:
            c = bearing.CLASSES.index(verdict or "normal")
            out[i] = c if c == forest_pred[i] else -1
    return out


def splits(data):
    """(experiment, held-out value, train blocks, test blocks)"""
    s7 = [b for b in data if b["sev"] == 7]
    for load in range(4):
        yield "load", f"{load} HP", [b for b in s7 if b["load"] != load], [b for b in s7 if b["load"] == load]
    # Defect sizes exist at 0 HP only. There is one normal recording for all sizes, so it is split by
    # time: first 70 % for training, the rest for testing.
    hp0 = [b for b in data if b["load"] == 0]
    normal = [b for b in hp0 if b["y"] == 0]
    cut = int(0.7 * len(normal))
    for sev in (7, 14, 21):
        faults = [b for b in hp0 if b["y"] != 0]
        yield ("defect size", f'0.0{sev:02d}"', normal[:cut] + [b for b in faults if b["sev"] != sev],
               normal[cut:] + [b for b in faults if b["sev"] == sev])


def score(test, pred):
    y = np.array([b["y"] for b in test])
    return float(np.mean([(pred[y == c] == c).mean() for c in np.unique(y)]))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--json", help="also save the numbers here")
    ap.add_argument("--unifault", metavar="CKPT", help="published UniFault tiny checkpoint")
    args = ap.parse_args(argv)
    missing = [n for n in ALL_FILES if not (bearing.RAW / f"{n}.mat").exists()]
    if missing:
        raise SystemExit(f"missing CWRU files {missing}: see data/README.md")

    names = bearing.FEATURE_NAMES
    methods = {"physics": physics, "RF 17": forest(list(range(len(names)))),
               "RF env": forest([names.index(n) for n in bearing.ENV_FEATURES])}
    try:
        import torch  # noqa: F401
        methods["CNN"] = cnn
        if args.unifault:
            import unifault
            unifault.UniFault().load_pretrained(args.unifault)      # fail now, not after an hour
            methods["UF scratch"] = unifault.method()
            methods["UF pretr.*"] = unifault.method(args.unifault)
    except ImportError:
        print("torch is not installed: CNN and UniFault skipped")

    rows, checked = [], []
    print(f"{'held out':<22}" + "".join(f"{m:>16}" for m in methods))
    for experiment, held, train, test in splits(blocks()):
        row = {"experiment": experiment, "held_out": held, "test_blocks": len(test)}
        for m, run in methods.items():
            preds = [run(train, test, seed) for seed in range(1 if m == "physics" else args.seeds)]
            s = [score(test, p) for p in preds]
            if m == "RF env":
                y = np.array([b["y"] for b in test])
                both = [cross_check(test, p) for p in preds]
                row["cross-check"] = {
                    "right": float(np.mean([(p == y).mean() for p in both])),
                    "wrong": float(np.mean([((p != y) & (p >= 0)).mean() for p in both])),
                    "not sure": float(np.mean([(p < 0).mean() for p in both])),
                    "forest alone wrong": float(np.mean([(p != y).mean() for p in preds]))}
                checked.append((f"{experiment} {held}", row["cross-check"]))
            row[m] = [float(np.mean(s)), float(np.std(s))]
        rows.append(row)
        print(f"{experiment + ' ' + held:<22}" + "".join(f"{row[m][0]:>9.1%} ±{row[m][1]:5.1%}" for m in methods))
    for experiment in ("load", "defect size"):
        mean = {m: np.mean([r[m][0] for r in rows if r["experiment"] == experiment]) for m in methods}
        print(f"{'mean, ' + experiment:<22}" + "".join(f"{mean[m]:>16.1%}" for m in methods))
    print("\nPhysics and RF env must agree, otherwise the answer is \"not sure\". Share of blocks:")
    print(f"{'held out':<22}" + "".join(f"{k:>20}" for k in checked[0][1]))
    for name, c in checked:
        print(f"{name:<22}" + "".join(f"{v:>20.1%}" for v in c.values()))
    if args.unifault:
        print("* the published UniFault weights have probably seen CWRU during pretraining: not a fair score,\n"
              "  compare it only with UF scratch")
    if args.json:
        with open(args.json, "w") as f:
            json.dump(rows, f, indent=1)


if __name__ == "__main__":
    main()
