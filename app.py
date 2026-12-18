import joblib, numpy as np, pandas as pd, streamlit as st, plotly.graph_objects as go
from scipy.signal import resample_poly
from wfdb.processing import xqrs_detect
import core

st.set_page_config(page_title="RhythmCheck (research demo)", layout="wide")
st.title("RhythmCheck")
st.error("Research demo only. Not a diagnostic tool and not medical advice. If you feel unwell, see a doctor.")
FS = 360

@st.cache_resource
def load_bundle():
    return joblib.load("bundle.joblib")

@st.cache_data(show_spinner="Loading the demo record...")
def demo_record(rec_id):
    core.download([rec_id])
    sig, fs, peaks, _ = core.load_record(rec_id)
    return sig, peaks

def find_peaks(sig):
    x = core.clean(sig, FS)
    found, near = xqrs_detect(sig=x, fs=FS, verbose=False), int(0.05 * FS)
    snapped = [max(0, p - near) + int(np.argmax(np.abs(x[max(0, p - near):p + near]))) for p in found]
    return np.unique(snapped).astype(int)

@st.cache_data(show_spinner="Analysing beats...")
def analyse(sig, peaks, seconds):
    b = load_bundle()
    x = core.clean(sig, FS)
    df = pd.DataFrame([core.beat_features(x, FS, peaks, i) for i in range(len(peaks))])
    df["t"], df["sample"] = peaks / FS, peaks
    windows = np.array([core.beat_window(x, int(r), FS) for r in peaks])
    base = core.build_baseline(df, windows, seconds)
    if base is None or base["n"] < 30:
        return None
    df = core.add_personal(df, windows, base)
    d = df[(df.t > seconds)].dropna(subset=["rr_ratio"]).copy()
    if d.empty:
        return None
    p = core.proba(b["model"], d[b["cols"]])
    d["call"] = core.decide(p, b["thresholds"])
    d["v_score"] = p.V
    d["review"] = d.call.isin(["S", "F", "Q"]) | d.v_score.between(0.3, 0.8) | ((d.call == "N") & d.outside)
    return d, base, x

page = st.sidebar.radio("Page", ["Analyse", "Limitations / model card"])
if page != "Analyse":
    st.markdown("""
**What it does:** compares each beat with the same person's earlier beats and with patterns learned from other people (MIT-BIH DS1).

**Tested on:** MIT-BIH DS2 patients, one lead (MLII), expert-marked beat positions.

| Class | Recall | Precision |
|---|---|---|
| Ventricular (V) | 0.83 | 0.97 |
| Supraventricular (S) | 0.14 | 0.43 |

**Know before trusting it**
- Most S beats are missed. A beat without a flag is not proof of a normal beat.
- S probabilities are not reliable, so only the V score is shown.
- Uploaded files use an automatic beat detector whose accuracy has **not** been measured here.
- If the baseline period is mostly abnormal, abnormal beats may be treated as that person's normal.
- Drift did not predict abnormal beats in testing. Nothing here shows that a condition is developing.
""")
    st.stop()

source = st.sidebar.radio("ECG", ["Demo record", "Upload CSV"])
if source == "Demo record":
    rec_id = st.sidebar.selectbox("MIT-BIH record (not used in training)", load_bundle()["demo_records"])
    sig, peaks = demo_record(rec_id)
    seconds = 300
else:
    st.sidebar.caption("One lead (ideally MLII), values in mV, one sample per row. At least 3 minutes.")
    up = st.sidebar.file_uploader("CSV file", type="csv")
    rate = st.sidebar.number_input("Sampling rate (Hz)", 100, 1000, FS)
    if up is None:
        st.info("Upload a CSV file, or switch to a demo record.")
        st.stop()
    table = pd.read_csv(up)
    column = st.sidebar.selectbox("Signal column", table.select_dtypes("number").columns)
    if column is None:
        st.warning("No numeric column found."); st.stop()
    sig = table[column].dropna().to_numpy(float)
    if len(sig) / rate < 180:
        st.warning("The recording is shorter than 3 minutes."); st.stop()
    if int(rate) != FS:
        sig = resample_poly(sig, FS, int(rate))
    seconds = st.sidebar.slider("Baseline length (seconds)", 60, int(min(300, len(sig) / FS - 60)), 120)
    peaks = find_peaks(sig)

out = analyse(sig, peaks, seconds) if len(peaks) > 40 else None
if out is None:
    st.warning("Could not build a reliable personal baseline from this recording (too few clean beats)."); st.stop()
d, base, x = out

c1, c2, c3, c4 = st.columns(4)
c1.metric("Beats analysed", len(d))
c2.metric("Called ventricular", int((d.call == "V").sum()))
c3.metric("Called supraventricular", int((d.call == "S").sum()))
c4.metric("Needs human review", int(d.review.sum()))

st.subheader("Waveform")
first, last = int(seconds), int(len(x) / FS) - 10
start = st.slider("Start time (seconds)", first, max(last, first + 1), first)
a, b = start * FS, (start + 10) * FS
fig = go.Figure(go.Scatter(x=np.arange(a, min(b, len(x))) / FS, y=x[a:b], mode="lines", line=dict(color="grey"), showlegend=False))
view = d[(d["sample"] >= a) & (d["sample"] < b)]
for call, colour in [("N", "green"), ("S", "orange"), ("V", "red"), ("F", "purple"), ("Q", "black")]:
    g = view[view.call == call]
    if len(g):
        text = [f"V score {v:.2f}" + ("<br>needs human review" if r else "") for v, r in zip(g.v_score, g.review)]
        fig.add_trace(go.Scatter(x=g.t, y=x[g["sample"]], mode="markers", name=call, text=text, marker=dict(color=colour, size=10)))
for t in view[view.review].t:
    fig.add_vrect(x0=t - 0.2, x1=t + 0.3, fillcolor="orange", opacity=0.15, line_width=0)
fig.update_layout(xaxis_title="seconds", yaxis_title="mV", height=350)
st.plotly_chart(fig)
st.caption("Shaded beats need human review. N = normal, S = supraventricular, V = ventricular, F = fusion, Q = other.")

st.subheader("Change from this person's own baseline")
st.write(core.drift_summary(d, base))
m = core.minute_table(d, base)
st.write("Share of early and odd-shaped beats per minute")
st.line_chart(100 * m[["early", "odd_shape"]].rename(columns={"early": "early %", "odd_shape": "odd shape %"}))
st.write("QRS width change in usual-looking beats (ms). Gaps mean too few such beats.")
st.line_chart(m[["qrs_change_ms"]])

st.subheader("This person's baseline ranges")
st.table(pd.DataFrame({k: [base[k]["p5"], base[k]["med"], base[k]["p95"]] for k in ["qrs_ms", "rr_ms", "r_amp"]}, index=["low (5%)", "typical", "high (95%)"]).round(2))
