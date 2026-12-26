"""What only the Studio's page needs: ``POST /api/studio/<name>``.

The operations are the public contract, shared with MCP. These are the page's
own questions, whose answers follow its screens and may change with them: what
was understood of a file, the storyboard, a voice to listen to, the user's own
AI. Same rules as an operation: arguments checked against a schema, ids and not
paths, nothing private in an answer.
"""

from __future__ import annotations

import base64
import binascii
import json
import shutil
import tempfile
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, Optional

from democut import __version__, activity, bridge, buffer, buffer_ops, client_ops, clients
from democut import draft, endcard, facts, ffmpeg, jobs, jsonschema, keychain
from democut import first_run, neural, node, ocr, operations, pictures, publish_ops, recorded
from democut import redact, sniff
from democut import openings, radar, renderqueue, results, series, speech
from democut import platform_support as plat
from democut import signing, storyboard, style, translate, version_ops, versions, voice, writer
from democut.contracts import LANGUAGE, PROJECT, STYLE, choice, flag, integer, many, maybe, takes
from democut.contracts import text
from democut.operations import App, Call
from democut.plan import EditPlan, PlanError
from democut.project import MOVING, VISUAL, Project, ProjectError, now, slug

SETTINGS = "studio.json"
MAX_LOOKS = 40
FRAMES = 10             # in a filmstrip
CUT = 7.0               # of draft.movement: the whole picture changed
CUT_GAP = 1.0           # seconds between two scenes worth a button
MAX_MOMENTS = 12
READ_AT = 3             # frames of a recording whose text is read
PEAKS = 120             # bars of a waveform
SAMPLE_CHARS = 120
SAMPLES = {"fr": "Regarde. Trois secondes, et ta démo est montée.",
           "en": "Watch this. Three seconds, and your demo is cut."}


class Route(NamedTuple):
    input: Dict[str, Any]
    run: Callable[[App, Call, Dict[str, Any]], Dict[str, Any]]
    changes: bool


ROUTES = {}     # type: Dict[str, Route]


def route(name: str, input: Dict[str, Any], changes: bool = False):
    def keep(function):
        ROUTES[name] = Route(input, function, changes)
        return function
    return keep


def run(app: App, name: str, given: Any, call: Optional[Call] = None) -> Dict[str, Any]:
    """Like :func:`operations.run`, for the page's own questions."""
    chosen = ROUTES[name]
    problems = jsonschema.problems(given, chosen.input)
    if problems:
        if name == "keep_buffer_key":
            # Schema errors normally quote bad values, including malformed credentials.
            raise ProjectError("expected an object containing a Buffer key of 8 to 2000 characters")
        raise ProjectError(problems)
    call = call or Call()
    with activity.watching(activity.Activity(call.progress, call.cancelled)):
        done = chosen.run(app, call, given)
    if chosen.changes:
        app.touched(given["project"])
    return done


# --------------------------------------------------------------------------
# This computer
# --------------------------------------------------------------------------

