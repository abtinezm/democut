"""One HTML file a client opens to watch a video, note what is wrong and approve it.

The file carries everything: a light copy of the video, one frame per scene, the
words and the credits. It loads nothing, sends nothing and names no folder of this
computer. What the client writes comes back as text, which :func:`read` turns into
the project's comments, each on the scene its timecode falls in.
"""

from __future__ import annotations

import base64
import html
import json
import re
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

from democut import activity, endcard, ffmpeg, pictures, redact, theme
from democut import platform_support as plat
from democut import text as text_module
from democut.project import Project, ProjectError, now

TEMPLATE = Path(__file__).with_name("review.html")
WIDTH = 720                     # of the light copy: readable, and small enough to send
HEAVY = 20 * 1024 * 1024        # past this, most mailboxes refuse the file
MAX_FEEDBACK = 40000
NEUTRAL = "#17181A"

MONTHS = {
    "fr": ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
           "septembre", "octobre", "novembre", "décembre"),
    "en": ("January", "February", "March", "April", "May", "June", "July", "August",
           "September", "October", "November", "December"),
}

WORDS = {
    "fr": {
        "version": "Version %d, %s, %s", "subject": "Retours sur « %s », version %d",
        "seconds": "%d\u00a0secondes",
        "t_noscript": "Ouvrez ce fichier dans un navigateur (Chrome, Safari, Edge ou Firefox) "
                      "pour lire la vidéo et écrire vos retours.",
        "t_notes": "Vos remarques",
        "t_notes_how": "Mettez la vidéo en pause là où quelque chose ne va pas, puis écrivez. Le "
                       "moment est noté avec la remarque.",
        "t_note": "Votre remarque", "t_placeholder": "Ce qu'il faut changer à ce moment",
        "t_whole": "Toute la vidéo", "t_add": "Ajouter",
        "t_answer": "Votre réponse", "t_approve": "Je valide cette version",
        "t_change": "Il y a des changements à faire", "t_name": "Votre nom",
        "t_copy": "Copier mes retours", "t_save": "Télécharger mes retours",
        "t_mail": "Ouvrir un e-mail",
        "t_nothing_sent": "Cette page n'envoie rien toute seule. Renvoyez vos retours à la "
                          "personne qui vous a donné ce fichier, par e-mail ou par message.",
        "t_shots": "Plan par plan", "t_post": "Textes proposés pour la publication",
        "t_rights": "Voix, images et crédits",
        "voice_synthetic": "La voix de cette vidéo est synthétique.",
        "voice_recorded": "La voix de cette vidéo est un enregistrement.",
        "voice_none": "Cette vidéo n'a pas de voix.",
        "hashtags": "Hashtags", "pinned": "Commentaire à épingler", "voice": "Voix",
        "credits": "Crédits à garder avec la vidéo",
        "script": {"go": "Aller à", "whole": "Toute la vidéo", "whole_short": "Général",
                   "remove": "Retirer", "by": "Par :", "decision": "Décision :",
                   "approved": "validé", "changes": "à corriger",
                   "empty": "Écrivez une remarque ou choisissez une réponse d'abord.",
                   "choose": "Choisissez une réponse : validé, ou des changements à faire.",
                   "copied": "Copié. Collez-le dans un e-mail ou un message.",
                   "not_copied": "La copie n'a pas marché : téléchargez vos retours.",
                   "saved": "Téléchargé. Renvoyez ce fichier.",
                   "mailed": "Votre messagerie s'ouvre. L'e-mail part quand vous l'envoyez.",
                   "map": "Chaque segment est un plan. Un repère marque chaque remarque."},
    },
    "en": {
        "version": "Version %d, %s, %s", "subject": "Feedback on \"%s\", version %d",
        "seconds": "%d\u00a0seconds",
        "t_noscript": "Open this file in a browser (Chrome, Safari, Edge or Firefox) to play the "
                      "video and write your feedback.",
        "t_notes": "Your notes",
        "t_notes_how": "Pause the video where something is wrong, then write. The moment is kept "
                       "with the note.",
        "t_note": "Your note", "t_placeholder": "What should change at this moment",
        "t_whole": "Whole video", "t_add": "Add",
        "t_answer": "Your answer", "t_approve": "I approve this version",
        "t_change": "Some things need to change", "t_name": "Your name",
        "t_copy": "Copy my feedback", "t_save": "Download my feedback", "t_mail": "Open an email",
        "t_nothing_sent": "This page sends nothing by itself. Return your feedback to the person "
                          "who gave you this file, by email or message.",
        "t_shots": "Shot by shot", "t_post": "Proposed text for the post",
        "t_rights": "Voice, images and credits",
        "voice_synthetic": "The voice in this video is synthetic.",
        "voice_recorded": "The voice in this video is a recording.",
        "voice_none": "This video has no voice.",
        "hashtags": "Hashtags", "pinned": "Comment to pin", "voice": "Voice",
        "credits": "Credits to keep with the video",
        "script": {"go": "Go to", "whole": "Whole video", "whole_short": "General",
                   "remove": "Remove", "by": "By:", "decision": "Decision:",
                   "approved": "approved", "changes": "changes needed",
                   "empty": "Write a note or choose an answer first.",
                   "choose": "Choose an answer: approved, or changes needed.",
                   "copied": "Copied. Paste it into an email or a message.",
                   "not_copied": "Copying did not work: download your feedback instead.",
                   "saved": "Downloaded. Send this file back.",
                   "mailed": "Your mail app is opening. The email leaves when you send it.",
                   "map": "Each segment is a shot. A marker shows each note."},
    },
}


