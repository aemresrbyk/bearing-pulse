"""Explainable bearing diagnosis for one recording. Runs offline and needs no training data.

    python src/diagnose.py data/raw/105.mat --fs 12000 --rpm 1797 --html report.html
    python src/diagnose.py data/raw/105.mat data/raw/130.mat --fs 12000 --rpm 1797    # several files: one line each
    python src/diagnose.py data/raw/13[0-3].mat --fs 12000 --rpm 1760 --find-speed     # speed only roughly known
    python src/diagnose.py pump.csv --fs 25600 --rpm 1480 --balls 8 --ball-d 7.9 --pitch-d 34.5

A classifier says "inner race, 0.91". This says why: which fault frequency the bearing geometry
predicts, whether the envelope spectrum has a peak there, and how unlikely that peak is in plain noise.
The HTML report is one file with the plots inside; it loads nothing from the network.
"""
import argparse
import base64
import html
import io
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy import signal, stats

import bearing

FAULTS = {"outer": "BPFO", "inner": "BPFI", "ball": "2xBSF"}
WHY = {
    "outer": "every ball that rolls over a defect on the outer race makes one click",
    "inner": "the inner race turns with the shaft and its defect meets the balls at this rate",
    "ball": "a damaged ball hits both races once per spin, so it clicks at twice its spin frequency",
}
TOLERANCE = 0.015     # balls slip a little, so real peaks sit up to 1-2 % off the formula
STRONG = 25           # below this many times the noise floor the report does not name the damaged part.
                      # Set on CWRU drive-end recordings only: right answers were 47x and more, wrong ones 13x at most
STRONG_PLAIN = 150    # the same limit without whitening, as used until December 2026
SPEED_LIMIT = 30      # plain noise stays below 10, CWRU recordings reach 36 and more
P_LIMIT = 1e-4        # a peak this strong appears in plain noise less than once in 10 000 looks


def whiten(x):
    """Cepstrum pre-whitening: every frequency gets the same magnitude, only the phase stays.

    Shaft and gear lines are steady tones and shrink to the level of one noise bin. Bearing clicks slip, so their energy
    is spread over many bins and their timing, which is in the phase, survives.
    Borghesani et al. 2013, doi 10.1016/j.ymssp.2012.11.001
    """
    X = np.fft.rfft(x - x.mean())
    return np.fft.irfft(X / np.maximum(np.abs(X), 1e-12 * np.abs(X).max()), len(x))


@dataclass
class Evidence:
    fault: str
    expected: float      # Hz, from geometry
    found: float         # Hz, strongest bin near it
    ratio: float         # peak power / noise floor
    p: float             # chance of such a peak if there were only noise
    harmonics: list      # power ratio at 2x and 3x, supporting evidence only


def fault_freqs(rpm, balls=bearing.N_BALLS, ball_d=bearing.BALL_D, pitch_d=bearing.PITCH_D, angle=0.0):
    fr, r = rpm / 60, ball_d / pitch_d * np.cos(np.radians(angle))
    return {"shaft": fr, "outer": balls / 2 * fr * (1 - r), "inner": balls / 2 * fr * (1 + r),
            "ball": pitch_d / ball_d * fr * (1 - r ** 2)}


def pick_band(fs, band=None):
    """Resonance band to demodulate. Phase 1 used 2-5 kHz; keep it inside what the sample rate allows."""
    lo, hi = band or (2000, 5000)
    hi = min(hi, 0.45 * fs)
    if lo <= 0 or hi - lo < 500:
        raise ValueError(f"at {fs:g} Hz there is no usable band above {lo:g} Hz: "
                         "the ringing that carries the fault frequency was not recorded")
    return lo, hi


def find_speed(x, fs, rpm, span=0.04, harmonics=6):
    """Shaft speed near `rpm`, read from the vibration itself. Returns rpm, or None if no speed stands out.

    Every machine is slightly unbalanced or misaligned, so the plain spectrum has lines at 1x, 2x, 3x ... the shaft
    speed. The speed whose multiples collect the most energy above the noise floor wins.
    """
    x = np.asarray(x, dtype=float).ravel()[: int(20 * fs)]
    n = 4 * len(x)
    P = np.abs(np.fft.rfft((x - x.mean()) * np.hanning(len(x)), n)) ** 2
    df, guess = fs / n, rpm / 60
    f = guess * np.linspace(1 - span, 1 + span, 801)
    score = np.zeros(len(f))
    for h in range(1, harmonics + 1):
        a, b = int(h * guess * (1 - 1.5 * span) / df), int(h * guess * (1 + 1.5 * span) / df) + 2
        score += np.log(np.maximum(np.interp(h * f, np.arange(a, b) * df, P[a:b]) / np.median(P[a:b]), 1))
    return 60 * f[score.argmax()] if score.max() > SPEED_LIMIT else None


