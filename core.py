import os
import numpy as np
import pandas as pd
import wfdb
from scipy.signal import butter, filtfilt

DATA_DIR = "data/mitdb"

AAMI = {**dict.fromkeys("NLRej", "N"), **dict.fromkeys("AaJS", "S"), **dict.fromkeys("VE", "V"), "F": "F", **dict.fromkeys("/fQ", "Q")}

CLASSES = ["N", "S", "V", "F", "Q"]

BASELINE_SECONDS = 300.0

PERSONAL = ["qrs_ms", "rr_ms", "r_amp", "p2p", "area"]

FLOOR = {"qrs_ms": 8.0, "rr_ms": 40.0, "r_amp": 0.08, "p2p": 0.10, "area": 0.004}

def download(records):
    missing = [r for r in records if not os.path.exists(f"{DATA_DIR}/{r}.atr")]
    if missing:
        wfdb.dl_database("mitdb", DATA_DIR, records=missing, annotators=["atr"])

def load_record(rec_id):
    """Return (signal in mV, sampling rate, beat sample positions, AAMI labels)."""
    rec = wfdb.rdrecord(f"{DATA_DIR}/{rec_id}")
    ann = wfdb.rdann(f"{DATA_DIR}/{rec_id}", "atr")
    sig = np.nan_to_num(rec.p_signal[:, rec.sig_name.index("MLII")].astype(float))
    keep = [(s, AAMI[y]) for s, y in zip(ann.sample, ann.symbol) if y in AAMI]
    return sig, float(rec.fs), np.array([k[0] for k in keep]), np.array([k[1] for k in keep])

def clean(sig, fs):
    b, a = butter(2, [0.5 / (fs / 2), 40 / (fs / 2)], btype="band")
    return filtfilt(b, a, sig)

def qrs_bounds(x, r, fs, frac=0.12):
    """Onset and offset sample of the QRS around annotation r (searches +/-160 ms)."""
    half, gap = int(0.16 * fs), max(2, int(0.022 * fs))
    lo, hi = max(1, r - half), min(len(x) - 1, r + half)
    slope = np.convolve(np.abs(np.gradient(x[lo:hi])), np.ones(5) / 5, mode="same")
    c, near = r - lo, int(0.06 * fs)
    core = slice(max(0, c - near), c + near)
    active = np.flatnonzero(slope > frac * slope[core].max())
    if len(active) == 0:
        return r - 1, r + 1
    groups = np.split(active, np.flatnonzero(np.diff(active) > gap) + 1)   # bridge short flat tops
    best = min(groups, key=lambda g: 0 if g[0] <= c <= g[-1] else min(abs(g[0] - c), abs(g[-1] - c)))
    return lo + best[0], lo + best[-1]

def beat_window(x, r, fs):
    """Fixed-length window around the R-peak, used to compare beat shapes."""
    pre, post = int(0.10 * fs), int(0.14 * fs)
    w = x[max(0, r - pre): r + post]
    if len(w) < pre + post:
        w = np.pad(w, (max(0, pre - r), max(0, r + post - len(x))), mode="edge")
    return w - np.median(w)

def beat_features(x, fs, peaks, i):
    """Label-free features of beat i. Uses only this beat and earlier R-R intervals."""
    r = int(peaks[i])
    on, off = qrs_bounds(x, r, fs)
    seg = x[on:off + 1] - x[on]
    rr = (peaks[i] - peaks[i - 1]) / fs * 1000 if i > 0 else np.nan
    prev = np.diff(peaks[max(0, i - 11):i]) / fs * 1000
    return {"qrs_ms": (off - on) / fs * 1000, "r_amp": x[r] - x[on], "p2p": np.ptp(seg), "area": np.abs(seg).sum() / fs,
            "rr_ms": rr, "rr_ratio": rr / np.median(prev) if len(prev) >= 3 else np.nan}

def corr(windows, template):
    a = windows - windows.mean(axis=-1, keepdims=True)
    t = template - template.mean()
    return (a @ t) / (np.linalg.norm(a, axis=-1) * np.linalg.norm(t) + 1e-12)

