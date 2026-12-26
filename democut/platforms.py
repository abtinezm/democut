"""What each platform wants around the video, and nothing sent to any of them.

One text per platform, ready to paste, and the boxes a person ticks there. A rule
is here only with the page it was read on, and the date of that reading. It helps
somebody post correctly; it is not legal advice.
"""

from __future__ import annotations

import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

from democut import endcard, episode
from democut import text as text_module

READ_ON = "2026-12-24"
PROMOTES = ("nothing", "own", "paid")
MUST, ADVICE = "must", "advice"

# Neither Reels nor Shorts has an address that opens its own upload form for
# everybody; these are the pages the button that adds a video is on.
PLATFORMS = {
    "tiktok": {"name": "TikTok", "upload": "https://www.tiktok.com/tiktokstudio/upload",
               "limit": 4000, "homes": ("tiktok.com",)},
    "reels": {"name": "Instagram Reels", "upload": "https://www.instagram.com/", "limit": 2200,
              "homes": ("instagram.com",)},
    "shorts": {"name": "YouTube Shorts", "upload": "https://www.youtube.com/upload",
               "limit": 5000, "homes": ("youtube.com", "youtu.be")},
}  # type: Dict[str, Dict[str, Any]]
MAX_TITLE = 100                 # a YouTube title, the mention included
MAX_KEYWORD, MAX_POST_TITLE = 40, 80

# Accepted words: the first thing read, never lost between hashtags.
MENTION = {"fr": "Publicité", "nl": "Reclame", "de": "Werbung", "es": "Publicidad",
           "it": "Pubblicità", "en": "Advertisement"}

_TIKTOK_AI = "https://www.tiktok.com/community-guidelines/en/integrity-authenticity"
_META_AI = ("https://transparency.meta.com/enforcement/taking-action/"
            "transparency-for-ai-generated-media/")
_YOUTUBE_AI = "https://support.google.com/youtube/answer/14328491"
_YOUTUBE_PAID = "https://support.google.com/youtube/answer/154235"
_BELGIUM = ("https://economie.fgov.be/fr/themes/ventes/publicite/"
            "vous-etes-createur-de-contenu")
_MUSIC = "https://www.soundstripe.com/blogs/tiktok-music-licensing-rules"

VOICED = ("synthetic", "cloned", "supplied")
_ALL = tuple(PLATFORMS)

# (id, platforms, when it applies, need, French, English, where it was read)
_STEPS = (
    ("approval", _ALL, lambda is_: is_["client"] and not is_["approved"], MUST,
     "Attends l'accord du client sur cette version : aucune page de relecture ne la valide "
     "encore.",
     "Wait for the client's approval of this version: no review page approves it yet.", ""),
    ("sort", _ALL, lambda is_: is_["promotes"] is None, MUST,
     "Dis si cette vidéo fait la promotion de quelque chose : la mention « publicité » en "
     "dépend.",
     "Say whether this video promotes something: the advertising mention depends on it.",
     _BELGIUM),
    ("brand", ("tiktok",), lambda is_: is_["promotes"] == "own", MUST,
     "Active la divulgation de contenu commercial, puis « Votre marque ».",
     "Turn on the commercial content disclosure, then \"Your brand\".", ""),
    ("paid", ("tiktok",), lambda is_: is_["promotes"] == "paid", MUST,
     "Active la divulgation de contenu commercial, puis « Contenu de marque ».",
     "Turn on the commercial content disclosure, then \"Branded content\".", ""),
    ("paid", ("reels",), lambda is_: is_["promotes"] == "paid", MUST,
     "Ajoute l'étiquette de partenariat rémunéré.",
     "Add the paid partnership label.", ""),
    ("paid", ("shorts",), lambda is_: is_["promotes"] == "paid", MUST,
     "Coche la case de promotion payée.", "Tick the paid promotion box.", _YOUTUBE_PAID),
    ("ai", ("tiktok",), lambda is_: is_["voice"] == "cloned", MUST,
     "Active « Contenu généré par IA » : la voix imite une vraie personne.",
     "Turn on \"AI-generated content\": the voice imitates a real person.", _TIKTOK_AI),
    ("ai", ("tiktok",), lambda is_: is_["voice"] == "synthetic", ADVICE,
     "Étiquette IA : pas obligatoire, la voix de synthèse n'est celle de personne de connu. "
     "Tu peux l'activer quand même.",
     "AI label: not required, the synthetic voice is nobody known. You may turn it on all the "
     "same.", _TIKTOK_AI),
    ("ai", ("reels",), lambda is_: is_["voice"] in ("synthetic", "cloned"), MUST,
     "Active l'étiquette IA : la voix de synthèse sonne vraie. Sans elle, Instagram peut ne "
     "plus recommander la vidéo.",
     "Turn on the AI label: the synthetic voice sounds real. Without it Instagram may stop "
     "recommending the video.", _META_AI),
    ("ai", ("shorts",), lambda is_: is_["voice"] == "cloned", MUST,
     "« Contenu modifié ou synthétique » : oui si la voix imite quelqu'un d'autre que toi, non "
     "si c'est ta propre voix clonée.",
     "\"Altered or synthetic content\": yes if the voice imitates somebody other than you, no "
     "if it is your own cloned voice.", _YOUTUBE_AI),
    ("ai", ("shorts",), lambda is_: is_["voice"] == "synthetic", ADVICE,
     "« Contenu modifié ou synthétique » : la règle vise ce qui trompe sur le réel, et ne dit "
     "rien d'une voix de synthèse générique. À toi de juger.",
     "\"Altered or synthetic content\": the rule is about what misleads on reality and says "
     "nothing of a generic synthetic voice. Your call.", _YOUTUBE_AI),
    ("ai", _ALL, lambda is_: is_["voice"] == "supplied", ADVICE,
     "La voix vient d'un fichier : si une IA l'a faite, active l'étiquette IA.",
     "The voice comes from a file: if an AI made it, turn on the AI label.", _META_AI),
    ("sound", ("tiktok", "reels"), lambda is_: is_["promotes"] in ("own", "paid"), MUST,
     "Garde le son de la vidéo : un titre tendance n'est pas licencié pour une promotion.",
     "Keep the video's own sound: a trending track is not licensed for a promotion.", _MUSIC),
    ("cover", ("tiktok", "reels"), lambda is_: True, ADVICE,
     "Choisis cover.png comme couverture.", "Choose cover.png as the cover.", ""),
    ("captions", ("shorts",), lambda is_: is_["voice"] != "none", ADVICE,
     "Ajoute captions.srt dans les sous-titres.", "Add captions.srt to the subtitles.", ""),
    ("kids", ("shorts",), lambda is_: True, MUST,
     "Réponds à la question « conçue pour les enfants ».",
     "Answer the question \"made for kids\".", ""),
    ("bio", ("tiktok", "reels"), lambda is_: is_["bio"], ADVICE,
     "Vérifie le lien de ta bio : la fin de la vidéo y envoie.",
     "Check the link in your bio: the end of the video points at it.", ""),
    ("pin", _ALL, lambda is_: True, ADVICE,
     "Une fois en ligne, poste le commentaire prévu et épingle-le.",
     "Once it is online, post the planned comment and pin it.", ""),
)


