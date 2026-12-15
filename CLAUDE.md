# Working rules for this repository

This repo was rebuilt phase by phase from `docs/PLAN.md`. Read that file before any work.

## How work is done
- One phase per branch (`phase-N/<short-name>`) and one pull request. Stop when the PR is open.
- Never push to `main`, never merge, never force-push, never rewrite history. The owner reviews and merges.
- Ask the owner before renaming the repo, changing repo settings, or opening any account (Render, etc.).
- Python 3.12, managed with `uv` only (`uv add`, `uv sync --locked`, `uv run`). Commit `uv.lock`.
- Core dependencies are only what scoring a saved model needs. Training libraries go in the `train`
  group, API libraries in `api`, tools in `dev`. `uv sync` installs all of them.
- `uv run ruff check .`, `uv run ruff format --check .` and `uv run pytest` must pass before a PR.

## Security
- No secrets, keys, tokens or passwords in code, tests, notebooks or commits. Settings come from the
  environment; document new ones in `.env.example` with empty values.
- Persist models with skops, not pickle or joblib.
- gitleaks runs in pre-commit and CI; never bypass it.

## Honesty
- Every tool, number and claim in README.md must be backed by code or a generated report in this repo.
- Report the real metrics from the latest run, even when modest. Readmission is hard to predict.

## Layout
- `src/readmission_risk/`: package code. `tests/`: pytest. `docs/`: plan and design notes.
- `services/auth/`: the auth service, its own uv workspace package (`readmission-auth`) and image,
  so it carries no scientific libraries. `uv sync` installs it for tests.
- `services/web/`: the Streamlit web app (`readmission-web`), same pattern. It talks to the auth and
  model services over HTTP only and must not import `readmission_risk`, scikit-learn or SHAP
  (`tests/test_web_fields.py` checks this).
- `docker-compose.yml` and `scripts/up.sh` run the three services together; the Integration
  workflow uses the same script. The signing key lives in a Docker volume, never in the repo or `.env`.
- `src/readmission_risk/monitor.py` and `drift_report.py`: the weekly drift check (PSI), published to
  `/drift/` on Pages. `scripts/build_site.sh` builds the whole Pages site for both the Release and
  the Weekly drift check workflows, so neither removes the other's pages; keep them using it.
- `render.yaml` and `docs/DEPLOY.md`: the live demo on Render. Creating or changing the Render
  services is the owner's step.
- `legacy/`: the 2024 Iris code, kept for history only. Don't edit, lint or import it.
- `data/`, `mlruns/`, `artifacts/`, `reports/` are build outputs and stay out of git.
