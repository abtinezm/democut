"""The brands a video is made for, one folder each beside the projects.

    ~/DemoCut/.clients/acme/
      client.json       name, accent, link, and what the client agreed to in writing
      logo.png          a normalised copy; the file it came from is only read

A project names one client. Its video then ends on that brand instead of
DemoCut's, and its review page wears it. One profile may be the user's own brand,
``mine``: it signs their own videos, see :mod:`democut.signing`. The folder's name
starts with a dot, so no project can ever be called that.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from democut import endcard, ffmpeg, redact, sniff
from democut import platform_support as plat
from democut.project import (ID, MAX_IMAGE_BYTES, ProjectError, _FileLock, now, refuse_private,
                             slug)

FOLDER, FILE, LOGO = ".clients", "client.json", "logo.png"
LOGO_SIDE = 1200                # pixels: more than any frame shows of it
MAX_CLIENTS = 200
MAX_AGREEMENT = 400
_COLOUR = re.compile(r"^#[0-9A-Fa-f]{6}$")

NO_AGREEMENT = ("no written agreement is noted for this client: get one for the logo, the name "
                "and the recordings before you post, and keep its date in agreement")


class Clients(object):
    """Every client under one store of projects."""

    def __init__(self, store_root):
        self.root = Path(store_root) / FOLDER

    def names(self) -> List[str]:
        if not self.root.is_dir():
            return []
        return sorted(folder.name for folder in self.root.iterdir()
                      if ID.match(folder.name) and (folder / FILE).is_file())

    def list(self) -> List[Dict[str, Any]]:
        return [self.open(name) for name in self.names()]

    def open(self, identifier: Any) -> Dict[str, Any]:
        if not isinstance(identifier, str) or not ID.match(identifier):
            raise ProjectError("client: %r is not a client id" % (identifier,), "not_found")
        try:
            record = json.loads((self.root / identifier / FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ProjectError("no client %r: save_client makes one, list_clients lists them"
                               % identifier, "not_found")
        record["id"] = identifier
        record.setdefault("mine", False)
        return record

    def mine(self) -> Optional[Dict[str, Any]]:
        """The user's own brand, if they wrote it down."""
        return next((record for record in self.list() if record["mine"]), None)

    def logo(self, identifier: str) -> Optional[Path]:
        path = self.root / identifier / LOGO
        return path if path.is_file() else None

    def save(self, given: Dict[str, Any], identifier: Optional[str] = None) -> Dict[str, Any]:
        """Make a client, or change the one named. What is not in ``given`` stays."""
        fresh = identifier is None
        kept = ({"name": "", "accent": None, "link": None, "agreement": "",
                 "mine": bool(given.get("mine")), "created": now()}
                if fresh else self.open(identifier))
        problems = []       # type: List[str]
        for key, limit in (("name", endcard.MAX_NAME), ("link", endcard.MAX_LINK),
                           ("agreement", MAX_AGREEMENT)):
            if key in given:
                value = given[key]
                value = None if value is None else " ".join(value.split())
                if value and len(value) > limit:
                    problems.append("%s: expected at most %d characters" % (key, limit))
                kept[key] = value if key == "link" else value or ""
        if given.get("accent") and not _COLOUR.match(given["accent"]):
            problems.append("accent: expected #RRGGBB, got %r" % given["accent"])
        elif "accent" in given:
            kept["accent"] = given["accent"].upper() if given["accent"] else None
        if not kept["name"]:
            problems.append("name: expected 1 to %d characters" % endcard.MAX_NAME)
        if problems:
            raise ProjectError(problems)
        if not fresh and given.get("mine", kept["mine"]) != kept["mine"]:
            raise ProjectError("mine: decided when a brand is made")
        if fresh and kept["mine"] and self.mine():
            raise ProjectError("the user's own brand is there already: name %s in client to change "
                               "it" % self.mine()["id"])
        if fresh:
            identifier = slug(kept["name"], "client")
            if identifier in self.names():
                raise ProjectError("there is already a client %r: name it in client to change it"
                                   % identifier)
            if len(self.names()) >= MAX_CLIENTS:
                raise ProjectError("there are %d clients already" % MAX_CLIENTS)
        # Read before anything is written: a bad logo leaves the client as it was.
        picture = logo_png(given["logo"]) if given.get("logo") else None
        folder = self.root / identifier
        folder.mkdir(parents=True, exist_ok=True)
        with _FileLock(folder / ".lock"):
            if picture:
                plat.write_bytes(folder / LOGO, picture)
            elif "logo" in given and (folder / LOGO).is_file():
                (folder / LOGO).unlink()
            kept.pop("id", None)
            kept["updated"] = now()
            plat.write_text(folder / FILE, json.dumps(kept, indent=2, ensure_ascii=False) + "\n")
        return self.open(identifier)

    def remove(self, identifier: str) -> Dict[str, Any]:
        record = self.open(identifier)
        shutil.rmtree(str(self.root / identifier))
        return record

    def end_card(self, identifier: str) -> Dict[str, Any]:
        """The plan's ``end_card`` for a video made for this client."""
        record = self.open(identifier)
        card = {"signature": "brand", "name": record["name"], "link": record["link"]}
        logo = self.logo(identifier)
        if logo:
            card["logo"] = str(logo)
        return card

    def view(self, record: Dict[str, Any]) -> Dict[str, Any]:
        return redact.deep({
            "id": record["id"], "name": record["name"], "accent": record["accent"],
            "link": record["link"], "agreement": record["agreement"],
            "mine": record["mine"], "logo": self.logo(record["id"]) is not None,
            "updated": record["updated"]})


def logo_png(source) -> bytes:
    """A picture as a PNG that keeps its transparency, from a path or from bytes."""
    import tempfile

    with tempfile.TemporaryDirectory(prefix="democut-logo-") as work:
        if isinstance(source, bytes):
            path = Path(work) / "logo"
            path.write_bytes(source)
        else:
            path = Path(str(source)).expanduser()
            refuse_private(path)
            if not path.is_file():
                raise ProjectError("logo: no file named %s" % path.name, "not_found")
        if path.stat().st_size > MAX_IMAGE_BYTES:
            raise ProjectError("logo: the file is too large")
        if path.suffix.lower() == ".svg" or b"<svg" in sniff.head_of(path):
            raise ProjectError("logo: SVG is not read here. Export it as a PNG with a "
                               "transparent background, 800 pixels wide or more")
        found = sniff.sniff(path)
        if found.kind != sniff.IMAGE:
            raise ProjectError("logo: expected a PNG, JPG or WebP picture%s"
                               % (" (%s)" % found.reason if found.reason else ""))
        target = Path(work) / LOGO
        ffmpeg.ffmpeg(["-i", str(path), "-frames:v", "1", "-vf",
                       "scale=w='min(iw,%d)':h='min(ih,%d)':force_original_aspect_ratio=decrease,"
                       "format=rgba" % (LOGO_SIDE, LOGO_SIDE), "-update", "1", str(target)])
        return target.read_bytes()
