"""Content-addressed cache for per-scene voice and video segments.

Re-rendering an ``edit-plan.json`` after a small tweak should not pay for
every scene again. Each scene's voice-over and silent video segment are
stored under a key derived from exactly the inputs that can change their
bytes (the scene's own JSON, the preset, the output geometry, the measured
voice duration...). Nothing about *other* scenes, and nothing derived like a
scene's absolute start time, enters the key, so moving a scene earlier or
later on the timeline must not invalidate it.

The cache lives beside a render's output (``<out>/.cache``), unlike the
``.work`` directory, which is wiped on every render.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path
from typing import Any, Optional

from democut.platform_support import beside


def content_key(payload: Any) -> str:
    """A short, stable hash of any JSON-serialisable payload."""
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:24]


class RenderCache(object):
    """Two content-addressed stores under ``root``: ``voice/`` and ``segments/``."""

    def __init__(self, root: Optional[Path], enabled: bool = True):
        self.root = Path(root) if root else None
        self.enabled = bool(enabled and self.root is not None)
        self.hits = 0
        self.misses = 0

    def _slot(self, kind: str, scene_id: str, key: str, suffix: str) -> Optional[Path]:
        if not self.enabled:
            return None
        directory = self.root / kind
        directory.mkdir(parents=True, exist_ok=True)
        return directory / ("%s-%s%s" % (scene_id, key, suffix))

    def fetch(self, kind: str, scene_id: str, key: str, suffix: str, destination) -> bool:
        """Copy a cached file to ``destination`` if one exists. True on hit."""
        slot = self._slot(kind, scene_id, key, suffix)
        if slot is not None and slot.is_file():
            shutil.copyfile(str(slot), str(destination))
            self.hits += 1
            return True
        self.misses += 1
        return False

    def store(self, kind: str, scene_id: str, key: str, suffix: str, source) -> None:
        slot = self._slot(kind, scene_id, key, suffix)
        if slot is None:
            return
        tmp = beside(slot)
        shutil.copyfile(str(source), str(tmp))
        os.replace(str(tmp), str(slot))

    def to_dict(self) -> dict:
        return {"enabled": self.enabled, "hits": self.hits, "misses": self.misses}
