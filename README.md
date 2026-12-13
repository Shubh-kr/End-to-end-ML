# readmission-risk-ml

[![CI](https://github.com/Shubh-kr/End-to-end-ML/actions/workflows/ci.yml/badge.svg)](https://github.com/Shubh-kr/End-to-end-ML/actions/workflows/ci.yml)

> **Rebuild in progress.** This repo is being rebuilt phase by phase. Nothing below the roadmap is
> claimed until its phase is merged.

A hospital readmission risk system built end to end: a training pipeline that prevents data leakage
and writes a report for every run, a model API, a sign-in service and a web app, each in its own
container.

It uses the UCI [Diabetes 130-US Hospitals 1999-2008](https://archive.ics.uci.edu/dataset/296/diabetes+130-us-hospitals+for-years+1999-2008)
dataset (CC BY 4.0) to predict readmission within 30 days. It is a demo, not a clinical tool.

## Roadmap

| Phase | What it adds | Status |
| --- | --- | --- |
| 0 | Project scaffold, CI, secret scanning, plan | In review |
| 1 | Data checks and a leakage-safe training pipeline | Planned |
| 2 | HTML report for every run, model release | Planned |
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

## The 2024 version

The original Iris pipeline from March 2024 is kept in [legacy/](legacy/) and tagged `v0-2024-iris`.
Its README promised microservices, sign-in and a web app; this rebuild delivers them.
