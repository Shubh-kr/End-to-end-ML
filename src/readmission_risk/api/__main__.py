"""``python -m readmission_risk.api`` starts the model service with uvicorn."""

from __future__ import annotations

import uvicorn

from readmission_risk.api.settings import Settings


def main() -> None:
    settings = Settings()
    uvicorn.run(
        "readmission_risk.api.main:create_app",
        factory=True,
        host=settings.host,
        port=settings.port,
        proxy_headers=True,
        forwarded_allow_ips=settings.forwarded_allow_ips,
    )


if __name__ == "__main__":
    main()