# --------------------------------------------------------------------------
# The page
# --------------------------------------------------------------------------

def number_of(job: str) -> int:
    """``my-app.r3`` is version 3 for the person who looks at it."""
    return int(job.rsplit(".r", 1)[1])


def file_name(project: Project, job: str) -> str:
    return "%s-v%d.html" % (project.id, number_of(job))


def write(project: Project, folder: Path, job: str, contact: Optional[str] = None
          ) -> Dict[str, Any]:
    """Write the page beside the render. Returns ``{file, bytes, notices}``."""
    plan = _json(folder / "edit-plan.json")
    if not plan.get("scenes"):
        raise ProjectError("%s has no plan beside its video: render it again" % job)
    notices = []        # type: List[str]
    language = "fr" if str(plan.get("language", "")).startswith("fr") else "en"
    words = WORDS[language]
    client = project.client()
    kit = _json(folder / "post.json")
    video = folder / "final.mp4"
    length = ffmpeg.probe(video).duration or 0.0

    activity.stage(0.0, 0.6, "making a light copy of the video")
    film = light_copy(video, folder / "stills" / "review.mp4")
    activity.stage(0.6, 0.95, "one picture per scene")
    scenes, shots = [], []
    for scene in plan["scenes"]:
        at, lasts = scene["start_time"], scene["duration"]
        # Late in the scene: everything has landed, nothing has left.
        moment = min(at + lasts * 0.7, max(0.0, length - 0.1))
        frame = pictures.shrink(video, folder / "stills" / ("shot-%s.jpg" % scene["id"]), 400,
                                at=moment)
        scenes.append({"at": at, "lasts": lasts})
        said = " ".join((scene.get("voice") or scene.get("title") or "").replace("*", "").split())
        shots.append('<li><button type="button" data-at="%s" aria-label="%s %s"><img src="%s" '
                     'alt="" loading="lazy"></button><div><span class="time">%s</span><p>%s</p>'
                     "</div></li>" % (moment, words["script"]["go"], clock(at), data_url(frame),
                                      clock(at), _safe(said)))
    poster = folder / "cover.png"
    poster = (pictures.shrink(poster, folder / "stills" / "review-cover.jpg", 960)
              if poster.is_file() else folder / "stills" / ("shot-%s.jpg" % plan["scenes"][0]["id"]))

    name, version = project.data["name"], number_of(job)
    accent = (client or {}).get("accent") or NEUTRAL
    day = next((item["at"] for item in project.data["outputs"] if item["job"] == job), now())
    subject = words["subject"] % (redact.text(name), version)
    facts = {
        "key": "review:%s:%s" % (project.id, version), "length": round(length, 3),
        "scenes": scenes, "subject": subject, "words": words["script"],
        "file": "%s-v%d-%s.txt" % (project.id, version, "retours" if language == "fr"
                                   else "feedback"), "contact": contact or ""}
    fill = {key: html.escape(value) for key, value in words.items() if key.startswith("t_")}
    fill.update(
        lang=language, title=_safe("%s, version %d" % (name, version)), project=_safe(name),
        version=_safe(words["version"] % (version, date(day, language),
                                          words["seconds"] % round(length))),
        brand=_brand(project, client), accent=accent, on_accent=theme.ink_on(accent),
        deep=deepened(accent), poster=data_url(poster), shots="".join(shots),
        texts=_texts(kit, words), rights=_rights(kit, words),
        facts=json.dumps(facts, ensure_ascii=False).replace("<", "\\u003c"),
        film=base64.b64encode(film.read_bytes()).decode("ascii"))
    page = _filled(fill)
    _refuse_leaks(page, fill["film"], project)

    card = plan.get("end_card") or {}
    if client and card.get("signature") in ("neutral", "brand") and (
            card.get("name") != client["name"]):
        notices.append("this render does not end on the client's brand: it was made before the "
                       "client was chosen. Render again, then make the page from that render")
    if card.get("signature", "democut") == "democut" and client:
        notices.append("this render still ends on DemoCut's mark: it was made before the client "
                       "was chosen. Render again, then make the page from that render")
    quoted = json.dumps([kit, [scene.get("voice") for scene in plan["scenes"]], name],
                        ensure_ascii=False)
    if client and "democut" in quoted.lower():
        notices.append("the name, the script or the post text says DemoCut: change the plan if "
                       "the client should not see it")
    target = folder / file_name(project, job)
    plat.write_text(target, page)
    size = target.stat().st_size
    if size > HEAVY:
        notices.append("the page weighs %d MB: send it with a file transfer service, most "
                       "mailboxes refuse it" % round(size / 1e6))
    return {"file": target, "bytes": size, "notices": notices}


