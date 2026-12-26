"""What a comment such as "more punchy, no emoji" changes, when that is certain.

Free text belongs to the user's own model: it reads every comment and rewrites
the plan. But some requests have one plain meaning, and those must hold whether
a model is connected or not. This module knows that short list, in English and
in French, clause by clause. What it does not recognise it says so, and leaves
open for whoever writes the plan. It never guesses.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, NamedTuple, Optional, Sequence

from democut import looks
from democut import style as style_module
from democut import text as text_module

SHORTEST, USUAL, LONGEST = 20.0, 25.0, 34.0

_NO = (r"\b(?:no|without|zero|remove|drop|delete|sans|pas d[e']?|aucun[es]?|enleve[rz]?|"
       r"retire[rz]?|vire[rz]?|supprime[rz]?|stop)\b(?:\W+\w+){0,3}?\W*")
_NOT = re.compile(r"\b(?:not|don'?t|never|ne|pas|jamais|n')\b")
_SPLIT = re.compile(r"[,;.\n!]+(?!\d)|\s+(?:and|et|but|mais|then|puis)\s+")
_FILLER = re.compile(r"^(?:please|s'il te plait|stp|svp|make it|make this|rends|rend|je veux|"
                     r"i want|it should be|let'?s|sois|soit|be|also|aussi|a bit|un peu|"
                     r"it|la video|the video|with|avec|la|le)\s+")
_SHOW = re.compile(r"^(?:show|include|feature|montre[rz]?|affiche[rz]?|on doit voir|"
                   r"fais voir|mets en avant|highlight)\s+(?:(?:the|a|an|my|our|le|la|les|un|une|"
                   r"des|mon|ma|mes|notre)\s+|l')?(.+)$")

_LOOK = [
    (r"\b(?:more|plus)\s+(?:de\s+|d')?(?:punch\w*|energ\w*|dynami\w*|rythm\w*|nerveu\w*|peps|"
     r"rapide\w*|fast)\b|\bpunchier\b|\bfaster\b|\bsnappier\b|^(?:punchy|dynamique|energetic)$",
     {"energy": "punchy"}),
    (r"\b(?:calmer|slower|quieter)\b|\b(?:less|moins)\s+(?:de\s+|d')?(?:punch\w*|energ\w*|"
     r"agit\w*|busy|frantic|rapide\w*|nerveu\w*|fast)\b|\bplus\s+(?:calme|pose\w*|lent\w*|"
     r"dou\w+|sobre)\b|^(?:calm|calme|sobre)$", {"energy": "calme"}),
    (r"\b(?:light|white|paper)\s+(?:theme|background|mode|base)\b|\b(?:fond|theme|mode)\s+"
     r"(?:clair|blanc)\b", {"base": "paper"}),
    (r"\b(?:dark|black)\s+(?:theme|background|mode|base)\b|\b(?:fond|theme|mode)\s+"
     r"(?:sombre|noir)\b", {"base": "ink"}),
    (_NO + r"(?:film\s+)?grain\b", {"grain": 0.0}),
    (r"\b(?:fewer|less|moins d[e'])\s*(?:stickers?|etiquettes?|tampons?)\b",
     {"stickers": "peu"}),
]


class Rules(NamedTuple):
    """Everything the comments settle, the last one to speak of a thing winning."""

    emoji: Dict[Optional[str], bool]    # by scene id, None for the whole video
    stickers: Dict[Optional[str], bool]
    duration: Optional[float]           # seconds to aim for
    show: List[str]                     # what has to be seen, in the user's words


class Reading(NamedTuple):
    style: Dict[str, Any]
    applied: List[str]      # what was understood, in English
    unread: List[str]       # clauses left to whoever writes the plan
    pending: bool           # something is still to be done in the plan


def _plain(value: str) -> str:
    return " ".join(text_module.strip_accents(value).lower().replace("’", "'").split())


def _clauses(comment: str) -> List[str]:
    found = []
    for part in _SPLIT.split(_plain(comment)):
        part = part.strip(" -:\"'()")
        while _FILLER.match(part):
            part = _FILLER.sub("", part, count=1)
        if part:
            found.append(part)
    return found


def _colour(clause: str) -> Optional[str]:
    if not re.search(r"\b(?:accent|colou?r|couleur)\b", clause):
        return None
    for word in re.findall(r"#[0-9a-f]{6}\b|#[0-9a-f]{3}\b|[a-z]+", clause):
        if word not in ("accent", "color", "colour", "couleur"):
            accent = style_module._accent(word) if word.startswith("#") else (
                word if word in style_module.ACCENTS else style_module.ALIASES.get(word))
            if accent:
                return accent
    return None


def _named_look(clause: str) -> Optional[str]:
    """``style manga`` or ``look riso zine``: the name alone could be anything."""
    for slug in looks.available():
        name = r"[\s-]*".join(slug.split("-"))
        short = slug.split("-")[0] if slug in ("riso-zine", "swiss-brutal", "neon-arcade",
                                               "clay-pop", "cinema-noir") else name
        if re.search(r"\b(?:look|style|da|direction|mode|facon)\s+(?:\w+\s+)?(?:%s|%s)\b"
                     % (name, short), clause) or re.search(
                         r"^(?:%s)$|\b(?:%s|%s)\s+(?:look|style)\b" % (name, name, short), clause):
            return slug
    return None


def _one(clause: str, scene: Optional[str]) -> Optional[Dict[str, Any]]:
    """What one clause asks for; None when it is not on the list."""
    for word, key in ((r"emojis?\b", "emoji"), (r"(?:stickers?|etiquettes?|tampons?)\b",
                                                "stickers")):
        if re.search(_NO + word, clause):
            return {key: False}
        if re.search(r"\b" + word, clause) and re.search(
                r"\b(?:add|with|more|put|ajoute[rz]?|avec|plus|mets?|mettre)\b", clause) \
                and not _NOT.search(clause):
            return {key: True, "partly": True}     # which one is for the model to say
    if scene:
        return None         # a look belongs to the whole video
    if not re.search(r"\b(?:not|don'?t|never|jamais)\b", clause):
        named = _named_look(clause)
        if named:
            return {"style": {"look": named}}
        for pattern, look in _LOOK:
            if re.search(pattern, clause):
                return {"style": look}
        accent = _colour(clause)
        if accent:
            return {"style": {"accent": accent}}
        seconds = re.search(r"\b(\d{1,3})\s*(?:s|sec|seconds?|secondes?)$", clause)
        if seconds and re.search(r"^(?:\d|in |under |about |max|en |moins de |environ |keep |"
                                 r"duree|length|less than )", clause):
            return {"duration": min(LONGEST, max(SHORTEST, float(seconds.group(1))))}
        if re.search(r"\bshorter\b|\bplus court\w*\b|\braccourci\w*\b", clause):
            return {"duration": SHORTEST}
        if re.search(r"\blonger\b|\bplus long\w*\b|\brallonge\w*\b", clause):
            return {"duration": LONGEST}
    wanted = _SHOW.match(clause)
    if wanted:
        return {"show": wanted.group(1), "partly": True}
    return None


# "Dark" and "light" on the looks that have both.
_GROUNDS = {"swiss-brutal": ("base", "noir", "blanc"), "editorial-luxe": ("base", "nuit", "creme"),
            "manga": ("page", "nuit", "jour"), "scrapbook": ("page", "nuit", "cahier")}


def _for_look(asked: Dict[str, Any], look: str) -> Optional[Dict[str, Any]]:
    """The same wish on the project's look; None when that look has no such thing."""
    if look == looks.HOUSE or "look" in asked:
        return asked
    if "base" in asked:
        if look not in _GROUNDS:
            return None
        knob, dark, light = _GROUNDS[look]
        return {knob: dark if asked["base"] == "ink" else light}
    known = looks.load(look)["knobs"]
    return asked if all(key in known or key == "accent" for key in asked) else None


