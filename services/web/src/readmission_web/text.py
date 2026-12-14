"""Helpers for showing text that came from a user or a service."""

from __future__ import annotations

import re

_MARKDOWN = re.compile(r"([\\`*_{}\[\]()#+\-.!|<>~$:])")


def plain(text: object) -> str:
    """Escape Markdown so a value shows as typed: no links, formatting or LaTeX."""
    return _MARKDOWN.sub(r"\\\1", str(text))
