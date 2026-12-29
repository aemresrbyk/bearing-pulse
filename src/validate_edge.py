"""Does what runs on the ESP32 hold on bearings and machines it has never seen?

    python src/validate_edge.py       # needs all of data/raw, see data/README.md. Takes a few seconds

Every recording goes through the ADXL345 model (3200 Hz, 7.8 mg steps, and here also the sensor's own noise), then through
the firmware's features. Two ways to use them:

    classifier   the Random Forest that names the damaged part, trained on CWRU drive-end recordings
    baseline     no classes: how far is this window from what the same machine, healthy, looked like before?

Reported is the mean of the per-class accuracies ("balanced"), so always answering one class scores 1 / number of classes.
"""
from fractions import Fraction

import numpy as np
from scipy import signal
from sklearn.ensemble import RandomForestClassifier

import bearing
import edge
import validate
from train_edge import MAX_DEPTH, N_TREES

# Datasheet, table 1: 0.75 LSB rms (x, y) at 100 Hz output rate. Noise grows with the square root of the bandwidth:
# 0.75 * 3.9 mg * sqrt(3200 / 100) = 16.5 mg. An estimate until a real sensor lies still on a table.
NOISE_G = 0.0165
ALL_FILES = {**bearing.FILES, **bearing.FILES_014, **bearing.FILES_021}
SEVERITY = {n: s for s, d in ((7, bearing.FILES), (14, bearing.FILES_014), (21, bearing.FILES_021)) for n in d}


def windows(x, fs, seed, noise=NOISE_G):
    """Recording -> features of every 0.32 s window, as the node would compute them."""
    r = Fraction(edge.FS, round(fs)).limit_denominator(1000)
    y = signal.resample_poly(x, r.numerator, r.denominator)
    y = y + np.random.default_rng(seed).normal(0, noise, len(y))
    y = np.round(np.clip(y, -edge.RANGE_G, edge.RANGE_G) / edge.LSB_G) * edge.LSB_G
    W = bearing.windows(y, edge.WINDOW)
    return np.array([edge.features(w - w.mean()) for w in W])      # the firmware removes the mean too


def balanced(clf, items):
    """items: (true class, features). Returns the balanced accuracy and the share of right answers per class."""
    hit = {}
    for truth, F in items:
        hit.setdefault(truth, []).append(clf.predict(F) == truth)
    share = {c: float(np.concatenate(h).mean()) for c, h in hit.items()}
    return float(np.mean(list(share.values()))), share


def forest(items):
    return RandomForestClassifier(N_TREES, max_depth=MAX_DEPTH, class_weight="balanced", random_state=0).fit(
        np.vstack([F for _, F in items]), np.concatenate([[c] * len(F) for c, F in items]))


class Baseline:
    """Distance from the healthy state of one machine. Learns from healthy windows only."""

    def __init__(self, healthy):
        F = self.scale(healthy)
        self.mean = F.mean(0)
        # a little of the diagonal keeps the inverse stable with few windows
        self.inverse = np.linalg.inv(np.cov(F.T) + np.diag(np.maximum(F.var(0), 1e-4)) * 0.1)
        self.limit = 1.5 * np.quantile(self.distance(healthy), 0.99)

    @staticmethod
    def scale(F):
        return np.c_[np.log10(F[:, :3]), F[:, 3:]]                  # rms, peak and crest vary by factors

    def distance(self, F):
        d = self.scale(F) - self.mean
        return np.sqrt(np.einsum("ij,jk,ik->i", d, self.inverse, d))

    def alarm(self, F):
        return self.distance(F) > self.limit


def show(name, result):
    print(f"{name:<34}{result[0]:>8.1%}   " + "  ".join(f"{c} {s:.0%}" for c, s in result[1].items()))


def main():
    F = {n: windows(bearing.load(n)[0], bearing.FS, n) for n in ALL_FILES}
    label = {n: c for n, (c, _) in ALL_FILES.items()}
    print(f"{'CLASSIFIER, 4 classes':<34}balanced   right per class")
    for load in range(4):
        test = [n for n in bearing.FILES if ALL_FILES[n][1] == load]
        clf = forest([(label[n], F[n]) for n in bearing.FILES if n not in test])
        show(f"same bearings, unseen load {load} HP", balanced(clf, [(label[n], F[n]) for n in test]))
    healthy = F[97]
    cut = int(0.7 * len(healthy))                                    # one healthy recording for all sizes: split by time
    for size in (7, 14, 21):
        faults = [n for n in ALL_FILES if ALL_FILES[n][1] == 0 and n != 97]
        clf = forest([("normal", healthy[:cut])] + [(label[n], F[n]) for n in faults if SEVERITY[n] != size])
        show(f'unseen bearings, 0.0{size:02d}" defects',
             balanced(clf, [("normal", healthy[cut:])] + [(label[n], F[n]) for n in faults if SEVERITY[n] == size]))
    clf = forest([(label[n], F[n]) for n in ALL_FILES])
    machines = {name: [(stem, truth, windows(x, fs, i), rpm) for i, (stem, truth, x, fs, rpm, _) in enumerate(source())]
                for name, source in (("CWRU fan end", validate.fan_end), ("MFPT", validate.mfpt),
                                     ("SpectraQuest", validate.spectraquest))}
    for name, items in machines.items():
        show(f"unseen machine, {name}", balanced(clf, [(truth, f) for _, truth, f, _ in items]))

    print(f"\n{'BASELINE, healthy or changed':<34}{'false alarms':>13}{'found':>8}   found per class")
    machines["CWRU drive end"] = [(str(n), label[n], F[n], 0) for n in ALL_FILES]
    for name, items in machines.items():
        for held_out in (False, True):
            false, found = [], {}
            ok = [f for _, truth, f, _ in items if truth == "normal"]
            for i, f in enumerate(ok):
                # the first half of every healthy recording, or whole recordings at other loads and speeds
                base = Baseline(np.vstack([g for j, g in enumerate(ok) if j != i] if held_out else [g[: len(g) // 2] for g in ok]))
                false.append(base.alarm(f if held_out else f[len(f) // 2:]))
                for _, truth, g, _ in items:
                    if truth != "normal":
                        found.setdefault(truth, []).append(base.alarm(g))
            share = {c: np.concatenate(a).mean() for c, a in found.items()}
            print(f"{name + (', unseen load/speed' if held_out else ', known loads/speeds'):<38}"
                  f"{np.concatenate(false).mean():>9.1%}{np.mean(list(share.values())):>8.1%}   "
                  + "  ".join(f"{c} {s:.0%}" for c, s in share.items()))


if __name__ == "__main__":
    main()