def read(comment: str, scene: Optional[str] = None, look_worn: str = looks.HOUSE) -> Reading:
    """What one comment settles by itself, and what it leaves to be decided.

    ``look_worn`` is the project's look: a wish that look has no knob for is
    left to whoever writes the plan, never a reason to change the whole look.
    """
    look, applied, unread = {}, [], []  # type: Dict[str, Any], List[str], List[str]
    pending = False
    for clause in _clauses(comment):
        found = _one(clause, scene)
        if found and found.get("style"):
            asked = _for_look(found["style"], look.get("look", look_worn))
            found = dict(found, style=asked) if asked is not None else None
        if found is None or found.get("partly"):
            unread.append(clause)
            pending = True
            continue
        look.update(found.get("style", {}))
        applied += ["%s = %s" % pair for pair in sorted(found.get("style", {}).items())]
        where = " in scene %s" % scene if scene else ""
        for key in ("emoji", "stickers"):
            if key in found:
                applied.append("no %s%s" % (key, where))
        if "duration" in found:
            applied.append("aim for about %d seconds" % found["duration"])
            pending = True
    return Reading(look, applied, unread, pending)


def rules(comments: Sequence[Dict[str, Any]]) -> Rules:
    """What still holds, over every comment of a project, in order."""
    found = Rules({}, {}, None, [])
    for comment in comments:
        scene = comment.get("scene")
        for clause in _clauses(comment["text"]):
            effect = _one(clause, scene) or {}
            for key, known in (("emoji", found.emoji), ("stickers", found.stickers)):
                if key in effect:
                    if not scene:
                        known.clear()
                    known[scene] = effect[key]
            if "duration" in effect:
                found = found._replace(duration=effect["duration"])
            if "show" in effect:
                found.show.append(effect["show"])
    return found


def enforce(plan: Dict[str, Any], held: Rules) -> List[str]:
    """Take out of ``plan`` what a comment forbids. Returns what was removed."""
    removed = []
    for group in ("scenes", "hook_variants"):
        for scene in plan.get(group) or []:
            for kind, known in (("emoji", held.emoji), ("sticker", held.stickers)):
                allowed = known.get(scene.get("id"), known.get(None, True))
                if kind in scene and not allowed:
                    del scene[kind]
                    removed.append("scene %s: %s removed, a comment asks for none"
                                   % (scene.get("id"), kind))
    return removed