def light_copy(video: Path, target: Path) -> Path:
    if target.is_file() and target.stat().st_mtime >= video.stat().st_mtime:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg.ffmpeg(["-i", str(video), "-map_metadata", "-1", "-vf",
                   "scale='min(iw,%d)':-2:flags=lanczos,format=yuv420p" % WIDTH,
                   "-c:v", "libx264", "-preset", "medium", "-crf", "27", "-maxrate", "1600k",
                   "-bufsize", "3200k", "-c:a", "aac", "-b:a", "96k", "-ac", "2",
                   "-movflags", "+faststart", str(target)])
    return target


def _filled(values: Dict[str, str]) -> str:
    """Every ``{{name}}`` once, in one pass: a value is never looked into."""
    return re.sub(r"\{\{(\w+)\}\}", lambda found: values[found.group(1)],
                  TEMPLATE.read_text(encoding="utf-8"))


def _safe(value: Any) -> str:
    return html.escape(redact.text(str(value)))


def data_url(path: Path) -> str:
    kind = "image/png" if path.suffix == ".png" else "image/jpeg"
    return "data:%s;base64,%s" % (kind, base64.b64encode(path.read_bytes()).decode("ascii"))


def clock(seconds: float) -> str:
    whole = int(seconds + 0.001)
    return "%d:%02d" % divmod(whole, 60)


def date(stamp: str, language: str) -> str:
    year, month, day = (int(part) for part in stamp[:10].split("-"))
    name = MONTHS[language][month - 1]
    if language == "fr":
        return "%s %s %d" % ("1er" if day == 1 else day, name, year)
    return "%s %d, %d" % (name, day, year)


def deepened(colour: str) -> str:
    """The accent, darkened until text of that colour reads on white."""
    red, green, blue = (int(colour[at:at + 2], 16) for at in (1, 3, 5))
    while theme.contrast("#%02X%02X%02X" % (red, green, blue), "#FFFFFF") < 4.6:
        red, green, blue = (int(part * 0.92) for part in (red, green, blue))
    return "#%02X%02X%02X" % (red, green, blue)


def _brand(project: Project, client: Optional[Dict[str, Any]]) -> str:
    if not client:
        return ""
    logo = project.clients().logo(client["id"])
    if not logo:
        return '<div class="brand"><b>%s</b></div>' % _safe(client["name"])
    dark = endcard.logo_facts(logo)["plate"] == endcard.PLATE_DARK
    return '<div class="brand%s"><img src="%s" alt="%s"></div>' % (
        " dark" if dark else "", data_url(logo), _safe(client["name"]))


