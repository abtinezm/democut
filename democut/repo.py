"""Read what a repository says about itself, and touch nothing else.

The README and the package file: that is where a project states its name, what
it does and how to install it. Source code is not read, nothing is run, links
that lead out of the folder are not followed.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from democut import sniff

MAX_FILE = 1024 * 1024
MAX_MEDIA = 40
MAX_ENTRIES = 5000
MAX_DEPTH = 3
MEDIA = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".mov", ".webm", ".mkv", ".avi",
         ".m4a", ".mp3", ".wav", ".flac", ".ogg", ".aiff")
SKIPPED = {"node_modules", "vendor", "target", "dist", "build", "__pycache__", "venv", "env",
           "site-packages"}
PACKAGES = ("package.json", "pyproject.toml", "Cargo.toml", "setup.cfg", "composer.json")
_FIELDS = ("name", "version", "description", "homepage", "license")


def _read(root: Path, path: Path) -> Optional[str]:
    try:
        real = path.resolve(strict=True)
        if root not in real.parents or not real.is_file() or real.stat().st_size > MAX_FILE:
            return None
        return sniff.decode(real.read_bytes())
    except OSError:
        return None


def scan(folder) -> Dict[str, Any]:
    """``{files: [(name, text)], metadata: {...}, media: [relative paths]}``."""
    root = Path(folder).resolve()
    names = sorted(os.listdir(str(root)), key=lambda name: (len(name), name.lower()))
    files = []  # type: List[Tuple[str, str]]
    readmes = [name for name in names if re.match(r"(?i)readme(\.[\w-]+)*$", name)]
    readmes.sort(key=lambda name: (not name.lower().endswith(".md"), len(name)))
    for name in readmes[:3]:
        text = _read(root, root / name)
        if text and text.strip():
            files.append((name, text))
    metadata = {}  # type: Dict[str, Any]
    for name in PACKAGES:
        text = _read(root, root / name) if name in names else None
        if text is None:
            continue
        found = _package(name, text)
        if found:
            files.append((name, json.dumps(found, indent=2, ensure_ascii=False) + "\n"))
            for key, value in found.items():
                metadata.setdefault(key, value)
            metadata.setdefault("package_file", name)
    return {"files": files, "metadata": metadata, "media": _media(root)}


def _package(name: str, text: str) -> Dict[str, Any]:
    """The few public fields. A package file may also hold registry tokens."""
    if name.endswith(".json"):
        try:
            raw = json.loads(text)
        except ValueError:
            return {}
        if not isinstance(raw, dict):
            return {}
        found = {key: raw[key] for key in _FIELDS if isinstance(raw.get(key), str)}
        repository = raw.get("repository")
        if isinstance(repository, dict):
            repository = repository.get("url")
        if isinstance(repository, str):
            found["repository"] = re.sub(r"^git\+|\.git$", "", repository)
        commands = raw.get("bin")
        if isinstance(commands, dict):
            found["commands"] = sorted(commands)
        elif isinstance(commands, str) and found.get("name"):
            found["commands"] = [found["name"].split("/")[-1]]
        return found
    # tomllib came with Python 3.11. Simple strings of known tables are enough.
    found, table = {}, ""
    for line in text.splitlines():
        header = re.match(r"\s*\[+([^\]]+)\]", line)
        if header:
            table = header.group(1).strip()
            continue
        pair = re.match(r"\s*([\w-]+)\s*=\s*(.+?)\s*$", line)
        if not pair:
            continue
        key, value = pair.group(1), pair.group(2)
        quoted = re.match(r"\"((?:[^\"\\]|\\.)*)\"|'([^']*)'", value)
        plain = (quoted.group(1) or quoted.group(2) or "") if quoted else ""
        if name == "setup.cfg":
            plain = value if table == "metadata" else ""
        if table in ("project", "package", "tool.poetry", "metadata"):
            if key in _FIELDS and plain:
                found.setdefault(key, plain)
            elif key == "repository" and plain:
                found.setdefault("repository", plain)
        elif table in ("project.scripts", "tool.poetry.scripts"):
            found.setdefault("commands", []).append(key)
        elif table == "project.urls" and key.lower() in ("repository", "source", "homepage"):
            found.setdefault("homepage" if key.lower() == "homepage" else "repository", plain)
    return found


def _media(root: Path) -> List[str]:
    """Pictures and recordings somebody may want to add, by their relative path."""
    found, seen = [], 0  # type: Tuple[List[str], int]
    for folder, folders, names in os.walk(str(root), followlinks=False):
        depth = len(Path(folder).relative_to(root).parts)
        folders[:] = sorted(name for name in folders
                            if not name.startswith(".") and name not in SKIPPED
                            and depth < MAX_DEPTH)
        for name in sorted(names):
            seen += 1
            path = Path(folder) / name
            if name.lower().endswith(MEDIA) and not name.startswith(".") \
                    and not path.is_symlink():
                found.append(path.relative_to(root).as_posix())
            if len(found) >= MAX_MEDIA or seen >= MAX_ENTRIES:
                return found
    return found