def speed_warning(x, fs, rpm):
    """A wrong shaft speed is the easiest way to a wrong answer, so compare it with the signal where that is possible."""
    found = find_speed(x, fs, rpm)
    if found and abs(found / rpm - 1) > 0.01:
        return (f"The vibration looks like {found:.0f} rpm, not {rpm:g}. Check the speed: "
                "1 % is enough to look for the damage in the wrong place.")


def envelope_power(x, fs, band, seconds=1.0):
    """Power spectrum of the envelope, averaged over 1 s blocks. Returns freqs, power, number of blocks."""
    n = min(int(seconds * fs), len(x))
    sos = signal.butter(4, band, btype="bandpass", fs=fs, output="sos")
    env = np.abs(signal.hilbert(signal.sosfiltfilt(sos, x)))
    B = env[: len(env) // n * n].reshape(-1, n)
    B = (B - B.mean(1, keepdims=True)) * np.hanning(n)
    return np.fft.rfftfreq(n, 1 / fs), (np.abs(np.fft.rfft(B)) ** 2).mean(0), len(B)


def look(f, P, blocks, f0, shaft):
    """Strongest bin near f0: (frequency, ratio to the noise floor, p-value)."""
    df = f[1]
    near = np.abs(f - f0) <= max(TOLERANCE * f0, df)
    around = (np.abs(f - f0) <= max(0.2 * f0, 20 * df)) & ~near & (f > 2 * df)
    around &= np.abs(f - shaft * np.round(f / shaft)) > 1.5 * df      # shaft harmonics are not noise
    # In noise each bin of the averaged spectrum follows a Gamma(blocks) distribution
    dist = stats.gamma(blocks, scale=1 / blocks)
    floor = np.median(P[around]) / dist.median()
    k = np.flatnonzero(near)[P[near].argmax()]
    ratio = P[k] / floor
    return f[k], ratio, -np.expm1(near.sum() * np.log1p(-min(dist.sf(ratio), 1 - 1e-16)))


def diagnose(x, fs, freqs, band=None, whitening=True):
    """Returns (verdict, evidence sorted by strength, spectrum). Verdict None = no fault signature found."""
    x = np.asarray(x, dtype=float).ravel()
    if not np.isfinite(x).all() or x.std() == 0:
        raise ValueError("the signal is constant or contains NaN / inf")
    if len(x) < fs:
        raise ValueError(f"need at least 1 s of signal, got {len(x) / fs:.2f} s")
    f, P, blocks = envelope_power(whiten(x) if whitening else x, fs, pick_band(fs, band))
    ev = []
    for fault in FAULTS:
        found, ratio, p = look(f, P, blocks, freqs[fault], freqs["shaft"])
        harmonics = [look(f, P, blocks, h * freqs[fault], freqs["shaft"])[1] for h in (2, 3)]
        ev.append(Evidence(fault, freqs[fault], found, ratio, p, harmonics))
    ev.sort(key=lambda e: -e.ratio)
    # The fundamental must stand out by itself: 3xBPFO and 2xBPFI nearly coincide, so harmonics can mislead
    return (ev[0].fault if ev[0].p < P_LIMIT else None), ev, (f, P)


def explain(verdict, ev, seconds):
    top = ev[0]
    if verdict is None:
        return (f"No bearing fault signature found in {seconds:.1f} s of signal. The strongest candidate, "
                f"{FAULTS[top.fault]}, is only {top.ratio:.1f}x the noise floor. This does not prove the bearing "
                "is healthy: early, very severe or differently shaped damage can lack this signature.")
    if top.ratio < STRONG:
        return (f"Something repeats in the vibration, but it is too weak to name the damaged part. The strongest "
                f"candidate is {FAULTS[verdict]} at {top.found:.1f} Hz, {top.ratio:.0f}x the noise floor. In the test "
                "data answers this weak were often wrong about the part, and some came from healthy bearings. Inspect the bearing or measure again.")
    return (f"Signature of a defect on the {verdict + (' race' if verdict != 'ball' else '')}. The bearing geometry "
            f"predicts clicks at {top.expected:.1f} Hz ({FAULTS[verdict]}); the envelope spectrum has a peak at "
            f"{top.found:.1f} Hz, {top.ratio:.0f}x the noise floor. Reason: {WHY[verdict]}.")


def one_line(verdict, ev):
    answer = "no signature" if verdict is None else verdict if ev[0].ratio >= STRONG else "part unclear"
    return f"{answer:<14}{FAULTS[ev[0].fault]:<6}{ev[0].ratio:8.0f}x noise"


def _p(p):
    return f"{p:.1e}" if p >= 1e-12 else "< 1e-12"


# ---------- report ----------

def _png(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=130, bbox_inches="tight")
    return base64.b64encode(buf.getvalue()).decode()


def write_html(path, name, x, fs, rpm, verdict, ev, spectrum):
    from matplotlib.figure import Figure
    f, P = spectrum
    colors = {"outer": "#c2410c", "inner": "#1d4ed8", "ball": "#15803d"}
    fig = Figure(figsize=(10, 3.4))
    ax = fig.subplots()
    top_f = 3.4 * max(e.expected for e in ev)
    m = (f > 2) & (f < top_f)
    ax.plot(f[m], np.sqrt(P[m] / P[m].max()), color="#334155", lw=0.8)
    for e in ev:
        for h in (1, 2, 3):
            ax.axvline(h * e.expected, color=colors[e.fault], ls="-" if h == 1 else ":", lw=1.2, alpha=0.7,
                       label=f"{FAULTS[e.fault]} {e.expected:.1f} Hz" if h == 1 else None)
    ax.set(xlabel="Hz", ylabel="envelope amplitude (relative)", xlim=(0, top_f))
    ax.legend(title="predicted (dotted: harmonics)", loc="upper right")
    fig2 = Figure(figsize=(10, 2.2))
    ax = fig2.subplots()
    n = min(len(x), int(0.2 * fs))
    ax.plot(np.arange(n) / fs * 1000, x[:n], color="#334155", lw=0.6)
    ax.set(xlabel="ms", ylabel="acceleration")
    rows = "".join(
        f"<tr><td>{e.fault}</td><td>{FAULTS[e.fault]}</td><td>{e.expected:.1f}</td><td>{e.found:.1f}</td>"
        f"<td>{e.ratio:.1f}x</td><td>{_p(e.p)}</td><td>{e.harmonics[0]:.1f}x, {e.harmonics[1]:.1f}x</td></tr>" for e in ev)
    title = ("No fault signature found" if verdict is None else
             f"Fault signature: {verdict}" if ev[0].ratio >= STRONG else "Weak signature, damaged part unclear")
    Path(path).write_text(f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{html.escape(title)}</title><style>
body {{ font: 16px/1.5 system-ui, sans-serif; color: #0f172a; background: #fff; max-width: 960px; margin: 2rem auto; padding: 0 1rem }}
img {{ max-width: 100% }} table {{ border-collapse: collapse }} .wide {{ overflow-x: auto }}
td, th {{ text-align: left; padding: .4rem .9rem .4rem 0; border-bottom: 1px solid #cbd5e1; white-space: nowrap }}
</style></head><body>
<h1>{html.escape(title)}</h1>
<p>{html.escape(explain(verdict, ev, len(x) / fs))}</p>
<p>File {html.escape(name)}, {len(x) / fs:.1f} s at {fs:g} Hz, shaft {rpm:g} rpm.</p>
<h2>Envelope spectrum</h2><img alt="Envelope spectrum with predicted fault frequencies" src="data:image/png;base64,{_png(fig)}">
<h2>Evidence</h2><div class="wide"><table><tr><th>Fault</th><th>Frequency</th><th>Predicted Hz</th><th>Found Hz</th>
<th>Peak / noise</th><th>Chance in noise</th><th>2nd, 3rd harmonic</th></tr>{rows}</table></div>
<h2>Raw signal, first {n / fs * 1000:.0f} ms</h2><img alt="Raw vibration signal" src="data:image/png;base64,{_png(fig2)}">
<h2>Limits</h2><p>Only bearing defects are checked, not imbalance or misalignment. The result is only as good as
the shaft speed and the bearing geometry it was given. It is a hint for a technician, not a decision to stop or run a machine.</p>
</body></html>""", encoding="utf-8")


def read_signal(path, key=None):
    """.mat, .npy, .npz or a one-column .csv / .txt -> 1-D array."""
    path = Path(path)
    if path.suffix == ".mat":
        import scipy.io
        d = {k: v for k, v in scipy.io.loadmat(path).items() if not k.startswith("__")}
        if key is None:                      # CWRU naming; the file number picks the right key in 99.mat
            keys = [k for k in d if k.endswith("_DE_time")]
            own = [k for k in keys if path.stem.isdigit() and k == f"X{int(path.stem):03d}_DE_time"]
            keys = own or keys
            if len(keys) != 1:
                raise ValueError(f"choose a signal with --key: {', '.join(d)}")
            key = keys[0]
        x = d[key]
    elif path.suffix == ".npz":
        with np.load(path) as d:
            x = d[key or "x"]
    elif path.suffix == ".npy":
        x = np.load(path)
    else:
        x = np.loadtxt(path, delimiter=",", ndmin=2)
        if x.shape[1] != 1:
            x = x[:, int(key or 0)]
    return np.asarray(x, dtype=float).ravel()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", nargs="+")
    ap.add_argument("--fs", type=float, required=True, help="sample rate, Hz")
    ap.add_argument("--rpm", type=float, required=True, help="shaft speed")
    ap.add_argument("--find-speed", action="store_true", help="--rpm is only approximate (4 %%): read it from the signal")
    ap.add_argument("--key", help=".mat / .npz variable, or .csv column number (from 0)")
    ap.add_argument("--balls", type=int, default=bearing.N_BALLS, help="default bearing: SKF 6205 (CWRU)")
    ap.add_argument("--ball-d", type=float, default=bearing.BALL_D, help="same unit as --pitch-d")
    ap.add_argument("--pitch-d", type=float, default=bearing.PITCH_D)
    ap.add_argument("--angle", type=float, default=0.0, help="contact angle, degrees")
    ap.add_argument("--band", type=float, nargs=2, metavar=("LOW", "HIGH"), help="resonance band, Hz")
    ap.add_argument("--html", help="write a self-contained report")
    a = ap.parse_args(argv)

    def prepare(name):
        x, rpm = read_signal(name, a.key), a.rpm
        if a.find_speed:
            rpm = find_speed(x, a.fs, rpm)
            if rpm is None:
                raise ValueError(f"no shaft speed stands out near {a.rpm:g} rpm: measure it and leave out --find-speed")
        return x, rpm, fault_freqs(rpm, a.balls, a.ball_d, a.pitch_d, a.angle)

    if len(a.file) > 1:
        if a.html:
            ap.error("--html works with one file")
        for name in a.file:             # one unreadable file must not stop the rest
            try:
                x, rpm, freqs = prepare(name)
                print(f"{Path(name).name:<28}{one_line(*diagnose(x, a.fs, freqs, a.band)[:2])}  at {rpm:.0f} rpm")
            except (ValueError, KeyError, OSError) as e:
                print(f"{Path(name).name:<28}error: {e}")
        return
    try:
        x, rpm, freqs = prepare(a.file[0])
        verdict, ev, spec = diagnose(x, a.fs, freqs, a.band)
    except (ValueError, KeyError, OSError) as e:
        raise SystemExit(f"error: {e}")
    if a.find_speed:
        print(f"shaft speed read from the signal: {rpm:.0f} rpm")
    elif warning := speed_warning(x, a.fs, rpm):
        print(f"WARNING: {warning}")
    print(explain(verdict, ev, len(x) / a.fs))
    for e in ev:
        print(f"  {e.fault:<6} {FAULTS[e.fault]:<6} predicted {e.expected:6.1f} Hz, found {e.found:6.1f} Hz, "
              f"{e.ratio:7.1f}x noise, p {_p(e.p)}")
    if a.html:
        write_html(a.html, Path(a.file[0]).name, x, a.fs, round(rpm, 1), verdict, ev, spec)
        print(f"wrote {a.html}")


if __name__ == "__main__":
    main()
