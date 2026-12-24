"""Phase 4, step 12: train the edge model on my own recordings and export it to the firmware.

    python src/train_own.py             # report only
    python src/train_own.py --export    # also overwrite firmware/lib/bearing_edge/model.c

To go back to the CWRU model: python src/train_edge.py
"""
import argparse
from pathlib import Path

import numpy as np
from sklearn.ensemble import RandomForestClassifier

import edge
from record import OWN, load_session
from train_edge import MAX_DEPTH, N_TREES, export


def load_all(folder):
    """Features, label, session and speed of every window. One file = one session."""
    X, y, session, speed, synthetic = [], [], [], [], False
    for i, path in enumerate(sorted(Path(folder).glob("*.npz"))):
        W, meta = load_session(path)
        X += [edge.features(w) for w in W]
        y += [meta["label"]] * len(W)
        session += [i] * len(W)
        speed += [meta["speed"]] * len(W)
        synthetic |= bool(meta["synthetic"])
    return np.array(X), np.array(y), np.array(session), np.array(speed), synthetic


def model():
    # balanced: a longer recording of one label must not make the model favour it
    return RandomForestClassifier(N_TREES, max_depth=MAX_DEPTH, class_weight="balanced", random_state=0)


def hold_out(X, y, group):
    """Predict every group with a model that never saw it. NaN-label ('') where training is impossible."""
    pred, conf = np.full(len(y), "", dtype=object), np.zeros(len(y))
    for g in np.unique(group):
        test = group == g
        if set(y[~test]) != set(y):          # a label exists only in this group: nothing to learn it from
            continue
        p = (clf := model().fit(X[~test], y[~test])).predict_proba(X[test])
        pred[test], conf[test] = clf.classes_[p.argmax(1)], p.max(1)
    return pred, conf


def balanced_accuracy(y, pred):
    """Mean of the per-class accuracies, so always answering 'normal' scores 1 / number of classes."""
    ok = pred != ""
    if set(y[ok]) != set(y):
        return float("nan")
    return float(np.mean([(pred[ok & (y == c)] == c).mean() for c in np.unique(y)]))


def report(name, y, pred, conf, group):
    print(f"\n{name}: balanced accuracy {balanced_accuracy(y, pred):.3f} (guessing = {1 / len(set(y)):.2f})")
    for g in np.unique(group):
        for c in np.unique(y[group == g]):
            m = (group == g) & (y == c)
            if (pred[m] == "").all():
                print(f"  {g!s:>6} {c:<10} skipped: no other group has every label")
            else:
                print(f"  {g!s:>6} {c:<10} {m.sum():5d} windows, correct {(pred[m] == c).mean():6.1%}, "
                      f"mean confidence {conf[m].mean():.2f}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=OWN)
    ap.add_argument("--export", action="store_true", help="write model.c for the firmware")
    ap.add_argument("--allow-synthetic", action="store_true", help="export even if the data is simulated")
    args = ap.parse_args(argv)

    X, y, session, speed, synthetic = load_all(args.data)
    if not len(X):
        raise SystemExit(f"no recordings in {args.data}: run src/record.py first")
    sessions = {c: len(set(session[y == c])) for c in np.unique(y).tolist()}
    print(f"{len(X)} windows, sessions per label: {sessions}")
    if len(sessions) < 2 or min(sessions.values()) < 2:
        raise SystemExit("need at least 2 labels and 2 sessions of each, otherwise there is nothing honest to test on")
    if synthetic:
        print("WARNING: simulated data. This tests the scripts, not a fan.")

    report("Leave one session out", y, *hold_out(X, y, session), session)
    if len(set(speed)) > 1:                  # step 14: does it survive a speed it never saw?
        report("Leave one speed out (V)", y, *hold_out(X, y, speed), speed)

    if not args.export:
        return
    if synthetic and not args.allow_synthetic:
        raise SystemExit("\nnot exported: simulated data must not end up in the firmware (--allow-synthetic to force)")
    clf = model().fit(X, y)
    # 'normal' first, so index 0 means healthy in every model
    order = sorted(clf.classes_.tolist(), key=lambda c: (c != "normal", c))
    y_idx = np.array([order.index(c) for c in y])
    clf = model().fit(X, y_idx)
    out = export(clf, order, "simulated data" if synthetic else "own recordings")
    proba = clf.predict_proba(X)
    c = np.array([edge.c_predict_features(f)[1] for f in X])
    assert edge.model_classes() == order and np.abs(c - proba).max() < 1e-5, "C model differs from scikit-learn"
    print(f"\nwrote {out} ({out.stat().st_size / 1024:.1f} kB), classes {order}, C == scikit-learn")


if __name__ == "__main__":
    main()
