# RhythmCheck: personal-baseline ECG triage

> **Research demo only. Not a diagnostic tool and not medical advice.**

A beat that is normal for one person can be unusual for another. RhythmCheck compares each heartbeat with the same person's earlier beats and tests whether that helps find supraventricular (S) and ventricular (V) beats in patients the model has never seen.

**Website:** https://ramshazuberi81-research.github.io/rhythmcheck/

## Main finding

Adding personal-baseline features cut false alarms from 130 to 12 per 1000 normal beats. It did **not** clearly improve detection. The F1 gains for S and V are within noise (patient-level bootstrap 95% intervals include zero), recall did not rise, and most S beats were missed.

![Comparison of population-only, personal-only and combined models](images/results.png)

*How to read it: each panel compares three setups on patients the model never saw. Higher is better for recall and precision. For false alarms, lower is better.*

| Setup | S recall | S precision | S F1 | V recall | V precision | V F1 | False alarms per 1000 N |
|---|---|---|---|---|---|---|---|
| Always predict normal | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0 |
| Population range rule | 0.16 | 0.18 | 0.17 | 0.48 | 0.70 | 0.57 | 29 |
| Personal range rule | 0.17 | 0.12 | 0.14 | 0.96 | 0.41 | 0.58 | 149 |
| Model, population only | 0.21 | 0.08 | 0.12 | 0.88 | 0.72 | 0.79 | 130 |
| Model, personal only | 0.10 | 0.33 | 0.15 | 0.94 | 0.69 | 0.80 | 39 |
| Model, combined | 0.14 | 0.43 | 0.22 | 0.83 | 0.97 | 0.90 | 12 |

Combined vs. population-only F1 change (95% bootstrap interval over patients): S -0.03 to +0.59, V -0.04 to +0.27. The combined model's F recall was 0.30 and precision 0.29.

Per-patient results vary. Combined V recall fell in some records (105: 0.79 to 0.21, 210: 0.61 to 0.32, 213: 0.99 to 0.53).

## Method

- **Data:** MIT-BIH Arrhythmia Database, MLII lead, AAMI classes N, S, V, F, Q.
- **Split by patient:** DS1 trains and DS2 tests (de Chazal et al.). Record 202 is removed from testing because it is the same person as record 201 in training. Paced records are excluded. Record 108 was skipped because no reliable baseline could be built.
- **Personal baseline:** first 5 minutes of each record, built without reading beat labels. Scoring starts after it.
- **Model:** random forest with class weights. S and V thresholds are chosen on DS1 only.
- **Beat positions:** taken from the expert annotations, so beat detection is not part of these results.

## Results in pictures

### One person's range next to the population range

![QRS width of record 200 with personal and population ranges](images/patient_qrs_range.png)

*How to read it: the grey band is the range for most people, the green band is this one person's own range. Blue dots are normal beats, red are ventricular. The dashed line marks the end of the 5-minute baseline. The automatic width estimate is noisy: some normal beats measure above 200 ms.*

### Confusion matrix (combined model)

![Row-normalised confusion matrix](images/confusion_matrix.png)

*How to read it: each row is the true beat type and shows where those beats were sent. The S row shows most supraventricular beats being called normal.*

### Calibration

![Reliability diagrams for S and V](images/calibration.png)

*How to read it: points near the dashed line mean the predicted probability matches how often the beat really was that type. V probabilities are far more useful than S probabilities, which are no better than the base rate. The app therefore shows only the V score.*

### Synthetic sensitivity tests

These alter real normal beats and re-run the model. They show **model sensitivity, not how arrhythmia develops**.

![Effect of widening the QRS and moving a beat earlier](images/synthetic_sweep.png)

*How to read it: real normal beats were stretched wider (left) or moved earlier (right) on the computer. The lines show how often the model started flagging them. This is synthetic.*

![Fraction of beats flagged by QRS stretch and R-R fraction](images/synthetic_heatmap.png)

*How to read it: darker cells mean more beats were flagged when both changes were combined. Only 30 of 105 beats changed their call at any width, so there is no single flip width.*

## What failed

- **S detection:** record 232 holds 1,167 of the 1,553 test S beats and the combined model found none of them. Its baseline probably learned an abnormal rhythm as normal (not verified).
- **Recall:** personal features did not raise recall. Combined V recall was 0.83 vs. 0.88, and S recall 0.14 vs. 0.21, for population only.
- **Early warning:** drift was higher before abnormal beats in only 9 of 17 patients (Wilcoxon p = 0.93). No sign that drift predicts them.
- **Sustained widening:** only about 7% of widened beats were flagged, even with 3 to 10 in a row.

## Run the app

    git clone https://github.com/ramshazuberi81-research/rhythmcheck.git
    cd rhythmcheck
    pip install -r requirements.txt
    streamlit run app.py

To rebuild the model, run `rhythmcheck_personal_baseline_v2.ipynb` in Google Colab (Run all, with `QUICK = False`). It saves `rhythmcheck_app.zip` with the app files. If the free host sleeps, the first load may take about a minute.

## Limitations

- MIT-BIH is small (48 half-hour records). Results apply to this dataset only and per-patient numbers are noisy.
- There is no long follow-up, so nothing here shows progression toward a disease.
- A constantly wide QRS (for example bundle branch block) is treated as that person's normal.
- QRS width is an automatic estimate, not a clinical measurement. One lead only.
- CSV uploads use an automatic beat detector whose accuracy has not been measured.

## Data credit

- Moody GB, Mark RG. The impact of the MIT-BIH Arrhythmia Database. *IEEE Eng in Med and Biol* 20(3):45-50, 2001.
- Goldberger A, et al. PhysioBank, PhysioToolkit, and PhysioNet. *Circulation* 101(23):e215-e220, 2000.

The data is not included in this repository. [Download it from PhysioNet](https://physionet.org/content/mitdb/1.0.0/).

## AI assistance

AI tools (Claude and Gemini) helped write code, analyse results and draft this README. I [describe what you did yourself: chose the question, the patient split and the baseline design, checked the results] and can explain every line.
