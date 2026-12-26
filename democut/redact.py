"""What leaves this machine through an AI client, minus what should not.

A project's inputs are read by somebody else's model: the client DemoCut is
connected to. A README can hold a pasted token, a terminal log always holds the
name of whoever recorded it. Both are replaced before text is handed over, and
before a line of it is burnt into a video.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, List

REDACTED = "[redacted]"

_HOMES = re.compile(r"(?:/Users|/home)/[^/\s\"'<>|:*?]+|"
                    r"[A-Za-z]:\\{1,2}Users\\{1,2}[^\\/\s\"'<>|:*?]+")
_SECRETS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)",
               re.S),
    re.compile(r"\b(?:sk|pk|rk)[-_](?:live|test|proj|ant|or)?[-_]?[A-Za-z0-9_-]{16,}"),
    re.compile(r"\b(?:ghp|gho|ghs|ghu|ghr)_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bglpat-[A-Za-z0-9_-]{16,}|\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b|\bAIza[0-9A-Za-z_-]{30,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
]
_ASSIGNED = re.compile(r"(?i)\b([A-Z0-9_]*(?:api[_-]?key|secret|passwo?r?d|token)[A-Z0-9_]*"
                       r"\s*[:=]\s*)([\"']?)([^\s\"']{8,})\2")


def home_prefixes() -> List[str]:
    """This user's folder as it may be written, a Windows one included."""
    found = {str(Path.home()), os.environ.get("USERPROFILE", ""), os.environ.get("HOME", "")}
    return sorted((item.rstrip("/\\") for item in found if len(item) > 3), key=len,
                  reverse=True)


def paths(text: str) -> str:
    """``/Users/jane/app/x.mov`` -> ``~/app/x.mov``, whoever Jane is."""
    for prefix in home_prefixes():
        text = text.replace(prefix, "~")
    return _HOMES.sub("~", text)


def secrets(text: str) -> str:
    for pattern in _SECRETS:
        text = pattern.sub(REDACTED, text)
    return _ASSIGNED.sub(lambda match: match.group(1) + REDACTED, text)


def text(value: str) -> str:
    return secrets(paths(value))


def deep(value: Any) -> Any:
    """:func:`text` on every string of a JSON value, keys left alone."""
    if isinstance(value, str):
        return text(value)
    if isinstance(value, list):
        return [deep(item) for item in value]
    if isinstance(value, dict):
        return {key: deep(item) for key, item in value.items()}
    return value
