"""Start the Streamlit server with safe settings: ``python -m readmission_web``."""

from __future__ import annotations

import sys
from pathlib import Path

from streamlit.web import cli

from readmission_web.settings import WebSettings


def main() -> None:
    settings = WebSettings()  # fail fast on missing or bad settings, before the server starts
    app = Path(__file__).with_name("app.py")
    sys.argv = [
        "streamlit",
        "run",
        str(app),
        f"--server.address={settings.host}",
        f"--server.port={settings.port}",
        "--server.headless=true",
        "--server.fileWatcherType=none",
        "--server.runOnSave=false",
        "--server.enableXsrfProtection=true",
        "--server.enableCORS=true",
        "--server.maxUploadSize=2",
        "--server.maxMessageSize=50",
        "--browser.gatherUsageStats=false",
        "--client.toolbarMode=minimal",
        "--client.showErrorDetails=none",
        "--global.developmentMode=false",
    ]
    sys.exit(cli.main())


if __name__ == "__main__":
    main()
