# Rebuild plan

Approved by the owner on 13 Dec 2026. This file is the source of truth for the rebuild; each phase
below is one branch and one pull request.

## Decisions
- **Dataset:** UCI [Diabetes 130-US Hospitals 1999-2008](https://archive.ics.uci.edu/dataset/296/diabetes+130-us-hospitals+for-years+1999-2008)
  (101,766 encounters, CC BY 4.0). Target: readmitted within 30 days. Decided 13 Dec 2026: UCI now;
  MIMIC-IV may come later as an optional Phase 8, trained only on the owner's own computer, because
  its PhysioNet data use agreement bars sending the data to online services such as GitHub Actions
  or AI assistants.
- **Repo name:** `readmission-risk-ml`. The owner renamed it on 13 Dec 2026; GitHub redirects old links.
- **Hosting:** free Render web services for the live demo, GitHub Pages for run and drift reports.
- **Cost:** zero. No paid services.

## Objective
Rebuild the 2024 `End-to-end-ML` repo into a small, honest, production-shaped classic ML system that
delivers every promise in its original README with current tools.

| Promise in the 2024 README | What gets built |
| --- | --- |
| Pipeline that prevents data leakage | Patient-grouped split, all preprocessing inside one scikit-learn Pipeline, tests that fail on leakage, a leaky-versus-safe comparison in the report |
| Report for each run | HTML run report (metrics, calibration, explanations, fairness slices, data checks) on GitHub Pages, plus an MLflow run log locally |
| Model deployed as an API | FastAPI model service with typed requests, batch scoring and an explain endpoint |
| Authentication service | FastAPI auth service issuing short-lived signed tokens, checked by the model service |
| Web app service | Streamlit app with sign-in, single and CSV batch scoring, and reasons for each prediction |
| Hiding credentials | Settings from the environment only, `.env.example`, secret scanning in pre-commit and CI |
| Microservice architecture | Three containers in Docker Compose locally and three free Render web services live |

## Leakage traps in this dataset
- **Repeat patients:** one `patient_nbr` has several encounters, so a row-wise split leaks. Split by patient.
- **Impossible labels:** patients discharged as deceased or to hospice can't be readmitted. Drop them from the cohort.
- **High-cardinality diagnosis codes:** target encoding outside cross-fitting leaks. Use scikit-learn
  `TargetEncoder` inside the pipeline (it cross-fits).

Published results on this dataset are modest (ROC AUC roughly 0.65 to 0.70, to be checked in Phase 1).
The README reports whatever the honest number is.

## Architecture
| Part | Built with | Job | Endpoints |
| --- | --- | --- | --- |
| auth service | FastAPI, pwdlib (Argon2), PyJWT (EdDSA keys) | Signs in demo users, issues 15-minute tokens with a `predict` scope, publishes public keys | `POST /token`, `GET /.well-known/jwks.json`, `GET /health` |
| model service | FastAPI, Pydantic v2, scikit-learn pipeline loaded with skops | Checks the token, validates input, scores and explains | `POST /predict`, `POST /predict/batch`, `POST /explain`, `GET /model`, `GET /health` |
| web app | Streamlit | Sign-in, form and CSV scoring, reason chart, link to latest report | web pages |
| training | uv CLI and GitHub Actions | Builds data, trains, writes the report, releases the model | not a service |

The web app gets a token from the auth service and calls the model service with it. The model service
checks tokens against the auth service's cached public keys, so no private network is needed. The train
workflow attaches the model file and model card to a GitHub Release; the model service image is built
with that pinned version. skops is used instead of pickle because loading a pickle can run code.

| Area | Tools |
| --- | --- |
| Project tooling | uv, ruff, pytest, pre-commit, gitleaks |
| Data | ucimlrepo, pandera schema checks |
| Modelling | scikit-learn Pipeline and TargetEncoder, HistGradientBoostingClassifier vs LogisticRegression baseline, StratifiedGroupKFold, Optuna (small budget), probability calibration |
| Explanations and fairness | SHAP, fairlearn MetricFrame |
| Tracking and reports | MLflow with local SQLite store, Jinja2 HTML report, Evidently data and drift checks (pin `pandas<3` if Evidently needs it) |
| Serving and security | FastAPI, pydantic-settings, Argon2, EdDSA tokens, slowapi rate limits |
| Containers and CI | Multi-stage Dockerfiles with uv and a non-root user, GitHub Actions, GHCR images, Schemathesis, Trivy |
| Hosting | Render free web services from `render.yaml`, GitHub Pages |

## Phases
| Phase | Evenings | Work | Visible on GitHub when done |
| --- | --- | --- | --- |
| 0. Reset and scaffold | 1-2 | Move old code to `legacy/`, uv project with src layout, ruff, pytest, pre-commit with gitleaks, CI, README with roadmap, this plan and `CLAUDE.md` | Green CI badge, roadmap in README |
| 1. Data and leakage-safe training | 3-4 | Download and schema checks, cohort rules, patient-grouped split, one Pipeline, baseline vs gradient boosting, small Optuna search, calibration, MLflow logging, leakage tests | Tests in CI, metrics table in README |
| 2. Run report and model release | 2-3 | HTML report per run (metrics, PR and calibration curves, confusion matrix at the chosen threshold, SHAP, fairness slices, leaky-vs-safe comparison, data checks, run details); manual train workflow publishes the report to Pages and the model plus model card to a Release | Live report link, Release `v1.0.0-model` |
| 3. Model service | 2 | FastAPI service, request model from the schema, predict/batch/explain/model/health, Dockerfile, unit and Schemathesis tests | API docs page, image on GHCR |
| 4. Auth service and security | 2-3 | Auth service, Argon2 hashes, EdDSA tokens, JWKS endpoint, scope check in model service, rate limits, CORS, env-only settings, `SECURITY.md` | Security section in README, tests for missing, wrong-scope and expired tokens |
| 5. Web app | 2 | Streamlit sign-in, form, CSV batch, reason chart, report link, Dockerfile | Screenshots and a GIF in README |
| 6. Compose and integration CI | 1-2 | `docker-compose.yml` (three services, optional MLflow UI), one command to start, CI job running sign-in, predict, explain, Trivy scan, Mermaid architecture diagram | Integration badge, diagram in README |
| 7. Deploy and monitoring | 2-3 | `render.yaml` for three free services; weekly Action that scores a held-out batch and publishes an Evidently drift report to Pages; final README (problem, results, architecture, promised in 2024 vs built now, limits) | Live demo link, drift report link |

Total: 15 to 21 evenings. Phase 7 needs a Render account, which the owner opens.

The planned `v0-2024-iris` tag was skipped: this setup can't push tags. The 2024 code stays in
`legacy/` and in the git history.

## Changes made during the build
- **Drift check:** Evidently's current release doesn't import with pandas 3, which the project
  needs, so Phase 7 uses a small PSI module (`monitor.py`) instead, with tests. The data has no
  dates, so the weekly batch is a sample of held-out patients, plus a labelled simulated shift.
- **MLflow UI:** left out of Docker Compose; `uv run mlflow ui` browses local runs.
- **Screenshots and GIF:** not added in Phase 5, because this build setup couldn't run a browser.
  They can come from the live demo.
- **Render auth settings:** the first Render setup needed a signing key and a password hash made
  with Docker beforehand, and the auth deploy failed. On Render the auth service now makes its key
  at start (`AUTH_EPHEMERAL_KEY`) and takes the demo password (`AUTH_DEMO_PASSWORD`), hashing it
  when it starts. Docker Compose still uses a saved key and a stored hash.

## Risks
- Readmission is hard to predict; lead with leakage handling, calibration and the gain over a baseline.
- Render free tier: services sleep after 15 minutes idle, take about a minute to wake, share 750
  instance hours a month, get no private network and lose local files on sleep. Demo users come from
  environment settings; the README warns about wake-up time.
- Data is de-identified US hospital data from 1999 to 2008: README says demo only, not for clinical use,
  with CC BY 4.0 attribution.
- Fairness slices use fields with missing values: present as an audit with group counts, not a claim.

## Validation
- **Leakage:** no `patient_nbr` in both train and test; every fitted step saw training rows only;
  leaky-vs-safe AUC side by side in the report.
- **Reproducibility:** `uv.lock` pins versions, seeds fixed; CI trains twice on a 5% sample and checks the metrics match.
- **Quality gate:** gradient boosting beats the logistic baseline on patient-grouped CV AUC; calibration
  error stays under a limit set from the first honest run.
- **API:** unit tests, Schemathesis contract tests, bad input rejected with 422.
- **Security:** missing token 401, wrong scope 403, expired or tampered token 401; gitleaks on every push;
  Trivy finds no critical issues.
- **Integration:** the Compose stack runs sign-in, predict and explain in CI.
- **Live check:** wake each service, sign in, score a sample, open the report and drift pages.
- **Claims check:** before the final README, every tool and number in it is matched to a file or report.
