"""Checks on the deploy files: render.yaml and the two workflows that publish GitHub Pages."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SECRETS = {"AUTH_DEMO_PASSWORD"}
OLD_SECRETS = {"AUTH_SIGNING_KEY", "AUTH_DEMO_USERS"}


def _load(path: str) -> dict:
    return yaml.safe_load((ROOT / path).read_text())


@pytest.fixture(scope="module")
def render() -> dict[str, dict]:
    return {s["name"]: s for s in _load("render.yaml")["services"]}


def test_render_has_three_free_docker_services(render) -> None:
    assert set(render) == {"readmission-auth", "readmission-api", "readmission-web"}
    for service in render.values():
        assert service["type"] == "web"
        assert service["runtime"] == "docker"
        assert service["plan"] == "free"
        assert (ROOT / service["dockerfilePath"]).is_file()
        assert service["healthCheckPath"].startswith("/")


def test_render_secrets_and_addresses_are_never_in_the_file(render) -> None:
    for service in render.values():
        for var in service.get("envVars", []):
            if var["key"] in SECRETS or var["key"].endswith("_URL"):
                assert var.get("sync") is False, var["key"]
                assert "value" not in var, var["key"]
    auth_env = {v["key"]: v for v in render["readmission-auth"]["envVars"]}
    assert set(auth_env) == SECRETS | {"AUTH_EPHEMERAL_KEY"}
    assert auth_env["AUTH_EPHEMERAL_KEY"]["value"] == "true"
    # Render has no disk and the owner may have no Docker: no key or hash to make beforehand.
    assert not set(auth_env) & OLD_SECRETS


def test_render_points_each_service_at_what_it_needs(render) -> None:
    def keys(name: str) -> set[str]:
        return {v["key"] for v in render[name]["envVars"]}

    assert "AUTH_JWKS_URL" in keys("readmission-api")
    assert {"AUTH_URL", "MODEL_URL"} <= keys("readmission-web")
    assert render["readmission-web"]["healthCheckPath"] == "/_stcore/health"


@pytest.mark.parametrize("workflow", ["release.yml", "drift.yml"])
def test_pages_workflows_build_the_same_site_one_at_a_time(workflow: str) -> None:
    text = (ROOT / ".github/workflows" / workflow).read_text()
    assert "scripts/build_site.sh" in text
    jobs = _load(f".github/workflows/{workflow}")["jobs"]
    assert jobs["pages"]["concurrency"]["group"] == "pages"


def test_build_site_makes_every_page() -> None:
    text = (ROOT / "scripts/build_site.sh").read_text()
    for part in ("site/index.html", "model_card.md", "site/api", "site/drift", ".nojekyll"):
        assert part in text


def test_drift_workflow_checks_the_pinned_model_hashes() -> None:
    text = (ROOT / ".github/workflows/drift.yml").read_text()
    assert "MODEL_SHA256" in text
    assert "METRICS_SHA256" in text
    assert "sha256sum --check --strict" in text