def _texts(kit: Dict[str, Any], words: Dict[str, Any]) -> str:
    if not kit.get("captions"):
        return ""
    rows = [(words["hashtags"], " ".join(kit.get("hashtags", []))),
            (words["pinned"], kit.get("pinned_comment", ""))]
    return ('<section><h2>%s</h2><ol class="texts">%s</ol><dl>%s</dl></section>' % (
        html.escape(words["t_post"]),
        "".join("<li>%s</li>" % _safe(item) for item in kit["captions"]),
        "".join("<dt>%s</dt><dd>%s</dd>" % (html.escape(label), _safe(value).replace("\n", "<br>"))
                for label, value in rows if value)))


def _rights(kit: Dict[str, Any], words: Dict[str, Any]) -> str:
    said = words.get("voice_" + str(kit.get("voice")))
    owed = kit.get("credits") or []
    if not said and not owed:
        return ""
    body = "<dt>%s</dt><dd>%s</dd>" % (html.escape(words["voice"]), html.escape(said)) if said \
        else ""
    if owed:
        body += "<dt>%s</dt>%s" % (html.escape(words["credits"]),
                                   "".join("<dd>%s</dd>" % _safe(line) for line in owed))
    return "<section><h2>%s</h2><dl>%s</dl></section>" % (html.escape(words["t_rights"]), body)


def _refuse_leaks(page: str, film: str, project: Project) -> None:
    """The last look before the file exists: nothing of this computer is in it."""
    seen = page.replace(film, "")
    for private in redact.home_prefixes() + [str(project.folder.parent)]:
        if private in seen or private.replace("\\", "\\\\") in seen:
            raise ProjectError("the review page would name a folder of this computer: nothing "
                               "was written")


def _json(path: Path) -> Dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


# --------------------------------------------------------------------------
# What comes back
# --------------------------------------------------------------------------

class Feedback(NamedTuple):
    version: Optional[int]
    by: str
    decision: Optional[str]                         # "approved", "changes" or None
    notes: List[Tuple[Optional[float], str]]        # seconds, None for the whole video


_VERSION = re.compile(r"\bversion\s+(\d+)\s*$", re.I)
_BY = re.compile(r"^(?:par|by|de|from)\s*:\s*(.*)$", re.I)
_DECISION = re.compile(r"^(?:decision)\s*:\s*(.*)$")
_NOTE = re.compile(r"^\W{0,3}\[\s*([^\]]{1,20}?)\s*\]\s*(.*)$")
_BARE = re.compile(r"^\W{0,3}(\d{1,2}:\d{2}(?:[.,]\d+)?)\s*[-:–—]?\s+(.*)$")
_CLOCK = re.compile(r"^(\d{1,3}):(\d{2}(?:[.,]\d+)?)$")
# An approval is only read in a line that says nothing else: "ok pour moi, sauf la fin" is a note.
_APPROVES = re.compile(r"^(?:c'est |ok[, ]+)?(?:je (?:la )?valide|valide|(?:i )?approved?|ok pour moi|"
                       r"bon pour accord|good to go|looks good to me)"
                       r"(?: (?:cette|la|this|the) (?:version|video))?[ .!]*$")
_HELLO = re.compile(r"^(?:bonjour|bonsoir|salut|hello|hi|hey|merci|thanks?|thank you)"
                    r"(?: [\w-]+){0,3}[ ,.!]*$")
_GENERAL = {"general", "global", "whole video", "toute la video", "tout"}


