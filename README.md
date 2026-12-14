# readmission-risk-ml

[![CI](https://github.com/Shubh-kr/readmission-risk-ml/actions/workflows/ci.yml/badge.svg)](https://github.com/Shubh-kr/readmission-risk-ml/actions/workflows/ci.yml)
[![Integration](https://github.com/Shubh-kr/readmission-risk-ml/actions/workflows/integration.yml/badge.svg)](https://github.com/Shubh-kr/readmission-risk-ml/actions/workflows/integration.yml)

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
| 3 | Model API service | Done |
| 4 | Sign-in service and security | Done |
| 5 | Web app | Done |
| 6 | Docker Compose and integration tests | In review |
| 7 | Live demo and drift monitoring | Planned |

The full plan is in [docs/PLAN.md](docs/PLAN.md).

## Architecture

```mermaid
flowchart LR
    user([Browser]) -->|sign in, form, CSV| web["Web app<br/>Streamlit :8501"]
    web -->|user name and password| auth["Auth service<br/>FastAPI :8001"]
    auth -->|15-minute token| web
    web -->|token + encounters| model["Model service<br/>FastAPI :8000"]
    model -->|public key, cached| auth
    auth --- key[("Signing key<br/>Docker volume")]
    train["Training pipeline<br/>GitHub Actions"] -->|model, card, metrics| release[("GitHub Release")]
    release -->|pinned by SHA-256 at build| model
    train -->|run report| pages[("GitHub Pages")]
```

Each box with a port is its own container with its own image, and only the web app talks to both
services. The model service never sees a password: it checks tokens with the auth service's public
key. The training code is not in any image; the model service downloads one released model when
its image is built and checks the file's hash.

## Run the whole system

Needs Docker with Compose. One command builds the three images, asks you to choose a password for
the `demo` user the first time, starts the containers and waits until they are healthy:

```bash
git clone https://github.com/Shubh-kr/readmission-risk-ml.git
cd readmission-risk-ml
scripts/up.sh
```

Then open http://127.0.0.1:8501 and sign in as `demo`. The model API's docs are at
http://127.0.0.1:8000/docs. The first build takes a few minutes. Stop it with `docker compose down`;
add `-v` to delete the signing key as well.

Only the password's Argon2id hash is saved, in `.env` (which git ignores). The signing key is made
inside a Docker volume and never touches your files. To change the password, delete the
`AUTH_DEMO_USERS` line from `.env` and run `scripts/up.sh` again. The **Integration** workflow runs
the same script on every pull request, then signs in, scores and explains through the running
stack and scans the three images with [Trivy](https://trivy.dev/).

## Develop and train locally

Needs [uv](https://docs.astral.sh/uv/).

```bash
uv sync                     # everything: training, the API and dev tools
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

## Model service

A FastAPI service that scores and explains encounters with a released model. Endpoints:

| Method and path | What it does |
| --- | --- |
| `POST /predict` | Score one encounter: calibrated probability, and whether it passes the threshold |
| `POST /predict/batch` | Score 1 to 1,000 encounters in one call, in the order sent |
| `POST /explain` | Score one encounter and list the features that moved it most (SHAP, log-odds) |
| `GET /model` | Model version, file SHA-256, threshold and test metrics |
| `GET /health` | Liveness check |

Request fields use the UCI column names, so a row of the source table can be sent after dropping
`encounter_id`, `patient_nbr` and `readmitted`. Ranges and allowed values come from the training
data schema, and anything else is refused with a 422 that names each field at fault. That includes
the wrong JSON type, unknown fields, and discharge codes for death or hospice, which the model
never saw. Unit tests cover the endpoints and validation, and
[Schemathesis](https://schemathesis.readthedocs.io/) generates requests from the OpenAPI schema to
check every answer against it.

The three scoring endpoints need a token from the auth service (next section). `/health` and
`/model` are open.

The Docker image pins model `v1.0.1-model` and checks the file's SHA-256 at build time. It needs
the auth service's key address to start, so the easiest way to run it is the whole system above.
To run it alone from a local training run, use
`AUTH_DISABLED=true uv run python -m readmission_risk.api` (reads `artifacts/model.skops` and
`artifacts/metrics.json` by default; see `.env.example`).

The image installs only the package and the API's dependencies, not the training libraries, and
runs as a non-root user. The **Publish service images** workflow, started by hand on `main`, pushes
the three images to GitHub Container Registry as `ghcr.io/shubh-kr/readmission-risk-api`,
`ghcr.io/shubh-kr/readmission-risk-auth` and `ghcr.io/shubh-kr/readmission-risk-web`. The Release
workflow also publishes a static API reference page next to the run report, at `/api/` on the
Pages site.

To serve a newer model, release it first, then change `MODEL_TAG`, `MODEL_SHA256` and
`METRICS_SHA256` in the `Dockerfile` (the hashes are on the release's assets) in a pull request.

## Sign-in and security

The auth service (`services/auth`, its own small package and image) signs in demo users and issues
15-minute tokens. The model service checks them with the auth service's public key.

| Part | What it does |
| --- | --- |
| `POST /token` | Checks a user name and password against an Argon2id hash and returns a JWT signed with Ed25519, with the `predict` scope |
| `GET /.well-known/jwks.json` | Publishes the public key; the model service caches it |
| Token checks | Missing, expired, tampered or foreign tokens get a 401; a token without the `predict` scope gets a 403 |
| Rate limits | 5 sign-ins a minute and 60 model calls a minute per address (429 after that) |
| Settings | Environment only: signing key, demo users' hashes, key address, CORS origins. Nothing secret is in the repo or the images |

`uv run readmission-auth gen-key` makes a signing key and `uv run readmission-auth hash-password`
hashes a demo password. [SECURITY.md](SECURITY.md) has the setup steps, every check and its
answer, and the known limits. The tests in `tests/test_api_security.py` and
`tests/test_auth_service.py` cover each case, and the Integration workflow signs in and scores
through the running containers on every pull request.

## Web app

A Streamlit app (`services/web`, its own small package and image) for people who would rather not
call the API by hand. After signing in it has three pages:

| Page | What it does |
| --- | --- |
| Score one patient | A form with every model input (codes shown with their meaning, untouched drugs tucked away), then the calibrated chance of readmission within 30 days, whether it passes the follow-up threshold, and a chart of the inputs that pushed the score up or down, with a table view of the same numbers |
| Score a CSV file | Upload up to 1,000 rows with the UCI column names (a sample file is on the page), see every problem by row and column before anything is sent, then score them and download the results |
| About the model | Version, test metrics and threshold from the model service, with links to the run report, the API reference and the releases |

The app holds no model and no training libraries. It calls the auth and model services over HTTP,
keeps the token on the server side of the Streamlit session, and signs out when the token expires.
The image is about 830 MB, mostly pandas, pyarrow and numpy that Streamlit needs.

Run it with `scripts/up.sh` (see [Run the whole system](#run-the-whole-system)). The app reads
`AUTH_URL` and `MODEL_URL` from the environment (see `.env.example`). `tests/test_web_*.py` run the
app with Streamlit's test runner and the client against the real auth and model apps. A hosted demo
comes in Phase 7.

## The 2024 version

The original Iris pipeline from March 2024 is kept in [legacy/](legacy/).
Its README promised microservices, sign-in and a web app; this rebuild delivers them.
