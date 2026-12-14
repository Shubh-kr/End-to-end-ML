"""A static API reference page for the model service, built from its OpenAPI schema.

The Release workflow publishes it to GitHub Pages next to the run report. It needs no running
service and loads no third-party scripts.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from jinja2 import Environment, PackageLoader, select_autoescape

from readmission_risk.api.main import create_app
from readmission_risk.api.schemas import MAX_BATCH_ROWS, Encounter
from readmission_risk.api.settings import Settings

# The auth service's default token lifetime (AUTH_TOKEN_TTL_MINUTES).
TOKEN_MINUTES = 15


def _rule(prop: dict[str, Any]) -> str:
    """Allowed values of one field, in words."""
    options = prop.get("anyOf", [prop])
    parts = []
    for option in options:
        if option.get("type") == "null":
            continue
        if "enum" in option:
            parts.append(", ".join(str(v) for v in option["enum"]))
        elif "const" in option:
            parts.append(str(option["const"]))
        elif "minimum" in option or "maximum" in option:
            text = f"{option.get('minimum', '')} to {option.get('maximum', '')}"
            if "not" in option:
                text += ", except " + ", ".join(str(v) for v in option["not"]["enum"])
            parts.append(text)
        elif "pattern" in option:
            parts.append(f"pattern {option['pattern']}")
    if any(option.get("type") == "null" for option in options):
        parts.append("or null")
    return "; ".join(parts)


def encounter_fields() -> list[dict[str, Any]]:
    """One row per request field: name, required, allowed values, default and description."""
    schema = Encounter.model_json_schema(by_alias=True)
    required = set(schema.get("required", []))
    rows = []
    for name, prop in schema["properties"].items():
        rows.append(
            {
                "name": name,
                "required": name in required,
                "allowed": _rule(prop),
                "default": None if name in required else prop.get("default"),
                "description": prop.get("description", ""),
            }
        )
    return rows


def endpoints(spec: dict[str, Any]) -> list[dict[str, str]]:
    rows = []
    for path, methods in spec["paths"].items():
        for method, operation in methods.items():
            rows.append(
                {
                    "method": method.upper(),
                    "path": path,
                    "summary": operation.get("summary", ""),
                    "description": operation.get("description", ""),
                }
            )
    return rows


def build_api_docs(out_dir: Path, model_version: str | None = None) -> Path:
    """Write ``index.html`` and ``openapi.json`` to ``out_dir`` and return the HTML path."""
    # Only the schema is needed: the JWKS address is never fetched while building the page.
    settings = Settings(
        auth_disabled=False, auth_jwks_url="https://auth.invalid/.well-known/jwks.json"
    )
    spec = create_app(settings).openapi()
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "openapi.json").write_text(json.dumps(spec, indent=2) + "\n")

    env = Environment(
        loader=PackageLoader("readmission_risk", "templates"),
        autoescape=select_autoescape(default=True),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    example = Encounter.model_config["json_schema_extra"]["examples"][0]
    html = env.get_template("api.html.j2").render(
        spec=spec,
        endpoints=endpoints(spec),
        fields=encounter_fields(),
        example=json.dumps(example, indent=2),
        max_batch=MAX_BATCH_ROWS,
        token_minutes=TOKEN_MINUTES,
        rate_limit=settings.rate_limit.replace("/", " per "),
        model_version=model_version,
    )
    path = out_dir / "index.html"
    path.write_text(html)
    return path