def build_baseline(df, windows, seconds=BASELINE_SECONDS):
    early = ((df.t <= seconds) & (df.rr_ratio.fillna(1) > 0.85)).to_numpy()
    if early.sum() < 5:
        return None
    template = np.median(windows[early], axis=0)
    use = early & (corr(windows, template) > 0.9)
    if use.sum() < 5:
        return None
    g = df[use]
    base = {"n": int(use.sum()), "template": np.median(windows[use], axis=0)}
    for f in PERSONAL:
        v = g[f].dropna()
        p5, p50, p95 = np.percentile(v, [5, 50, 95])
        base[f] = {"p5": p5, "med": p50, "p95": p95, "scale": max((p95 - p5) / 3.29, FLOOR[f])}
    return base

def add_personal(df, windows, base):
    df = df.copy()
    for f in PERSONAL:
        df[f"dev_{f}"] = (df[f] - base[f]["med"]) / base[f]["scale"]
    df["dev_shape"] = 1 - corr(windows, base["template"])
    df["outside_qrs"] = (df.qrs_ms > base["qrs_ms"]["p95"] + 4) | (df.qrs_ms < base["qrs_ms"]["p5"] - 4)
    df["outside_rr"] = df.rr_ms < 0.85 * base["rr_ms"]["med"]
    df["outside_shape"] = df.dev_shape > 0.1
    df["outside"] = df[["outside_qrs", "outside_rr", "outside_shape"]].any(axis=1)
    df["drift"] = df[["dev_qrs_ms", "dev_rr_ms", "dev_p2p"]].abs().clip(upper=5).mean(axis=1) + 5 * df.dev_shape.clip(0, 1)
    return df

def proba(model, X):
    out = pd.DataFrame(model.predict_proba(X), columns=model.classes_, index=X.index)
    return out.reindex(columns=CLASSES, fill_value=0.0)

def decide(p, th):
    """S or V is called when its probability passes its threshold; otherwise the likeliest other class."""
    pred = p[["N", "F", "Q"]].idxmax(axis=1).to_numpy()
    score = np.column_stack([p["S"] / th["S"], p["V"] / th["V"]])
    hit = score.max(axis=1) >= 1
    pred[hit] = np.array(["S", "V"])[score.argmax(axis=1)][hit]
    return pred

def cusum(z, slack=0.5):
    s, out = 0.0, []
    for v in np.nan_to_num(z):
        s = max(0.0, s + min(v, 5) - slack); out.append(s)
    return np.array(out)

def usual_beats(d):
    """On-time beats that still look like the person's baseline beat. Early or odd-shaped beats are counted separately."""
    return (d.rr_ratio > 0.85) & (d.dev_shape <= 0.1)

def minute_table(d, base, min_beats=20):
    """Per full minute after the baseline. Width comes from usual beats only, so ectopic beats cannot pose as gradual widening."""
    minute = (d.t // 60).astype(int)
    out = pd.DataFrame({"early": (d.rr_ratio <= 0.85).groupby(minute).mean(),
                        "odd_shape": (d.dev_shape > 0.1).groupby(minute).mean()})
    u = d[usual_beats(d)]
    g = u.groupby((u.t // 60).astype(int)).qrs_ms
    out["qrs_change_ms"] = (g.median() - base["qrs_ms"]["med"]).where(g.size() >= min_beats)
    out["cusum"] = cusum(out.qrs_change_ms / base["qrs_ms"]["scale"])   # one step per minute, not per beat
    return out

def drift_summary(d, base, minutes=10):
    last = d[d.t > d.t.max() - 60 * minutes]
    u = last[usual_beats(last)]
    other = f"{100 * (last.rr_ratio <= 0.85).mean():.0f}% of beats came early and {100 * (last.dev_shape > 0.1).mean():.0f}% had an unusual shape."
    if len(u) < max(30, 0.2 * len(last)):
        width = "there were too few usual-looking beats to judge a gradual change in QRS width"
    else:
        change = u.qrs_ms.median() - base["qrs_ms"]["med"]
        if abs(change) <= base["qrs_ms"]["scale"]:
            width = f"QRS width of usual-looking beats was within this person's normal variation ({change:+.0f} ms)"
        else:
            width = f"QRS width of usual-looking beats was {abs(change):.0f} ms {'above' if change > 0 else 'below'} this person's baseline"
    return f"In the last {minutes} minutes, {width}. {other} This is a research demo, not a diagnosis. If you have symptoms or concerns, see a doctor."
