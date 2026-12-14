"""``python -m readmission_auth`` starts the auth service with uvicorn."""

from __future__ import annotations

import uvicorn

from readmission_auth.settings import AuthSettings


def main() -> None:
    settings = AuthSettings()
    uvicorn.run(
        "readmission_auth.main:create_app",
        factory=True,
        host=settings.host,
        port=settings.port,
        proxy_headers=True,
        forwarded_allow_ips=settings.forwarded_allow_ips,
    )


if __name__ == "__main__":
    main()
