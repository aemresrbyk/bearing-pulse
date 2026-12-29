"""Does src/diagnose.py hold on machines it was not tuned on? Nothing here is fitted or adjusted.

    python src/validate.py                # needs data/raw/{mfpt,spectraquest,fanend}, see data/README.md
    python src/validate.py --plain        # the rule without whitening, as published in December 2026

The rule (whitening, 2-5 kHz envelope band, 1.5 % tolerance, name a part only from 25x the noise floor) was fixed
on CWRU drive-end recordings and committed before the fan-end recordings were opened for the first time. MFPT and
SpectraQuest are weaker evidence for it: how the older rule failed there was known when whitening was chosen. Each recording is cut into 1 s blocks and every block gets one of these answers:

    right     named the damaged part, or found no signature on a healthy bearing
    wrong     named another part, or named any part on a healthy bearing
    unclear   something repeats, but too weak to name a part
    missed    no signature found although the bearing is damaged
"""
import argparse
import re

import numpy as np
import scipy.io
from scipy import signal

import bearing
import diagnose

ANSWERS = ["right", "wrong", "unclear", "missed"]
MFPT = dict(balls=8, ball_d=0.235, pitch_d=1.245)           # NICE bearing, inches
SPECTRAQUEST = dict(balls=8, ball_d=0.34, pitch_d=1.49)     # MB ER-10K, inches
SKF_6203 = dict(balls=8, ball_d=0.2656, pitch_d=1.122)      # CWRU fan-end bearing, inches
FAN_END = {**dict.fromkeys(range(270, 282), "inner"), **dict.fromkeys(range(282, 294), "ball"),
           **dict.fromkeys([*range(294, 298), 313, *range(315, 319)], "outer")}
SQ_NAMES = {"HB": "normal", "IRF": "inner", "ORF": "outer", "BF": "ball"}


def mfpt():
    """(file, true condition, signal, sample rate, rpm, geometry) for every recording"""
    for p in sorted((bearing.RAW / "mfpt").glob("*.mat")):
        b = scipy.io.loadmat(p, squeeze_me=True)["bearing"]
        truth = "normal" if "baseline" in p.stem else "inner" if "Inner" in p.stem else "outer"
        yield p.stem, truth, b["gs"].item(), float(b["sr"].item()), 60 * float(b["rate"].item()), MFPT


def spectraquest():
    for p in sorted((bearing.RAW / "spectraquest").glob("*.mat")):
        code, rpm = re.match(r"([A-Z]+)_(\d+)_", p.stem).groups()
        # Z points out of the housing. Picked before looking at any result.
        x = scipy.io.loadmat(p, variable_names=["Data1_AI_3_Zaxis"])["Data1_AI_3_Zaxis"].ravel()
        yield p.stem, SQ_NAMES[code], x, 12_800.0, float(rpm), SPECTRAQUEST


def fan_end():
    """The other bearing of the CWRU rig, another type, with its own sensor. Healthy: the same sensor in the baseline files."""
    for num, truth in FAN_END.items():
        p = bearing.RAW / "fanend" / f"{num}.mat"
        if p.exists():
            m = scipy.io.loadmat(p)
            yield str(num), truth, m[f"X{num}_FE_time"].ravel(), 12_000.0, m[f"X{num}RPM"].item(), SKF_6203
    for num in (97, 98, 99, 100):
        m = scipy.io.loadmat(bearing.RAW / f"{num}.mat")
        x = signal.resample_poly(m[f"X{num:03d}_FE_time"].ravel(), 1, 4)
        yield str(num), "normal", x, 12_000.0, bearing.load(num)[1], SKF_6203


def judge(truth, verdict, ratio, strong=diagnose.STRONG):
    if verdict is None:
        return "right" if truth == "normal" else "missed"
    if ratio < strong:
        return "unclear"
    return "right" if verdict == truth else "wrong"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--find-speed", action="store_true", help="read the shaft speed from each recording")
    ap.add_argument("--files", action="store_true", help="one line per recording")
    ap.add_argument("--plain", action="store_true", help="without whitening")
    args = ap.parse_args(argv)
    strong = diagnose.STRONG_PLAIN if args.plain else diagnose.STRONG
    for name, source in (("MFPT", mfpt), ("SpectraQuest", spectraquest), ("CWRU fan end", fan_end)):
        total, recordings = {}, {}
        for stem, truth, x, fs, rpm, geometry in source():
            if args.find_speed:
                found = diagnose.find_speed(x, fs, rpm)
                if args.files:
                    print(f"  {stem}: nominal {rpm:.0f}, found {found and round(found, 1)} rpm")
                rpm = found or rpm
            freqs, n, got = diagnose.fault_freqs(rpm, **geometry), int(fs), dict.fromkeys(ANSWERS, 0)
            best = []
            for i in range(0, len(x) - n + 1, n):
                verdict, ev, _ = diagnose.diagnose(x[i:i + n], fs, freqs, whitening=not args.plain)
                got[judge(truth, verdict, ev[0].ratio, strong)] += 1
                best.append((ev[0].fault, ev[0].ratio))
            recordings[truth] = recordings.get(truth, 0) + 1
            total[truth] = {a: total.get(truth, {}).get(a, 0) + got[a] for a in ANSWERS}
            if args.files:
                print(f"  {stem:<26}{truth:<8}" + " ".join(f"{a} {got[a]:<3}" for a in ANSWERS)
                      + f" strongest: {max(set(b[0] for b in best), key=[b[0] for b in best].count)}"
                        f", median {np.median([b[1] for b in best]):.0f}x")
        if not total:
            print(f"{name}: no files, see data/README.md")
            continue
        print(f"\n{name:<14}{'recordings':>11}{'blocks':>8}" + "".join(f"{a:>9}" for a in ANSWERS))
        for truth, got in total.items():
            print(f"{truth:<14}{recordings[truth]:>11}{sum(got.values()):>8}" + "".join(f"{got[a]:>9}" for a in ANSWERS))


if __name__ == "__main__":
    main()
