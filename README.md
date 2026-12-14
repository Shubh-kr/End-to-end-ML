# readmission-risk-ml

[![CI](https://github.com/Shubh-kr/readmission-risk-ml/actions/workflows/ci.yml/badge.svg)](https://github.com/Shubh-kr/readmission-risk-ml/actions/workflows/ci.yml)

> **Rebuild in progress.** This repo is being rebuilt phase by phase. Nothing below the roadmap is
> claimed until its phase is merged.

A hospital readmission risk system built end to end: a training pipeline that prevents data leakage
and writes a report for every run, a model API, a sign-in service and a web app, each in its own
container.

It uses the UCI [Diabetes 130-US Hospitals 1999-2008](https://archive.ics.uci.edu/dataset/296/diabetes+130-us-hospitals+for-years+1999-2008)
dataset (CC BY 4.0) to predict readmission within 30 days. It is a demo, not a clinical tool.

**Latest run report:** [shubh-kr.github.io/readmission-risk-ml](https://shubh-kr.github.io/readmission-risk-ml/).
The model, its card and metrics are on the [Releases](https://github.com/Shubh-kr/readmission-risk-ml/releases) page.

## Roadmap

| Phase | What it adds | Status |
| --- | --- | --- |
| 0 | Project scaffold, CI, secret scanning, plan | Done |
| 1 | Data checks and a leakage-safe training pipeline | Done |
| 2 | HTML report for every run, model release | Done |
| 3 | Model API service | Planned |
| 4 | Sign-in service and security | Planned |
| 5 | Web app | Planned |
| 6 | Docker Compose and integration tests | Planned |
| 7 | Live demo and drift monitoring | Planned |

The full plan is in [docs/PLAN.md](docs/PLAN.md).

## Run it locally

Needs [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run pytest
uv run pre-commit install   # ruff and gitleaks on every commit
```

Train on the real data (downloads about 18 MB from the UCI repository):

```bash
uv run readmission-risk download
uv run readmission-risk train            # writes metrics, model, report and model card to artifacts/
uv run mlflow ui --backend-store-uri sqlite:///mlflow.db   # browse runs
```

Try it offline on synthetic data, which has no real patients and no real signal:

```bash
uv run readmission-risk train --synthetic 5000 --trials 3 --no-mlflow
```

## Results so far

From the [Train workflow](https://github.com/Shubh-kr/readmission-risk-ml/actions/workflows/train.yml)
on 13 and 14 Dec 2026 (seed 42, 25 tuning trials, identical results), on patients held out from all training and tuning:

| Metric | Gradient boosting, calibrated | Logistic regression baseline |
| --- | --- | --- |
| ROC AUC | 0.682 | 0.678 |
| Average precision | 0.240 | 0.227 |
| Brier score (lower is better) | 0.095 | 0.096 |
| Log loss (lower is better) | 0.331 | 0.333 |

In patient-grouped cross-validation, gradient boosting scored 0.669 ROC AUC against 0.660 for the
baseline, which clears the run's gate.

At the risk cut-off chosen on the calibration split (15.5%), the model flags 19.9% of test
encounters, catches 40.3% of the readmissions, and 23.0% of the flagged encounters are readmitted.

The leakage safeguards matter. Trained the careless way (rows split at random, death and hospice
encounters kept, encoders fit on test rows), the same model reports 0.720 ROC AUC. That 0.039 extra
is not skill: 8,468 of that test set's 20,354 encounters belong to patients it trained on.

What this means: the model ranks a random readmitted patient above a random non-readmitted one about
68% of the time. That is in line with what is usually reported for this dataset, and only slightly
better than the linear baseline. Readmission is hard to predict from billing-style records, so the
value of this project is in the honest evaluation, not the headline number.

## How the training pipeline avoids leakage

- **Patients, not rows, are split.** One patient can have many encounters. Train, calibration and
  test sets never share a patient, and the code checks this on every run.
- **Impossible labels are removed.** Encounters that ended in death or hospice can't be readmitted,
  so they are dropped before training (discharge codes 11, 13, 14, 19, 20, 21).
- **Everything that learns from data is fit on training rows only.** Imputers, encoders, scalers and
  the model live in one scikit-learn pipeline. High-cardinality codes (diagnoses, specialty, payer)
  use target encoding with internal cross-fitting.
- **Data is checked before use.** A pandera schema rejects unknown labels, out-of-range counts and
  duplicate encounters.
- **Tuning never sees the test set.** Optuna tunes gradient boosting with patient-grouped
  cross-validation; a logistic regression baseline is scored the same way, and the run fails if
  gradient boosting doesn't beat it.
- **Probabilities are calibrated** on a separate patient-grouped split, so a predicted 20% means
  roughly 20%.
- **Models are saved with skops**, not pickle, and loading accepts only scikit-learn, NumPy and
  this package's own types.

One known limit: the target encoder's internal cross-fitting splits rows, not patients, so a
patient's other encounters can inform their own encoding during training. Test scores are not
affected, because the test patients are held out entirely.

## The run report

Every training run writes `artifacts/report.html`, a single self-contained page, and
`artifacts/model_card.md`. The report covers:

- **Results:** test metrics against the baseline, with ROC, precision-recall and calibration curves.
- **Threshold:** a risk cut-off chosen on the calibration split (highest F1), and what it flags,
  catches and misses on the test set.
- **Explanations:** mean absolute SHAP values per original column (a categorical column's categories are added together per encounter first), plus readmission rates by discharge destination.
- **Performance by group:** race, gender and age band, as an audit. Small groups are listed but not
  scored.
- **Leaky versus safe:** the same model trained with the three classic mistakes (random row split,
  impossible labels kept, encoders fit on test rows) next to the real result.
- **Data checks and run details:** schema result, cohort steps, missingness, split sizes, seed,
  tuned parameters and versions.

The Train workflow attaches the report to each run. The Release workflow, started by hand on
`main`, publishes the report to GitHub Pages and attaches the model, card and metrics to a GitHub
Release. The latest published report is at
[shubh-kr.github.io/readmission-risk-ml](https://shubh-kr.github.io/readmission-risk-ml/).

To republish after a change, start a new run with **Run workflow** and a new tag, such as
`v1.0.2-model`. Re-running an old run rebuilds that run's commit and reuses its tag, so the release
step fails.

## The 2024 version

The original Iris pipeline from March 2024 is kept in [legacy/](legacy/).
Its README promised microservices, sign-in and a web app; this rebuild delivers them.
