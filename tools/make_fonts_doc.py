#!/usr/bin/env python3
"""Writes ``docs/FONTS.md`` from what the looks really load.

    python3 tools/make_fonts_doc.py

A test fails when the page and the bundled files stop saying the same thing.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from democut import looks  # noqa: E402
from democut import platform_support as plat  # noqa: E402

PAGE = ROOT / "docs" / "FONTS.md"
ASSETS = ROOT / "democut" / "assets"
GOOGLE = "https://github.com/google/fonts/tree/main/ofl/"
# The faces of the house look, older than the registry. Two of them serve every look.
HOUSE = (
    ("BricolageGrotesque-Bold.ttf", "Bricolage Grotesque 700", "BricolageGrotesque-OFL.txt",
     GOOGLE + "bricolagegrotesque", "salle-de-montage"),
    ("BricolageGrotesque96pt-ExtraBold.ttf", "Bricolage Grotesque 96pt 800",
     "BricolageGrotesque-OFL.txt", GOOGLE + "bricolagegrotesque", "salle-de-montage"),
    ("InstrumentSerif-Italic.ttf", "Instrument Serif 400 italic", "InstrumentSerif-OFL.txt",
     GOOGLE + "instrumentserif", "salle-de-montage"),
    ("Barlow-Regular.ttf", "Barlow 400", "Barlow-OFL.txt", GOOGLE + "barlow",
     "salle-de-montage, the Studio"),
    ("Barlow-Bold.ttf", "Barlow 700", "Barlow-OFL.txt", GOOGLE + "barlow",
     "salle-de-montage, the Studio"),
    ("JetBrainsMono-Regular.ttf", "JetBrains Mono 400", "JetBrainsMono-OFL.txt",
     "https://github.com/JetBrains/JetBrainsMono", "terminals and timecodes, most looks"),
    ("JetBrainsMono-Bold.ttf", "JetBrains Mono 700", "JetBrainsMono-OFL.txt",
     "https://github.com/JetBrains/JetBrainsMono", "terminals and timecodes, most looks"),
)
TOP = """# Fonts

Every font DemoCut draws with is in the box, in `democut/assets/fonts/`. Nothing is
fetched when a video renders, and nothing has to be installed on the computer.

They are the static files Google Fonts and JetBrains publish, bundled whole: not
subset, not renamed, not edited. Their licence texts are in
`democut/assets/font-licenses/`.

Both licences allow commercial use and embedding, and neither asks for a credit in a
video made with the font. That is why `post.md` names voices and pictures, never fonts.
What they do ask: the licence text travels with the font files, and the fonts are not
sold on their own.

This page is written by `python3 tools/make_fonts_doc.py`.

| File | Face | Licence | Used by | Source |
|---|---|---|---|---|
"""


def rows() -> List[str]:
    registry = json.loads((ASSETS / "look-fonts.json").read_text(encoding="utf-8"))
    worn = {}  # type: Dict[str, List[str]]
    for slug in looks.available():
        faces = looks.load(slug).get("engine", {}).get("type", {})
        for key in sorted(set(faces.values())):
            worn.setdefault(key, []).append(slug)
    said = [(entry["file"], "%s %s%s" % (entry["family"], entry["weight"],
                                         " italic" if entry["style"] == "italic" else ""),
             entry["licence"], entry["licence_file"], entry["source"],
             ", ".join(worn.get(key, [])) or "nothing")
            for key, entry in registry.items()]
    said += [(name, face, "OFL-1.1", text, source, used)
             for name, face, text, source, used in HOUSE]
    return ["| `%s` | %s | [%s](../democut/assets/font-licenses/%s) | %s | <%s> |"
            % (name, face, licence, text, used, source)
            for name, face, licence, text, source, used in sorted(said)]


def page() -> str:
    return TOP + "\n".join(rows()) + "\n"


if __name__ == "__main__":
    plat.write_text(PAGE, page())
    print(PAGE)