def read(text: str) -> Feedback:
    """The page's own text, or a client's message that names moments as ``0:07``.

    A mail program may have quoted it with ``>`` or broken its long lines: a line
    that starts nothing new continues the note above it.
    """
    if len(text) > MAX_FEEDBACK:
        raise ProjectError("text: expected at most %d characters" % MAX_FEEDBACK)
    version, by, decision = None, "", None
    notes = []          # type: List[Tuple[Optional[float], str]]
    loose = []          # type: List[str]
    for line in text.replace("\r", "").replace(" ", " ").split("\n"):
        line = re.sub(r"^(?:\s*>)+\s?", "", line).strip()
        plain = text_module.strip_accents(line).lower()
        if not line:
            continue
        found = _DECISION.match(plain)
        if found:
            said = found.group(1).strip()
            decision = ("approved" if (_APPROVES.fullmatch(said.replace("\u2019", "'"))
                                       or said.rstrip(" .!") == "ok")
                        else "changes" if said else None)
            if decision == "changes" and said not in ("a corriger", "changes", "changes needed"):
                loose.append(line)
            continue
        if version is None and not notes and _VERSION.search(line):
            version = int(_VERSION.search(line).group(1))
            continue
        found = _BY.match(line)
        if found and not notes and not by:
            by = "" if found.group(1).strip() == "-" else found.group(1).strip()[:80]
            continue
        found = _NOTE.match(line) or _BARE.match(line)
        if found:
            when = text_module.strip_accents(found.group(1)).lower()
            timed = _CLOCK.match(when)
            if timed or when in _GENERAL:
                at = (int(timed.group(1)) * 60 + float(timed.group(2).replace(",", "."))
                      if timed else None)
                notes.append((at, found.group(2).strip()))
                continue
        if decision is None and _APPROVES.match(plain.replace("\u2019", "'")):
            decision = "approved"
        elif _HELLO.match(plain):
            continue
        elif notes:
            notes[-1] = (notes[-1][0], (notes[-1][1] + " " + line).strip())
        else:
            loose.append(line)
    if loose:       # a plain message is one remark, and no word of a client is dropped
        notes.insert(0, (None, " ".join(loose)))
    return Feedback(version, by, decision, [note for note in notes if note[1]])


def scene_at(folder: Path, moment: Optional[float]) -> Optional[str]:
    """The scene on screen at that second of that render."""
    if moment is None:
        return None
    for scene in reversed(_json(folder / "edit-plan.json").get("scenes", [])):
        # The page counts whole seconds: 0:07 is anywhere up to 0:08.
        if moment + 0.5 >= scene["start_time"]:
            return scene["id"]
    return None


def keep(project: Project, text: str, job: Optional[str] = None) -> Dict[str, Any]:
    """Turn what a client answered into comments, once however often it is given."""
    found = read(text)
    if job is not None and found.version is not None and job != "%s.r%d" % (
            project.id, found.version):
        raise ProjectError("job: the feedback names a different version of the video")
    outputs = project.data["outputs"]
    if job is None and found.version is not None:
        job = "%s.r%d" % (project.id, found.version)
    if job is None and outputs:
        job = outputs[-1]["job"]
    output = next((item for item in outputs if item["job"] == job), None)
    if output is None:
        raise ProjectError("no render %s in this project: name the one the client looked at in job"
                           % (job or "yet"), "not_found")
    if not found.notes and found.decision is None:
        raise ProjectError("text: no note and no decision in it. A note looks like "
                           "\"[0:07] the logo is too small\"")
    decision = found.decision or "changes"
    known = {(item.get("job"), item.get("moment"), item["text"])
             for item in project.data["comments"]}
    scenes = {scene.get("id") for scene in (project.plan() or {}).get("scenes", [])}
    added, notices = [], []
    for moment, said in found.notes:
        said = redact.text(said)[:2000]
        if (job, moment, said) in known:
            continue
        scene = scene_at(project.folder / output["folder"], moment)
        if scene not in scenes:
            scene = None        # that scene has gone from the plan since
        origin = {"by": found.by or "client", "job": job}   # type: Dict[str, Any]
        if moment is not None:
            origin["moment"] = moment
        added.append(project.comment(said, scene, origin))
    if len(added) < len(found.notes):
        notices.append("%d of these notes were already in the project"
                       % (len(found.notes) - len(added)))
    record = {"job": job, "by": found.by, "decision": decision, "at": now(),
              "notes": len(found.notes)}
    with project.editing() as data:
        kept = data.setdefault("reviews", [])
        latest = next((item for item in reversed(kept) if item["job"] == job), None)
        if latest is None or any(latest[key] != record[key] for key in
                                 ("by", "decision", "notes")):
            kept.append(record)
    if found.decision is None:
        notices.append("no decision is written in it: counted as changes to make")
    if decision == "approved" and found.notes:
        notices.append("approved, with notes: read them before you deliver")
    return {"job": job, "decision": decision, "by": found.by, "added": added, "notices": notices}
