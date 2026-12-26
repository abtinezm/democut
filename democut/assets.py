"""Bundled assets: the fonts DemoCut draws with.

The fonts ship with the package on purpose. Depending on a system font would
mean a different render on every machine -- and on Windows there is no
guarantee that any particular family is installed. Every family is under the SIL
Open Font License 1.1 or the Apache License 2.0; the licence texts sit next to
them in ``assets/font-licenses`` (kept out of ``fonts/`` so libass does not try
to parse them as fonts). ``docs/FONTS.md`` lists where each file came from.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Dict, List, Sequence

ASSETS_DIR = Path(__file__).resolve().parent / "assets"
FONTS_DIR = ASSETS_DIR / "fonts"
LICENSES_DIR = ASSETS_DIR / "font-licenses"
# Microsoft Fluent Emoji 3D, MIT (licence beside the files).
EMOJI_DIR = ASSETS_DIR / "emoji"

# Logical role -> bundled file. Presets refer to the roles, never to file names.
FONT_ROLES = {
    "sans": "Barlow-Regular.ttf",
    "sans_bold": "Barlow-Bold.ttf",
    "mono": "JetBrainsMono-Regular.ttf",
    "display": "BricolageGrotesque96pt-ExtraBold.ttf",
    "label": "BricolageGrotesque-Bold.ttf",
    "accent": "InstrumentSerif-Italic.ttf",
    "mono_bold": "JetBrainsMono-Bold.ttf",
}

# The identity's own faces, the only ones the motion engine draws with. Barlow
# stays for the FFmpeg engine, whose layout is measured for its widths.
MOTION_ROLES = ("display", "label", "accent", "mono", "mono_bold")

# Family names as libass sees them (used in ASS style lines).
FONT_FAMILIES = {
    "sans": "Barlow",
    "sans_bold": "Barlow",
    "mono": "JetBrains Mono",
    "display": "Bricolage Grotesque 96pt ExtraBold",
    "label": "Bricolage Grotesque",
    "accent": "Instrument Serif",
    "mono_bold": "JetBrains Mono",
}

# The faces the looks bring (``democut/looks``): role -> file, CSS and libass
# family names, licence and source. Data, so a new look adds no code here.
LOOK_FONTS = json.loads(
    (ASSETS_DIR / "look-fonts.json").read_text(encoding="utf-8"))  # type: Dict[str, Dict[str, str]]


def font_file(role: str) -> str:
    """File name of a bundled font, the house's or a look's."""
    if role in FONT_ROLES:
        return FONT_ROLES[role]
    if role in LOOK_FONTS:
        return LOOK_FONTS[role]["file"]
    raise KeyError("unknown font role %r, expected one of %s"
                   % (role, ", ".join(sorted(FONT_ROLES) + sorted(LOOK_FONTS))))


def font_family(role: str) -> str:
    """Family name as libass sees it."""
    return FONT_FAMILIES[role] if role in FONT_FAMILIES else LOOK_FONTS[role]["libass"]


def font_path(role: str) -> Path:
    """Absolute path of a bundled font by role."""
    return FONTS_DIR / font_file(role)


def missing_fonts() -> List[str]:
    names = list(FONT_ROLES.values()) + [font["file"] for font in LOOK_FONTS.values()]
    return [name for name in names if not (FONTS_DIR / name).is_file()]


def stage_fonts(work_dir, roles: Sequence[str] = ()) -> str:
    """Copy the fonts into the render work directory and return the relative name.

    FFmpeg is always run with ``cwd`` set to the work directory, so every path
    that ends up inside a filter string is a short ASCII relative one. That
    removes a whole class of quoting problems with accented user names, spaces
    and Windows drive letters -- the escaping helpers remain as a safety net
    and are tested on their own. ``roles`` adds a look's own faces.
    """
    destination = Path(work_dir) / "fonts"
    destination.mkdir(parents=True, exist_ok=True)
    for name in sorted(set(FONT_ROLES.values()) | {font_file(role) for role in roles}):
        source = FONTS_DIR / name
        if source.is_file():
            shutil.copyfile(str(source), str(destination / name))
    return "fonts"


def describe() -> Dict[str, object]:
    """Font inventory for ``doctor``."""
    fonts = []
    for role in sorted(FONT_ROLES) + sorted(LOOK_FONTS):
        name = font_file(role)
        path = FONTS_DIR / name
        fonts.append(
            {
                "role": role,
                "file": name,
                "family": font_family(role),
                "present": path.is_file(),
                "bytes": path.stat().st_size if path.is_file() else 0,
            }
        )
    return {
        "fonts_dir": str(FONTS_DIR),
        "fonts": fonts,
        "licenses": sorted(p.name for p in LICENSES_DIR.glob("*.txt"))
        if LICENSES_DIR.is_dir()
        else [],
    }