def settings(app: App) -> Dict[str, Any]:
    """The AI bridge is off until somebody turns it on."""
    kept = {"ai": "off", "looks": [], "examples": {}}   # type: Dict[str, Any]
    try:
        saved = json.loads((app.store.root / SETTINGS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return kept
    if saved.get("ai") in bridge.LABELS:
        kept["ai"] = saved["ai"]
    if isinstance(saved.get("examples"), dict):
        kept["examples"] = {key: value for key, value in saved["examples"].items()
                            if isinstance(value, str)}
    for look in saved.get("looks") or []:
        problems = []       # type: List[str]
        if isinstance(look, dict) and isinstance(look.get("name"), str):
            values = style.parse(look.get("style"), problems)
            if not problems:
                kept["looks"].append({"name": look["name"][:40], "style": values,
                                      "shades": style.shades(values)})
    return kept


def _keep(app: App, kept: Dict[str, Any]) -> Dict[str, Any]:
    app.store.root.mkdir(parents=True, exist_ok=True)
    plat.write_text(app.store.root / SETTINGS,
                    json.dumps(kept, indent=2, ensure_ascii=False) + "\n")
    return kept


@route("about", takes())
def _about(app, call, given):
    engine = node.describe()
    return dict(settings(app), version=__version__, root=redact.paths(str(app.store.root)),
                tools=[{"name": name, "label": bridge.LABELS[name]} for name in bridge.found()],
                motion=node.available(), motion_reason=redact.text(engine.get("reason") or ""),
                reads_pictures=ocr.reader() is not None, hears=speech.available(),
                speaks=[item["engine"] for item in voice.available_engines()
                        if item["available"] and item["engine"] in neural.CATALOGUE],
                catalogue=operations.catalogue())


@route("settings", takes(["ai"], ai=choice(("off",) + tuple(bridge.LABELS), "Who answers.")))
def _settings(app, call, given):
    if given["ai"] != "off" and not bridge.find(given["ai"]):
        raise ProjectError("%s is not installed on this computer" % bridge.LABELS[given["ai"]])
    return _keep(app, dict(settings(app), ai=given["ai"]))


@route("save_look", takes(["name", "style"], name=text(minLength=1, maxLength=40), style=STYLE))
def _save_look(app, call, given):
    problems = []       # type: List[str]
    values = style.parse(given["style"], problems)
    if problems:
        raise style.StyleError(problems)
    kept = settings(app)
    name = " ".join(given["name"].split())
    kept["looks"] = [item for item in kept["looks"] if item["name"] != name][-MAX_LOOKS + 1:]
    kept["looks"].append({"name": name, "style": values, "shades": style.shades(values)})
    return _keep(app, kept)


@route("forget_look", takes(["name"], name=text()))
def _forget_look(app, call, given):
    kept = settings(app)
    kept["looks"] = [item for item in kept["looks"] if item["name"] != given["name"]]
    return _keep(app, kept)


def _installer(app: App) -> first_run.Installer:
    """The one installation this process may have under way."""
    if app.installer is None:
        app.installer = first_run.Installer()
    return app.installer


@route("setup", takes())
def _setup(app, call, given):
    """What is missing on this computer, and how to get it."""
    return dict(first_run.look(), install=_installer(app).view())


@route("install_voice", takes(language=choice(("fr", "en"), "The voices to fetch first."),
                              cancel={"type": "boolean", "description": "Stop it instead."}))
def _install_voice(app, call, given):
    """Install the free voice in DemoCut's own folder. Returns at once: ``setup`` follows it."""
    installer = _installer(app)
    if given.get("cancel"):
        return {"install": installer.cancel()}
    return {"install": installer.start(language=given.get("language", "fr"))}


# --------------------------------------------------------------------------
# Projects and what is in them
# --------------------------------------------------------------------------

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "cli"


@route("example", takes(["language"], language=choice(("fr", "en"), "Of its texts and voice.")))
def _example(app, call, given):
    """A project to look around in, made from ``examples/cli``. The same one each time."""
    language = given["language"]
    kept = settings(app)
    known = kept["examples"].get(language)
    if known:
        try:
            if app.store.open(known).data["revision"]:
                return {"project": known, "made": False}
        except ProjectError:
            pass                    # it was thrown away: make another
    activity.stage(0.0, 0.5, "opening the example")
    french = language == "fr"
    project = app.store.create("Exemple CLI" if french else "CLI example", language)
    project.add_file(EXAMPLE / "cli-evidence.txt", "copy")
    plan = json.loads((EXAMPLE / ("edit-plan.json" if french else "edit-plan.en.json"))
                      .read_text(encoding="utf-8"))
    # Its photo, when this copy of DemoCut has it: nothing then needs the network.
    photos = EXAMPLE / "web-assets"
    if photos.is_dir():
        shutil.copytree(str(photos), str(project.folder / "plan" / "web-assets"))
    writer.accept(project, json.dumps(plan), "example", "the example of the box")
    _keep(app, dict(settings(app), examples=dict(kept["examples"], **{language: project.id})))
    app.touched(project.id)
    return {"project": project.id, "made": True}


def _cover(app: App, project: Project) -> Dict[str, Any]:
    """The picture that stands for a project, and where it is at."""
    states = {}
    for output in project.data["outputs"]:
        try:
            states[output["job"]] = app.jobs.status(output["job"])["state"]
        except ProjectError:
            continue
    seen = {"state": "empty", "cover": None, "video": None, "fits": "cover",
            "duration": None}     # type: Dict[str, Any]
    if project.data["inputs"]:
        seen["state"] = "inputs"
    if project.data["revision"]:
        seen["state"] = "plan"
    for output in sorted(reversed(project.data["outputs"]), key=project.aside):
        folder = project.folder / output["folder"]
        if states.get(output["job"]) == jobs.DONE and (folder / "cover.png").is_file():
            small = pictures.shrink(folder / "cover.png", folder / "stills" / "cover-480.jpg", 480)
            seen.update(state="video", cover=project.relative(small),
                        video=project.relative(folder / "final.mp4"), quality=output["quality"])
            break
    if any(state in jobs.ACTIVE for state in states.values()):
        seen["state"] = "rendering"
    if not seen["cover"]:
        drawn = sorted((project.folder / "previews" / "story").glob("*/00.jpg"),
                       key=lambda item: item.stat().st_mtime)
        if drawn and project.data["revision"]:
            seen["cover"] = project.relative(drawn[-1])
    if not seen["cover"]:
        for record in project.data["inputs"]:
            if record["kind"] in VISUAL:
                try:
                    seen.update(cover=pictures.still(project, record).file, fits="contain")
                    break
                except (ProjectError, ffmpeg.FFmpegError):
                    continue
    return seen


@route("radar", takes(topic=text(maxLength=radar.MAX_TOPIC)))
def _radar(app, call, given):
    """The last list and what was kept. Opening the page asks nothing of the network."""
    found = radar.Radar(app.store)
    return dict(found.find(given.get("topic", ""), ask=False), kept=found.kept())


@route("projects", takes(limit=integer("At most.", minimum=1, maximum=60)))
def _projects(app, call, given):
    shown = []
    for project in app.store.list()[:given.get("limit", 12)]:
        data = project.data
        shown.append(redact.deep(dict(
            _cover(app, project), id=project.id, name=data["name"], updated=data["updated"],
            inputs=len(data["inputs"]), scenes=(data["revisions"] or [{}])[-1].get("scenes", 0))))
    return {"projects": shown}


@route("programme", takes())
def _programme(app, call, given):
    """The series, what is planned or posted and when, and the line of renders."""
    kept, films = series.Series(app.store.root), []
    for project in app.store.list():
        data = project.data
        if not (data.get("series") or data.get("planned") or data.get("posted")):
            continue
        made = renderqueue.finished(app.queue, project, project.episode())
        films.append(redact.deep({
            "id": project.id, "name": data["name"], "series": data.get("series"),
            "planned": data.get("planned"), "scenes": bool(data["revision"]),
            "posted": sorted({item["at"][:10] for item in data.get("posted", [])}),
            "ready": bool(made), "checked": bool(made) and made.get("qa") == "pass"}))
    known = [kept.open(name) for name in kept.names()]
    due = sum(bool(item["due"]) for item in results.posts(app.store, now()))
    return {"due": due, "films": films, "queue": app.queue.view(), "series": redact.deep(
        [{key: one[key] for key in ("id", "name", "looks", "created")} for one in known])}


@route("decide", takes(["month", "text"], month=text(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
                       text=text("Empty to take it away.", maxLength=results.MAX_DECISION)))
def _decide(app, call, given):
    return {"decisions": results.decide(app.store.root, given["month"], given["text"])}


def peaks(path: Path, count: int = PEAKS) -> List[float]:
    """The loudness of a sound in ``count`` bars, 0 to 1."""
    _, data, _ = ffmpeg.ffmpeg(["-i", str(path), "-vn", "-ac", "1", "-ar", "4000", "-f", "s16le",
                                "-c:a", "pcm_s16le", "pipe:1"], binary_stdout=True)
    total = len(data) // 2
    if not total:
        return []
    samples = memoryview(data[:total * 2]).cast("h")
    count = min(count, total)
    bars = []
    for at in range(count):
        part = samples[at * total // count:(at + 1) * total // count]
        # A hundred values are enough to know how loud a tenth of a second is.
        bars.append(max(abs(value) for value in part[::max(1, len(part) // 100)]))
    top = float(max(bars)) or 1.0
    return [round(bar / top, 3) for bar in bars]


def _moments(project: Project, record: Dict[str, Any]) -> List[float]:
    """Where the scenes of a recording start."""
    duration = record["media"]["duration"]
    moves = draft.movement(project.input_path(record, playable=True), duration)
    found = [0.0]
    # The clearest changes first: a cut and its flash are one moment, not three.
    ranked = sorted(enumerate(moves.change), key=lambda pair: -pair[1])
    for at, change in ranked:
        moment = round(at * moves.step, 2)
        if change < CUT or len(found) >= MAX_MOMENTS:
            break
        if moment < duration - 0.3 and all(abs(moment - other) >= CUT_GAP for other in found):
            found.append(moment)
    return sorted(found)


def _filmstrip(project: Project, record: Dict[str, Any]) -> List[Dict[str, Any]]:
    duration = record["media"]["duration"]
    source = project.input_path(record, playable=True)
    folder = project.folder / "previews" / record["id"]
    times = [round((at + 0.5) * duration / FRAMES, 3) for at in range(FRAMES)]

    def one(pair):
        at, moment = pair
        return pictures.shrink(source, folder / ("strip-%02d.jpg" % at), 420, at=moment)

    # Seeking costs more waiting than work, so a few are done at once.
    with ThreadPoolExecutor(4) as pool:
        files = list(pool.map(one, enumerate(times)))
    return [{"at": moment, "file": project.relative(path)} for moment, path in zip(times, files)]


def _understood(project: Project, record: Dict[str, Any]) -> Dict[str, Any]:
    told = {"input": record["id"], "frames": [], "moments": [], "text": [], "peaks": [],
            "still": None, "lines": 0, "excerpt": [], "commands": [], "sentences": [],
            "title": ""}        # type: Dict[str, Any]
    kind = record["kind"]
    if kind in VISUAL:
        told["still"] = pictures.still(project, record).file
        looked = [None]     # type: List[Optional[float]]
        if kind in MOVING:
            activity.stage(0.1, 0.5, "looking for the scenes")
            told["frames"] = _filmstrip(project, record)
            told["moments"] = _moments(project, record)
            ends = told["moments"][1:] + [record["media"]["duration"]]
            longest = sorted(zip(told["moments"], ends), key=lambda pair: pair[0] - pair[1])
            looked = [round((start + end) / 2, 2) for start, end in sorted(longest[:READ_AT])]
        activity.stage(0.5, 1.0, "reading the picture")
        for at in looked if ocr.reader() else []:
            shown = project.input_path(record) if kind == sniff.IMAGE else pictures.shrink(
                project.input_path(record, playable=True),
                project.folder / "previews" / record["id"] / ("read-%09.3f.jpg" % at), 2000, at=at)
            for line in ocr.read(shown):
                if line not in [item["text"] for item in told["text"]]:
                    told["text"].append({"at": at, "text": line[:160]})
        told["text"] = told["text"][:40]
    elif kind == sniff.AUDIO:
        told["peaks"] = peaks(project.input_path(record))
    else:
        mine = [item for item in project.sources() if item["input"] == record["id"]]
        read = facts.read(mine, [record], record["name"])
        told["title"] = read.name
        told["commands"] = [item.text for item in read.commands[:4]]
        told["sentences"] = [item.text for item in read.sentences[:4]]
        told["lines"] = sum(len(item["text"].splitlines()) for item in mine)
        told["excerpt"] = [line[:200] for item in mine[:1] for line in item["text"].splitlines()
                           if line.strip()][:14]
    return redact.deep(told)


@route("look", takes(["project", "input"], project=PROJECT, input=text()))
def _look(app, call, given):
    """What DemoCut understood of one input. Kept, because a recording takes seconds."""
    project = app.store.open(given["project"])
    record = project.input(given["input"])
    kept = project.folder / "previews" / record["id"] / "look.json"
    if kept.is_file():
        told = json.loads(kept.read_text(encoding="utf-8"))
        if told.get("version") == __version__:
            return told["look"]
    told = _understood(project, record)
    plat.write_text(kept, json.dumps({"version": __version__, "look": told}, ensure_ascii=False))
    return told


# --------------------------------------------------------------------------
# The story
# --------------------------------------------------------------------------

@route("storyboard", takes(["project"], project=PROJECT, style=STYLE,
                           scenes=many(text(), maxItems=14)))
def _storyboard(app, call, given):
    project = app.store.open(given["project"])
    look, said = None, []       # type: Any
    if "style" in given:
        problems = []           # type: List[str]
        look = style.merge(style.parse(given["style"], problems, said), project.data["style"])
        if problems:
            raise style.StyleError(problems)
    if project.data["revision"]:
        told = storyboard.draw(project, look, given.get("scenes"))
    else:
        told = storyboard.sample(project, project.data["style"] if look is None else look)
    return dict(told, notes=[redact.text(item) for item in said + told["notes"]],
                revision=project.data["revision"])


@route("hooks", takes(["project"], project=PROJECT), changes=True)
def _hooks(app, call, given):
    """Three openings out of the project's own words, without any AI."""
    project = app.store.open(given["project"])
    plan = project.plan()
    if not plan:
        raise ProjectError("there is no plan yet", "not_found")
    _, checked = project.validate(plan)
    plan["hook_variants"] = draft.openings(project, plan, checked.total_duration)
    number, _ = project.save_plan(plan, "studio", "three openings to choose from")
    return {"revision": number}


@route("versions", takes(["project"], project=PROJECT))
def _versions(app, call, given):
    """For each opening of the plan, its latest render that still shows today's plan."""
    project = app.store.open(given["project"])
    plan = project.plan()
    seen = []
    for hook in openings.names(plan) if plan else []:
        for output in reversed(project.data["outputs"]):
            if project.cut_changed(output, hook):
                continue
            try:
                work = app.jobs.status(output["job"])
            except ProjectError:        # its folder was thrown away
                continue
            if work["state"] in jobs.ACTIVE + (jobs.DONE,):
                seen.append(dict(work, opens=hook, folder=output["folder"]))
                break
    return {"versions": seen}


# --------------------------------------------------------------------------
# The user's own AI
# --------------------------------------------------------------------------

_WISH = text("What the user asks, in their words.", maxLength=2000)


@route("prompt", takes(["project"], project=PROJECT, wish=_WISH))
def _prompt(app, call, given):
    """The question, for the user to paste where their AI is."""
    project = app.store.open(given["project"])
    shown = writer.looks(project)
    return {"prompt": writer.request(project, given.get("wish", "")),
            "pictures": [{"input": name, "file": project.relative(path)} for name, path in shown]}


def _saved(done: writer.Accepted) -> Dict[str, Any]:
    return {"revision": done.revision, "summary": redact.text(done.summary),
            "resolved": done.resolved, "duration": round(done.checked.total_duration, 2),
            "scenes": len(done.checked.scenes), "removed": done.removed,
            "warnings": [redact.text(item) for item in done.checked.editorial_warnings()]}


@route("ask", takes(["project"], project=PROJECT, wish=_WISH), changes=True)
def _ask(app, call, given):
    """Ask the user's AI for a plan and save it. One more try when it is refused."""
    project = app.store.open(given["project"])
    name = settings(app)["ai"]
    if name == "off":
        raise ProjectError("no AI is switched on in the Studio", "unavailable")
    activity.stage(0.0, 0.1, "gathering the pictures")
    shown = writer.looks(project, bridge.MAX_PICTURES)
    question = writer.request(project, given.get("wish", ""), [item[0] for item in shown])
    files = [item[1] for item in shown]
    reply = bridge.ask(name, question, files)
    for left in (1, 0):
        try:
            return _saved(writer.accept(project, reply, bridge.LABELS[name]))
        except (ProjectError, PlanError) as exc:
            if not left:
                raise
            reply = bridge.ask(name, writer.again(question, reply, exc.problems), files)
    raise AssertionError("unreachable")


@route("import", takes(["project", "text"], project=PROJECT, text=text(minLength=2)),
       changes=True)
def _import(app, call, given):
    """A plan pasted from a chat window, or the edit-plan.json of another video."""
    project = app.store.open(given["project"])
    return _saved(writer.accept(project, given["text"], "imported", "imported plan"))


# --------------------------------------------------------------------------
# Its other versions: longer, or in another language
# --------------------------------------------------------------------------

@route("family", takes(["project"], project=PROJECT))
def _family(app, call, given):
    return {"family": redact.deep(versions.family(app.store, app.store.open(given["project"])))}


@route("translation", takes(["project", "language"], project=PROJECT, language=LANGUAGE))
def _translation(app, call, given):
    """The question, for the user to paste where their AI is."""
    project = app.store.open(given["project"])
    return {"prompt": translate.SYSTEM + "\n\n" + translate.request(project, given["language"])}


@route("translate", takes(["project", "language"], project=PROJECT, language=LANGUAGE,
                          text=text("An answer pasted from a chat window. The AI of this "
                                    "computer is asked when left out.", minLength=2)),
       changes=True)
def _translate(app, call, given):
    """Make the version in another language. One more try when the AI's words are refused."""
    project, language = app.store.open(given["project"]), given["language"]
    if "text" in given:
        return version_ops.translated(app.store, project, language,
                                      translate.words_of(given["text"]), "imported")
    name = settings(app)["ai"]
    if name == "off":
        raise ProjectError("no AI is switched on in the Studio", "unavailable")
    question = translate.SYSTEM + "\n\n" + translate.request(project, language)
    reply = bridge.ask(name, question)
    try:
        translate.apply(project, language, translate.words_of(reply))
    except ProjectError as exc:
        reply = bridge.ask(name, writer.again(question, reply, exc.problems))
    return version_ops.translated(app.store, project, language, translate.words_of(reply),
                                  bridge.LABELS[name])


# --------------------------------------------------------------------------
# The voice
# --------------------------------------------------------------------------

def _language(project: Optional[Project], plan: Optional[Dict[str, Any]]) -> str:
    return str((plan or {}).get("language") or (project.data.get("language") if project else "")
               or "fr")


@route("voices", takes(["project"], project=PROJECT))
def _voices(app, call, given):
    project = app.store.open(given["project"])
    plan = project.plan()
    language = _language(project, plan)
    engines = []
    for item in voice.available_engines():
        if item["engine"] in neural.CATALOGUE:
            engines.append(dict(item, reason=redact.text(item["reason"] or "") or None, voices=[
                dict(one, spoken=one["locale"][:2]) for one in neural.CATALOGUE[item["engine"]]]))
    return {"language": language, "engines": engines, "default_speed": neural.DEFAULT_SPEED,
            "chosen": (plan or {}).get("voice") or {}}


def _line_to_say(plan: Optional[Dict[str, Any]], language: str) -> str:
    """The start of the plan's own narration: people judge a voice on their words.

    Two words say nothing of a voice: a plan that hardly speaks gets a ready sentence.
    """
    if plan and plan.get("language", "")[:2] == language:
        said = ""
        for item in plan["scenes"]:
            longer = (said + " " + (item.get("voice") or "")).strip()
            if len(longer) > SAMPLE_CHARS:
                break
            said = longer
        if len(said) >= SAMPLE_CHARS // 3:
            return said
    return SAMPLES.get(language, SAMPLES["en"])


@route("voice_sample", takes(["project", "engine", "voice"], project=PROJECT,
                             engine=choice(tuple(neural.CATALOGUE), "Which."), voice=text()))
def _voice_sample(app, call, given):
    """A real sentence by a real voice, at its natural pace: the page plays it faster."""
    project = app.store.open(given["project"])
    entry = neural.entry(given["engine"], given["voice"])
    if not entry:
        raise ProjectError("no voice %r" % given["voice"], "not_found")
    language = entry["locale"][:2]
    line = _line_to_say(project.plan(), language)
    name = "%s-%s-%s" % (given["engine"], slug(given["voice"]), storyboard.short_hash(
        [__version__, line]))
    kept = project.folder / "previews" / "voice" / (name + ".wav")
    if not kept.is_file():
        engine = (neural.PocketEngine if given["engine"] == "pocket" else neural.KyutaiEngine)()
        if not engine.available():
            raise ProjectError(redact.text(engine.why_unavailable()), "unavailable")
        engine.speed = 1.0
        kept.parent.mkdir(parents=True, exist_ok=True)
        room = Path(tempfile.mkdtemp(prefix="democut-voice-"))
        try:
            made = room / "sample.wav"
            failed = engine.synthesize_many(
                [{"id": "sample", "text": line, "wav": made, "voice": given["voice"]}], 0, room,
                language=language)
            if failed:
                raise voice.VoiceUnavailable(failed["sample"])
            shutil.copyfile(str(made), str(kept))
        finally:
            shutil.rmtree(str(room), ignore_errors=True)
    with wave.open(str(kept), "rb") as sound:
        length = sound.getnframes() / float(sound.getframerate())
    return {"file": project.relative(kept), "text": line, "peaks": peaks(kept, 72),
            "duration": round(length, 2)}


@route("script", takes(["project"], project=PROJECT))
def _script(app, call, given):
    """What to read aloud, scene by scene, and how long each line may take."""
    project = app.store.open(given["project"])
    if not project.data["revision"]:
        raise ProjectError("there is no plan yet", "not_found")
    _, checked = project.validate(project.plan())
    lines = []
    for scene in checked.scenes:
        if scene.voice:
            words = len(speech.words_of(scene.voice, checked.language))
            limit = scene.max_duration - scene.tail if scene.max_duration else None
            seconds = words / recorded.READING_WORDS_PER_SECOND
            lines.append({"scene": scene.id, "text": scene.voice, "words": words,
                          "seconds": round(min(seconds, limit) if limit else seconds, 1)})
    return {"lines": lines, "seconds": round(sum(item["seconds"] for item in lines), 1),
            "markdown": recorded.teleprompter(checked)}


# --------------------------------------------------------------------------
# Who the video is for
# --------------------------------------------------------------------------

@route("clients", takes())
def _clients(app, call, given):
    """Every client with their logo in the answer: it belongs to no project."""
    kept = clients.Clients(app.store.root)
    seen = operations.run(app, "list_clients", {}, call).data["clients"]
    for record in seen:
        logo = kept.logo(record["id"])
        record["logo"] = ("data:image/png;base64," + base64.b64encode(
            logo.read_bytes()).decode("ascii")) if logo else None
    return {"clients": seen}


@route("save_client", takes(["name"], client=text(), name=text(), link=maybe(text()),
                            accent=maybe(text()), agreement=text(), mine={"type": "boolean"},
                            logo=maybe(text("A picture, as the data: address a browser makes."))))
def _save_client(app, call, given):
    """The same operation, with the logo's content instead of its path."""
    kept, given = clients.Clients(app.store.root), dict(given)
    if given.get("logo"):
        try:
            given["logo"] = base64.b64decode(given["logo"].partition(",")[2], validate=True)
        except (ValueError, binascii.Error):
            raise ProjectError("logo: expected a PNG, JPG or WebP picture")
    record = kept.save(given, given.get("client"))
    for project in client_ops._users(app, record["id"]):
        app.touched(project.id)
    return {"client": kept.view(record)}


@route("signing", takes())
def _signing(app, call, given):
    """What a new project starts with."""
    return signing.habit(app.store.root)


@route("badge", takes(["language"], language=choice(tuple(signing.BADGE), "")))
def _badge(app, call, given):
    """The README picture itself, for a browser to save."""
    seen = signing.badge(given["language"])
    return {"name": seen["name"], "svg": Path(seen["file"]).read_text(encoding="utf-8")}


# --------------------------------------------------------------------------
# The result
# --------------------------------------------------------------------------

_JOB = text("A render's id.")


@route("outputs", takes(["project"], project=PROJECT))
def _outputs(app, call, given):
    """Every render of a project and what became of it, the oldest first."""
    seen, project = [], app.store.open(given["project"])
    for output in project.data["outputs"]:
        try:
            state = app.jobs.status(output["job"])["state"]
        except ProjectError:        # its folder was thrown away
            continue
        seen.append(dict(output, state=state, aside=project.aside(output)))
    return {"outputs": seen}


@route("result", takes(["project"], project=PROJECT, job=_JOB))
def _result(app, call, given):
    """Everything the last screen shows of a finished render."""
    done = operations.run(app, "get_outputs", {key: given[key] for key in ("project", "job")
                                               if key in given}, call).data
    project = app.store.open(given["project"])
    folder = operations._done(app, given)["folder"]
    plan = EditPlan(json.loads((folder / "edit-plan.json").read_text(encoding="utf-8")),
                    base_dir=str(project.folder / "plan"))
    probe = ffmpeg.probe(folder / "final.mp4")
    size = probe.display_size() or (0, 0)
    # The scenes' own times in the finished video, which the voice decides.
    report = operations._json(folder / "render-report.json")
    return redact.deep({
        "project": project.id, "job": done["job"], "files": done["files"], "qa": done["qa"],
        "rights": done["rights"], "title": plan.project,
        "signature": {"democut": "DemoCut", "neutral": ""}.get(
            plan.end_card["signature"], plan.end_card["name"]),
        "resign": _signs(plan.end_card) != _signs(endcard.parse(
            project.end_card(), [], str(project.folder / "plan"))),
        "duration": round(probe.duration or 0.0, 2), "width": size[0], "height": size[1],
        "bytes": (folder / "final.mp4").stat().st_size, "engine": report.get("engine", ""),
        "cuts": sorted({item["start_time"] for item in report.get("geometry") or []}),
        "folder": redact.paths(done["folder"])})


def _signs(card: Dict[str, Any]) -> Dict[str, Any]:
    """What of an end card is read: the logo's own path says nothing."""
    return dict(card, logo=bool(card["logo"]))


@route("tick", takes(["project", "job", "platform", "step", "done"], project=PROJECT, job=_JOB,
                     platform=publish_ops.PLATFORM, step=text("", maxLength=20),
                     done={"type": "boolean"}))
def _tick(app, call, given):
    """A box of the posting list, as the user left it."""
    app.store.open(given["project"]).tick(given["job"], given["platform"], given["step"],
                                          given["done"])
    return {"done": given["done"]}


def _buffer() -> Dict[str, Any]:
    """Whether there is a key and where, never the key."""
    return {"key": buffer.key_place(), "store": keychain.name() if keychain.possible() else "",
            "page": buffer.KEY_PAGE, "variable": buffer.KEY_ENV}


@route("buffer", takes())
def _buffer_state(app, call, given):
    return _buffer()


@route("keep_buffer_key", takes(["key"], key=text(minLength=8, maxLength=2000)))
def _keep_buffer_key(app, call, given):
    """Tried on Buffer first: a key that opens nothing is not worth keeping."""
    key = given["key"].strip()
    if not keychain.possible():
        raise ProjectError("this computer has nowhere safe to keep a key: set %s instead"
                           % buffer.KEY_ENV)
    if not keychain.SHAPE.match(key):
        raise ProjectError("this does not look like a Buffer key")
    try:
        buffer.Account(key).channels()
        keychain.keep(buffer.ITEM, key)
    except (buffer.BufferProblem, keychain.NoStore) as problem:
        raise ProjectError(str(problem))
    return _buffer()


@route("forget_buffer_key", takes())
def _forget_buffer_key(app, call, given):
    try:
        keychain.forget(buffer.ITEM)
    except keychain.NoStore as problem:
        raise ProjectError(str(problem))
    return _buffer()


@route("confirm_send", takes(
    ["project", "job", "platform", "confirmation"], confirmation=text(pattern="^[0-9a-f]{64}$"),
    again=flag("Send a video that is already there.", False), **buffer_ops.WHAT), changes=True)
def _confirm_send(app, call, given):
    """The user's yes. No operation gives it, so no AI that uses DemoCut can."""
    return {"send": buffer_ops.confirm(app, given)}


@route("reveal", takes(["project"], project=PROJECT, job=_JOB))
def _reveal(app, call, given):
    """Show the folder in the Finder, the Explorer or the file manager."""
    if given.get("job"):
        folder = operations._done(app, given)["folder"]
    else:
        folder = app.store.open(given["project"]).folder
    plat.open_folder(folder)
    return {"folder": redact.paths(str(folder))}

