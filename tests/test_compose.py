"""Checks on docker-compose.yml and scripts/up.sh that don't need Docker to run."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
SERVICES = COMPOSE["services"]


def test_three_long_running_services_and_a_key_job():
    assert set(SERVICES) == {"auth-key", "auth", "model", "web"}
    assert "restart" not in SERVICES["auth-key"]
    assert "ports" not in SERVICES["auth-key"]


def test_every_port_listens_on_localhost_only():
    ports = [p for s in SERVICES.values() for p in s.get("ports", [])]
    assert ports == ["127.0.0.1:8001:8001", "127.0.0.1:8000:8000", "127.0.0.1:8501:8501"]


def test_signing_key_stays_in_the_volume():
    auth_env = SERVICES["auth"]["environment"]
    assert "AUTH_SIGNING_KEY" not in auth_env
    assert auth_env["AUTH_SIGNING_KEY_PATH"] == "/keys/auth-signing-key.pem"
    assert SERVICES["auth"]["volumes"] == ["auth-keys:/keys:ro"]
    assert SERVICES["auth-key"]["volumes"] == ["auth-keys:/keys"]
    # The key job never replaces an existing key.
    assert "test -s /keys/auth-signing-key.pem ||" in SERVICES["auth-key"]["command"][-1]


def test_demo_users_come_only_from_the_environment():
    assert SERVICES["auth"]["environment"]["AUTH_DEMO_USERS"] == "${AUTH_DEMO_USERS:-}"
    text = (ROOT / "docker-compose.yml").read_text()
    assert "$argon2" not in text
    assert "BEGIN PRIVATE KEY" not in text


def test_services_reach_each_other_by_name():
    assert SERVICES["model"]["environment"]["AUTH_JWKS_URL"] == (
        "http://auth:8001/.well-known/jwks.json"
    )
    assert SERVICES["web"]["environment"] == {
        "AUTH_URL": "http://auth:8001",
        "MODEL_URL": "http://model:8000",
    }


def test_start_order_waits_for_health():
    assert SERVICES["auth"]["depends_on"] == {
        "auth-key": {"condition": "service_completed_successfully"}
    }
    assert SERVICES["model"]["depends_on"] == {"auth": {"condition": "service_healthy"}}
    assert SERVICES["web"]["depends_on"] == {
        "auth": {"condition": "service_healthy"},
        "model": {"condition": "service_healthy"},
    }


def test_up_script_saves_only_a_hash():
    script = (ROOT / "scripts" / "up.sh").read_text()
    assert "hash-password --stdin" in script
    assert "unset password" in script
    assert "chmod 600 .env" in script
    # Every write to .env is the hashed AUTH_DEMO_USERS line.
    writes = re.findall(r"^.*>>\s*\.env.*$", script, flags=re.MULTILINE)
    assert len(writes) == 1
    assert "password_hash" in script.split(">> .env")[0].rsplit("printf", 1)[1]


def test_workflow_uses_the_same_image_names():
    workflow = (ROOT / ".github" / "workflows" / "integration.yml").read_text()
    for service in ("auth", "model", "web"):
        assert SERVICES[service]["image"] in workflow
