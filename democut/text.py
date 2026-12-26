"""On-screen text rules: French accents, and never saying the same thing twice.

Two defects this module exists to prevent, both found by a human review of the
rendered frames rather than by a unit test:

* labels were written ``DEMO SYNTHETIQUE`` instead of ``DÉMO SYNTHÉTIQUE``.
  Nothing in the pipeline strips accents -- ``str.upper()`` keeps them and the
  bundled fonts have the glyphs -- so the accents were simply missing from the
  plans. :func:`missing_accents` makes that a testable defect.
* the hook card and the burned-in caption under it carried the same sentence,
  so a third of the frame repeated the other third. :func:`duplicates` turns
  that into a plan validation error.

The accent list is curated, not a dictionary: it covers the French words
DemoCut actually puts on screen. Adding a word is one line.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Dict, Iterable, List, Tuple

# Accented uppercase forms DemoCut's own labels, titles and captions use.
# A word is flagged only when its de-accented twin shows up on screen.
ACCENTED_WORDS = (
    "APRÈS",
    "DÉJÀ",
    "DÉMARRE",
    "DÉMO",
    "DÉMOS",
    "DÉMONSTRATION",
    "ÉCRAN",
    "ÉCRIRE",
    "ÉCRIT",
    "ÉDITÉ",
    "ÉTAPE",
    "ÉTAPES",
    "FILMÉ",
    "FILMÉE",
    "GÉNÉRÉ",
    "GÉNÉRÉE",
    "MESURÉ",
    "MESURÉE",
    "PARAMÈTRES",
    "PRÉPARER",
    "PRÉSENTE",
    "RÉCUPÈRES",
    "RÉEL",
    "RÉELLE",
    "RÉELLES",
    "RÉELS",
    "RÉSULTAT",
    "RÉSULTATS",
    "SÉLECTION",
    "SYNTHÉTIQUE",
    "SYNTHÉTIQUES",
    "TÂCHE",
    "TÂCHES",
    "VÉRIFIÉ",
    "VÉRIFIÉE",
    "VÉRITÉ",
)

# Correct French without its accent too ("Filme. Coupe."): only the word before
# tells the participle from the verb.
HOMOGRAPHS = {"FILME": frozenset(("NON", "PAS", "CLIP", "EST", "ÉTÉ", "ÉCRAN", "RUSH"))}

_WORD_RE = re.compile(r"[^\W\d_]+", re.UNICODE)


def strip_accents(text: str) -> str:
    """``Démo`` -> ``Demo``. Decompose, drop the combining marks, recompose."""
    decomposed = unicodedata.normalize("NFD", text)
    return unicodedata.normalize(
        "NFC", "".join(char for char in decomposed if not unicodedata.combining(char))
    )


def _accent_map() -> Dict[str, str]:
    """De-accented form -> the accented spelling DemoCut means by it.

    A collision would mean the list holds two words that only differ by their
    accents (``GÉNÉRÉ`` and ``GÉNÈRE``), which would make the suggestion a
    guess. Keep the list free of those rather than guessing.
    """
    mapping = {}
    for word in ACCENTED_WORDS:
        bare = strip_accents(word)
        if bare == word:
            continue
        if bare in mapping and mapping[bare] != word:
            raise ValueError(
                "ambiguous accent entry: %r and %r both strip to %r"
                % (mapping[bare], word, bare)
            )
        mapping[bare] = word
    return mapping


ACCENT_MAP = _accent_map()


def missing_accents(text: str) -> List[Tuple[str, str]]:
    """Words written without their accents, as ``(found, expected)`` pairs.

    Case-insensitive, and it reports the casing actually used so a failing
    test can quote the frame's own text back at the author.
    """
    found = []  # type: List[Tuple[str, str]]
    before = ""
    for match in _WORD_RE.finditer(text or ""):
        word, previous = match.group(0), before
        before = word.upper()
        if before in HOMOGRAPHS and previous not in HOMOGRAPHS[before]:
            continue
        expected = ACCENT_MAP.get(word.upper())
        if expected is None:
            continue
        if strip_accents(word.upper()) == word.upper():
            found.append((word, expected if word.isupper() else expected.capitalize()))
    return found


# --------------------------------------------------------------------------
# "Never show the same sentence twice"
# --------------------------------------------------------------------------

# Below this, a repeated fragment is a word or two ("DemoCut", "la preuve"),
# which is a deliberate echo rather than the same sentence rendered twice.
MIN_DUPLICATE_CHARS = 14

_PUNCTUATION_RE = re.compile(r"[^\w\s]", re.UNICODE)


def normalise(text: str) -> str:
    """Comparison form: no accents, no case, no punctuation, single spaces."""
    bare = strip_accents(text or "").lower()
    return " ".join(_PUNCTUATION_RE.sub(" ", bare).split())


def mentions(keyword: str, text: str) -> bool:
    """Whether a text says a keyword, whatever its accents, its case or its plural."""
    wanted, said = ([word.rstrip("s") or word for word in normalise(value).split()]
                    for value in (keyword, text))
    return bool(wanted) and any(said[at:at + len(wanted)] == wanted
                                for at in range(len(said) - len(wanted) + 1))


def duplicates(on_screen: Iterable[Tuple[str, str]], spoken: str) -> List[str]:
    """Report on-screen strings that repeat the spoken line, or each other.

    ``on_screen`` is ``(field name, text)`` pairs. The spoken line matters
    because it becomes a burned-in caption: printing it again as a title puts
    the same sentence on screen twice.
    """
    problems = []  # type: List[str]
    voice = normalise(spoken)
    seen = []  # type: List[Tuple[str, str]]
    for field, text in on_screen:
        value = normalise(text)
        if len(value) < MIN_DUPLICATE_CHARS:
            continue
        if voice and (value in voice or voice in value):
            problems.append(
                "%s repeats the spoken line, which is already burned in as a "
                "caption -- the same sentence would be on screen twice" % field
            )
        for other_field, other in seen:
            if value in other or other in value:
                problems.append("%s repeats %s on the same frame" % (field, other_field))
        seen.append((field, value))
    return problems
