"""Visual presets. A preset is data, never code, so adding one is a JSON file."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List

PRESETS_DIR = Path(__file__).resolve().parent

# The identity (docs/IDENTITY.md). The others are the same system, restyled.
DEFAULT = "democut"


def available() -> List[str]:
    return sorted(path.stem for path in PRESETS_DIR.glob("*.json"))


def load(name: str = DEFAULT) -> Dict:
    path = PRESETS_DIR / ("%s.json" % name)
    if not path.is_file():
        raise ValueError(
            "unknown preset %r (available: %s)" % (name, ", ".join(available()))
        )
    return json.loads(path.read_text(encoding="utf-8"))
