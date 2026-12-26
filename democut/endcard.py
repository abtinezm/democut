"""Whose mark a video ends on: DemoCut's, nobody's, or a brand's own.

The mark is the only thing this decides. What the end card says -- its line, its
command, its colours -- belongs to the plan and to the look.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from democut import ffmpeg

SIGNATURES = ("democut", "neutral", "brand")
DEFAULT = {"signature": "democut", "name": "", "logo": None, "link": None}
MAX_NAME, MAX_LINK = 40, 32
LOGO_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")

PLATE_LIGHT, PLATE_DARK = "#FFFFFF", "#111114"
SAMPLE = 96                     # pixels a side the logo is looked at


def parse(raw: Any, problems: List[str], base_dir: str) -> Dict[str, Any]:
    """The plan's optional ``end_card``."""
    kept = dict(DEFAULT)
    if raw is None:
        return kept
    if not isinstance(raw, dict):
        problems.append("end_card: expected an object with a signature")
        return kept
    unknown = sorted(set(raw) - set(DEFAULT))
    if unknown:
        problems.append("end_card: unknown key %s" % ", ".join(unknown))
    signature = raw.get("signature", "democut")
    if signature not in SIGNATURES:
        problems.append("end_card.signature: expected one of %s, got %r"
                        % (", ".join(SIGNATURES), signature))
        signature = "democut"
    kept["signature"] = signature
    for key, limit in (("name", MAX_NAME), ("link", MAX_LINK)):
        value = raw.get(key)
        if value is None:
            continue
        if not isinstance(value, str) or len(value) > limit:
            problems.append("end_card.%s: expected a string of at most %d characters"
                            % (key, limit))
            continue
        kept[key] = value.strip()
    logo = raw.get("logo")
    if logo is not None:
        if not isinstance(logo, str) or not logo.strip():
            problems.append("end_card.logo: expected a path to an image")
        elif Path(logo).suffix.lower() not in LOGO_SUFFIXES:
            problems.append("end_card.logo: expected a PNG, JPG or WebP file")
        else:
            path = Path(logo).expanduser()
            path = path if path.is_absolute() else Path(base_dir) / path
            if not path.is_file():
                problems.append("end_card.logo: file not found")
            kept["logo"] = str(path)
    if signature == "brand" and not (kept["name"] or kept["logo"]):
        problems.append("end_card: a brand signature needs a name or a logo")
    return kept


def of(plan) -> Dict[str, Any]:
    return getattr(plan, "end_card", None) or DEFAULT


def branded(plan) -> bool:
    """Whether DemoCut signs this video."""
    return of(plan)["signature"] == "democut"


def link(plan) -> str:
    """Where the card sends people. Empty when it sends them nowhere."""
    chosen = of(plan)["link"]
    if chosen is not None:
        return chosen
    return "Lien en bio" if plan.language.startswith("fr") else "Link in bio"


def edge(plan) -> str:
    """The name printed along the film's edge."""
    card = of(plan)
    if card["signature"] == "democut":
        return "DEMOCUT"
    return (card["name"] if card["signature"] == "brand" else "").upper()


def stat(plan) -> Optional[List]:
    """What changes when the logo file does, for a cache key."""
    logo = of(plan)["logo"]
    if not logo:
        return None
    try:
        found = Path(logo).stat()
    except OSError:
        return None
    return [found.st_size, int(found.st_mtime_ns)]


_looked = {}  # type: Dict[tuple, Dict]


def logo_facts(path) -> Dict[str, Any]:
    """A logo's size, and the plate it can be read on: none when it brings its own ground."""
    key = (str(path), Path(path).stat().st_mtime_ns)
    if key not in _looked:
        width, height = ffmpeg.probe(path).display_size()
        _, seen, _ = ffmpeg.run(
            [ffmpeg.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-i", str(path),
             "-frames:v", "1", "-vf", "scale=%d:%d:flags=area" % (SAMPLE, SAMPLE),
             "-f", "rawvideo", "-pix_fmt", "rgba", "pipe:1"], binary_stdout=True)
        _looked[key] = {"width": width, "height": height, "plate": plate_for(seen)}
    return _looked[key]


def plate_for(rgba: bytes) -> Optional[str]:
    """White or near black, whichever the visible part of a cut-out logo stands out on."""
    total = weight = 0.0
    clear = 0
    for at in range(0, len(rgba) - 3, 4):
        red, green, blue, alpha = rgba[at:at + 4]
        if alpha < 128:
            clear += 1
            continue
        total += (0.2126 * red + 0.7152 * green + 0.0722 * blue) / 255.0
        weight += 1
    if not weight or clear < len(rgba) / 4 * 0.02:
        return None
    return PLATE_DARK if total / weight > 0.72 else PLATE_LIGHT


def fitted(facts: Dict[str, Any], width: float, height: float) -> Dict[str, float]:
    """The logo and its plate at their largest inside ``width`` by ``height``."""
    pad = 40.0 if facts["plate"] else 0.0
    scale = min((width - 2 * pad) / facts["width"], (height - 2 * pad) / facts["height"])
    return {"w": facts["width"] * scale + 2 * pad, "h": facts["height"] * scale + 2 * pad,
            "pad": pad}
