"""The number of a video in its series, where the picture and the texts say it."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

MAX_NAME = 40           # characters of a series' name
MAX_NUMBER = 500


def parse(raw: Any, problems: List[str]) -> Optional[Dict[str, Any]]:
    """The plan's optional ``episode``: ``{"series": "Lundi outils", "number": 2}``."""
    if raw is None:
        return None
    if (not isinstance(raw, dict) or not isinstance(raw.get("number"), int)
            or isinstance(raw.get("number"), bool) or not 1 <= raw["number"] <= MAX_NUMBER
            or not isinstance(raw.get("series", ""), str) or len(raw.get("series", "")) > MAX_NAME):
        problems.append("episode: expected {series, number}, a name of %d characters at most and "
                        "a number from 1 to %d" % (MAX_NAME, MAX_NUMBER))
        return None
    return {"series": " ".join(raw.get("series", "").split()), "number": raw["number"]}


_WORDS = {"fr": ("ép.", "épisode"), "es": ("ep.", "episodio"), "it": ("ep.", "episodio"),
          "pt": ("ep.", "episódio"), "de": ("folge", "folge")}


def mark(plan, whole: bool = False) -> str:
    """What the picture says of the number: ``ÉP. 2``, or ``ÉPISODE 2``. Empty for none."""
    episode = getattr(plan, "episode", None)
    if not episode:
        return ""
    short, long = _WORDS.get(plan.language[:2].lower(), ("ep.", "episode"))
    return "%s %d" % ((long if whole else short).upper(), episode["number"])


def line(plan) -> str:
    """The same for a caption, with the name of the series."""
    said = mark(plan, True).capitalize()
    name = (getattr(plan, "episode", None) or {}).get("series")
    return "%s, %s" % (name, said[:1].lower() + said[1:]) if name else said