def belongs(platform: str, url: str) -> bool:
    """Whether an address is one of that platform's."""
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and any(
        host == home or host.endswith("." + home) for home in PLATFORMS[platform]["homes"])


def mention(language: str) -> str:
    return MENTION.get(language[:2].lower(), MENTION["en"])


def steps(platform: str, facts: Dict[str, Any], language: str = "en") -> List[Dict[str, str]]:
    """The boxes to tick on one platform, those that are due first."""
    french = language[:2].lower() == "fr"
    found = [{"id": name, "need": need, "text": fr if french else en, "source": source}
             for name, where, applies, need, fr, en, source in _STEPS
             if platform in where and applies(facts)]
    return sorted(found, key=lambda item: item["need"] != MUST)


def title(plan, kit: Dict[str, Any]) -> str:
    """The Shorts title: written, or the video's own, with the keyword in front if missing."""
    from democut import post

    written = kit.get("title")
    if written:
        return written
    hook = plan.scenes[0]
    said = post._plain(hook.title or hook.headline or hook.voice or plan.project)
    keyword = kit.get("keyword")
    if keyword and not text_module.mentions(keyword, said):
        said = "%s : %s" % (keyword, said) if plan.language[:2].lower() == "fr" \
            else "%s: %s" % (keyword, said)
    return _cut(said, MAX_POST_TITLE)


def _cut(said: str, limit: int) -> str:
    if len(said) <= limit:
        return said
    return said[:limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:.") + "…"


def texts(plan, kit: Dict[str, Any], credits: List[str], promotes: Optional[str],
          caption: int = 1) -> Dict[str, Dict[str, str]]:
    """What to paste on each platform: ``title`` is empty where there is none."""
    said = kit["captions"][caption - 1]
    advert = mention(plan.language) if promotes in ("own", "paid") else ""
    body = "\n\n".join(part for part in (
        said, episode.line(plan), " ".join(kit["hashtags"]), "\n".join(credits)) if part)
    headed = "%s\n%s" % (advert, body) if advert else body
    named = title(plan, kit)
    number = episode.mark(plan).capitalize()
    if number and not kit.get("title"):
        named = "%s \u00b7 %s" % (named, number)
    if advert:
        # A Short shows its title; its description has to be opened.
        named = "%s · %s" % (advert, named)
    return {"tiktok": {"title": "", "text": headed}, "reels": {"title": "", "text": headed},
            "shorts": {"title": _cut(named, MAX_TITLE), "text": headed}}


def on_screen(scene: Dict[str, Any]) -> List[str]:
    """Every word a scene of a resolved plan writes on the picture."""
    found = []  # type: List[str]

    def walk(value, key=""):
        if isinstance(value, dict):
            for name, item in value.items():
                walk(item, name)
        elif isinstance(value, (list, tuple)):
            for item in value:
                walk(item, key)
        elif isinstance(value, str) and key in ("label", "headline", "title", "subtitle",
                                                "caption", "text"):
            found.append(value)
    walk(scene)
    return found


def keyword_places(plan: Dict[str, Any], captions: Optional[List[str]]
                   ) -> Dict[str, bool]:
    """Where a resolved plan says its keyword: aloud, on the picture, in every caption."""
    keyword, scenes = plan["keyword"], plan.get("scenes") or []
    return {
        "voice": any(text_module.mentions(keyword, scene.get("voice") or "")
                     for scene in scenes),
        "screen": any(text_module.mentions(keyword, said)
                      for scene in scenes for said in on_screen(scene)),
        "caption": bool(captions) and all(text_module.mentions(keyword, item)
                                          for item in captions)}


def facts(plan, voice: str, promotes: Optional[str], client: bool, approved: bool
          ) -> Dict[str, Any]:
    return {"voice": voice, "promotes": promotes, "client": client, "approved": approved,
            "bio": endcard.of(plan)["link"] is None}


def too_long(made: Dict[str, Dict[str, str]]) -> List[Tuple[str, int, int]]:
    return [(name, len(made[name]["text"]), PLATFORMS[name]["limit"]) for name in PLATFORMS
            if len(made[name]["text"]) > PLATFORMS[name]["limit"]]
