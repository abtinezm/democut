"""How the user's own videos are signed, and whether their texts name DemoCut.

    ~/DemoCut/.signature.json    what a new project starts with

Three signatures: DemoCut's, nobody's, or the user's own brand, a profile kept
beside the clients'. Nobody is made to advertise DemoCut: every mark goes away with
one choice, and the line that names it in a post is off until somebody asks for it.
``link`` is what the card says instead of « Lien en bio »: an address, or nothing when empty.
A brand has its own.
A video made for a client carries that client's brand and never says DemoCut.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

from democut import endcard
from democut import platform_support as plat

FILE = ".signature.json"
DEFAULT = {"signature": "democut", "credit": False, "link": None}
THANKS = {"fr": "Démo montée avec DemoCut", "en": "Demo cut with DemoCut"}
BADGE_FILE = "democut-badge.svg"
BADGE = {"fr": "Démo faite avec DemoCut", "en": "Demo made with DemoCut"}

NO_BRAND = ("there is no brand of your own yet: save_client with mine true makes it, with a "
            "name, a logo, a colour and a link")


def habit(store_root) -> Dict[str, Any]:
    """What a new project starts with. Changing it leaves the others as they are."""
    try:
        kept = json.loads((Path(store_root) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        kept = {}
    kept = kept if isinstance(kept, dict) else {}
    signature, link = kept.get("signature"), kept.get("link")
    return {"signature": signature if signature in endcard.SIGNATURES else DEFAULT["signature"],
            "credit": kept.get("credit") is True,
            "link": link if isinstance(link, str) and len(link) <= endcard.MAX_LINK else None}


def keep_habit(store_root, given: Dict[str, Any]) -> Dict[str, Any]:
    from democut.clients import Clients
    from democut.project import ProjectError, _FileLock

    root = Path(store_root)
    if given.get("signature") == "brand" and not Clients(root).mine():
        raise ProjectError(NO_BRAND)
    root.mkdir(parents=True, exist_ok=True)
    with _FileLock(root / (FILE + ".lock")):
        kept = habit(root)
        for key in DEFAULT:
            kept[key] = given.get(key, kept[key])
        plat.write_text(root / FILE, json.dumps(kept, indent=2) + "\n")
    return kept


def of(project) -> Dict[str, Any]:
    """The signature and the credit of one project."""
    if project.data.get("client"):
        return dict(DEFAULT, signature="brand")
    return {key: project.data.get(key, DEFAULT[key]) for key in DEFAULT}


def end_card(project) -> Optional[Dict[str, Any]]:
    """What the plan's ``end_card`` becomes. None: the one DemoCut signs."""
    kept = project.clients()
    if project.data.get("client"):
        return kept.end_card(project.data["client"])
    chosen = of(project)
    signature, link = chosen["signature"], chosen["link"]
    if signature == "democut" and link is None:
        return None
    mine = kept.mine() if signature == "brand" else None
    # A brand whose folder went away leaves no mark, rather than somebody else's.
    if mine:
        return kept.end_card(mine["id"])
    card = {"signature": "neutral" if signature == "brand" else signature}
    return card if link is None else dict(card, link=link)


def thanks(language: str) -> str:
    """The line somebody may choose to add to a post."""
    return THANKS.get(language[:2].lower(), THANKS["en"])


def badge(language: str, address: str = "") -> Dict[str, str]:
    """A picture for a README and the line that shows it, linked to the video when it is online."""
    tongue = language[:2].lower() if language[:2].lower() in BADGE else "en"
    picture = "![%s](%s)" % (BADGE[tongue], BADGE_FILE)
    return {"file": str(Path(__file__).parent / "assets" / ("badge-%s.svg" % tongue)),
            "name": BADGE_FILE,
            "markdown": "[%s](%s)" % (picture, address) if address else picture}
