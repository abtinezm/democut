#!/usr/bin/env python3
"""Makes the video in which DemoCut presents itself, with DemoCut, over MCP.

    python tools/record_studio.py         films the Studio (needed once)
    python tools/meta_demo.py --ask       Claude Code starts the project, then the rest
    python tools/meta_demo.py --again     the project Claude started, refined and rendered again
    python tools/meta_demo.py             without Claude: its first calls are made by this file

``--ask`` runs the user's own ``claude -p`` with DemoCut as its only MCP server and gives
it :data:`ASKED`. What it called is kept as plain text in ``demo/mcp-session.txt``, and the
card of the video is an excerpt of that text, set in type: nothing imitates an application.

Then the plan is refined, rendered and checked through the same MCP server. The moments of
the recording are found by the marks ``record_studio.py`` left, so a new take needs no new
timecodes. Written at the end:

    demo/edit-plan.json                the plan, with paths instead of the project's inputs
    out/final.mp4, cover.png, post.md  and the other deliverables
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

RUSH = ROOT / "rushes" / "studio-session.mp4"
DEMO = ROOT / "demo"
SAID = DEMO / "mcp-session.txt"
CARD = DEMO / "assets" / "mcp-session.png"
ROOM = ROOT / "out" / "meta-demo"
OUT = ROOT / "out"
# The render's report goes with the video: `democut qa` reads it beside the file it judges.
DELIVERABLES = ("final.mp4", "cover.png", "captions.srt", "edit-plan.json", "post.md", "post.json",
                "contact-sheet.jpg", "qa.json", "render-report.json")
PROJECT = "meta-demo"
MODEL = "sonnet"
STYLE = {"look": "salle-de-montage", "accent": "volt", "base": "ink"}
REMARKS = ("ouvre sur la vidéo finie", "montre le changement de style", "finis par lien en bio")
ASKED = """Crée un projet DemoCut « %s » avec mon enregistrement %s.
Note mes remarques : « %s », « %s », « %s ».
Style : salle de montage, volt sur encre. Puis fais un premier plan, et dis-moi en deux phrases ce qu'il contient.
"""
COMMAND = "claude -p --model %s --mcp-config mcp.json" % MODEL


class Server:
    """DemoCut's MCP server, spoken to over its standard input and output."""

    def __init__(self, projects: Path):
        self.process = subprocess.Popen(
            [sys.executable, "-m", "democut", "mcp", "--projects", str(projects)], cwd=str(ROOT),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8")
        self.count = 0
        self.ask("initialize", protocolVersion="2025-06-18", capabilities={},
                 clientInfo={"name": "meta-demo", "version": "1"})
        self._write({"method": "notifications/initialized"})

    def _write(self, message: Dict[str, Any]) -> None:
        self.process.stdin.write(json.dumps(dict(message, jsonrpc="2.0")) + "\n")
        self.process.stdin.flush()

    def ask(self, method: str, **params: Any) -> Dict[str, Any]:
        self.count += 1
        self._write({"id": self.count, "method": method, "params": params})
        while True:
            line = self.process.stdout.readline()
            if not line:
                raise SystemExit("the MCP server stopped")
            answer = json.loads(line)
            if answer.get("id") == self.count:
                if "error" in answer:
                    raise SystemExit("%s: %s" % (method, answer["error"]["message"]))
                return answer["result"]

    def call(self, tool: str, **arguments: Any) -> Dict[str, Any]:
        print("mcp  " + tool, flush=True)
        result = self.ask("tools/call", name=tool, arguments=arguments)
        text = "\n".join(part["text"] for part in result["content"] if part["type"] == "text")
        if result.get("isError"):
            raise SystemExit("%s: %s" % (tool, text))
        return result.get("structuredContent") or json.loads(text)

    def close(self) -> None:
        self.process.stdin.close()
        self.process.wait(30)


# -- Claude Code, for real -------------------------------------------------------------------

def ask_claude(projects: Path, rush: Path) -> str:
    claude = shutil.which("claude")
    if claude is None:
        raise SystemExit("Claude Code is not on PATH: run without --ask")
    config = ROOM / "mcp.json"
    config.write_text(json.dumps({"mcpServers": {"democut": {
        "command": sys.executable, "args": ["-m", "democut", "mcp", "--projects", str(projects)],
        "env": dict({"PYTHONPATH": str(ROOT)},
                    **{name: value for name, value in os.environ.items() if name.startswith("DEMOCUT_")})}}}),
        encoding="utf-8")
    asked = ASKED % ((PROJECT, rush.name) + REMARKS)
    empty = ROOM / "claude"
    empty.mkdir(exist_ok=True)
    done = subprocess.run(
        [claude, "-p", "--model", MODEL, "--strict-mcp-config", "--mcp-config", str(config),
         "--allowedTools", "mcp__democut", "--tools", "", "--no-session-persistence",
         "--output-format", "stream-json", "--verbose"],
        input=asked.replace(rush.name, str(rush)), cwd=str(empty), stdout=subprocess.PIPE,
        encoding="utf-8", check=True)
    (ROOM / "claude.jsonl").write_text(done.stdout, encoding="utf-8")
    return transcript(asked, [json.loads(line) for line in done.stdout.splitlines() if line.strip()])


def transcript(asked: str, events: List[Dict[str, Any]]) -> str:
    """What was asked, called and answered, one line each. Folders are left out, and a
    plan is told by its number of scenes."""
    lines = ["$ " + COMMAND, ""] + ["> " + line for line in asked.strip().splitlines()] + [""]
    names = {}      # type: Dict[str, str]
    for event in events:
        content = event.get("message", {}).get("content")
        for part in content if isinstance(content, list) else []:
            if part["type"] == "text" and event["type"] == "assistant":
                lines += ["", part["text"].strip(), ""]
            elif part["type"] == "tool_use":
                names[part["id"]] = part["name"].split("__")[-1]
                lines.append("%-15s %s" % (names[part["id"]], _told(part["input"])))
            elif part["type"] == "tool_result":
                lines.append("   %s: %s" % (names[part["tool_use_id"]], _answered(part["content"])))
    return re.sub("\n{3,}", "\n\n", "\n".join(lines)).strip() + "\n"


def _told(given: Dict[str, Any]) -> str:
    told = []
    for name, value in given.items():
        if name == "project" and len(given) > 1:
            continue
        if name == "plan":
            value = "%d scenes" % len(value["scenes"])
        elif name == "paths":
            value = " ".join(Path(path).name for path in value)
        elif isinstance(value, dict):
            value = " ".join(str(item) for item in value.values())
        elif isinstance(value, list):
            value = " ".join(str(item) for item in value)
        told.append(str(value))
    return " | ".join(told)


def _answered(content: Any) -> str:
    text = content if isinstance(content, str) else "".join(part.get("text", "") for part in content)
    try:
        given = json.loads(text)
    except ValueError:
        return text.splitlines()[0][:120] if text else ""
    told = []
    for item in given.get("added", []):
        media = item.get("media") or {}
        told.append("%s, %sx%s, %s s" % (item["name"], media.get("width"), media.get("height"),
                                         media.get("duration")))
    if "comment" in given:
        told.append("comment %s kept" % given["comment"]["id"])
    if given.get("revision"):
        told.append("version %d of the plan" % given["revision"])
    if "duration" in given:
        told.append("%s s" % given["duration"])
    return ", ".join(told) or "done"


# -- the card --------------------------------------------------------------------------------

def excerpt(said: str) -> List[List[str]]:
    """The calls that made the project, as [name, what was given], in the order they came.

    An ellipsis stands for what is left out: the calls that only read, and the plans that
    another one replaced. Of the plan itself, only its size is told."""
    calls = []
    for line in said.splitlines():
        name, _, given = line.partition(" ")
        if "_" in name and name.replace("_", "").isalpha() and name.islower():
            calls.append([name, given.strip().split(" | ")[-1 if name == "set_plan" else 0]])
    last = max([index for index, call in enumerate(calls) if call[0] == "set_plan"], default=-1)
    kept = []       # type: List[List[str]]
    for index, call in enumerate(calls):
        if call[0].startswith(("get_", "inspect_")) or (call[0] == "set_plan" and index != last):
            call = ["[...]", ""]
        if not kept or call != kept[-1] or call[1]:
            kept.append(call)
    return kept


def draw_card(said: str, target: Path) -> None:
    from chrome import Chrome
    fonts = (ROOT / "democut" / "assets" / "fonts").as_uri()
    rows = "".join("<dt>%s</dt><dd>%s</dd>" % (html.escape(name), html.escape(given))
                   for name, given in excerpt(said))
    asked = html.escape(next(line for line in said.splitlines() if line.startswith("> ")))
    page_file = ROOM / "card.html"
    page_file.write_text("""<!doctype html><meta charset="utf-8"><style>
@font-face { font-family: Mono; src: url(%(fonts)s/JetBrainsMono-Regular.ttf); }
@font-face { font-family: Mono; font-weight: 700; src: url(%(fonts)s/JetBrainsMono-Bold.ttf); }
body { margin: 0; background: #0D0D0F; color: #F2EFE6; font: 36px/1.3 Mono; }
main { box-sizing: border-box; width: 1000px; height: 1380px; padding: 150px 44px 48px; display: flex;
  flex-direction: column; gap: 38px; }
p { margin: 0; } .command { color: #C8FF2E; font-weight: 700; }
dl { margin: 0; display: grid; grid-template-columns: 330px 1fr; row-gap: 18px; }
dt { color: #C8FF2E; font-weight: 700; } dd { margin: 0; }
</style><main><p class="command">$ %(command)s</p><p>%(asked)s</p><dl>%(rows)s</dl></main>"""
                         % {"fonts": fonts, "command": html.escape(COMMAND), "asked": asked, "rows": rows},
                         encoding="utf-8")
    target.parent.mkdir(parents=True, exist_ok=True)
    with Chrome(1000, 1380) as page:
        page.go(page_file.as_uri())
        page.run("document.fonts.ready.then(() => true)")
        page.shot(target)


# -- the plan --------------------------------------------------------------------------------

def _clock(seconds: float) -> str:
    seconds = max(0.0, seconds)
    return "%02d:%02d:%06.3f" % (seconds // 3600, seconds % 3600 // 60, seconds % 60)


def refined(marks: Dict[str, Any], rush: str, card: str) -> Dict[str, Any]:
    """The whole plan. Every moment is told from a mark of the recording."""
    at = {name: mark["at"] for name, mark in marks.items()}

    def shot(name: str, start: float, end: float, area: List[int], shows: str, **rest: Any) -> Dict[str, Any]:
        return dict({"id": name, "type": "capture", "source": rush, "in": _clock(start), "out": _clock(end),
                     "zoom": dict(zip("xywh", area)),
                     "evidence": "studio-session.mp4 %s-%s, %s" % (_clock(start), _clock(end), shows)}, **rest)

    return {
        "version": 1, "project": PROJECT, "language": "fr", "preset": "democut", "style": dict(STYLE),
        "source_label": "RIEN N'EST SIMULÉ",
        "voice": {"name": "javert", "rate": 185, "engine": "auto"},
        "post": {
            "captions": [
                "Cette vidéo s'est montée toute seule : Claude a démarré le projet, DemoCut a monté, et tout ce que tu vois est le vrai Studio. (Voix de synthèse.)",
                "Un fichier lâché, une remarque, une couleur, un rendu. DemoCut filmé par DemoCut, puis monté par DemoCut.",
                "Tu laisserais ton IA monter ta démo ? Ici elle a noté les remarques, réglé le style et lancé un premier plan, sans quitter la conversation.",
            ],
            "hashtags": ["#dev", "#claudecode", "#montagevideo", "#opensource", "#democut"],
            "pinned_comment": "Tu veux voir ton outil passer dedans ? Écris son nom ici. Le lien est en bio.",
        },
        "scenes": [
            shot("hook", at["done"] + 3.9, at["done"] + 6.2, [20, 194, 424, 589], "the finished video playing in the Studio",
                 headline="Cette vidéo s'est montée toute *seule*", voice="Moi, je n'ai rien monté.",
                 min_duration=1.6, max_duration=1.95, tail=0.1),
            {"id": "claude", "type": "artifact", "source": card, "voice": "J'ai demandé à Claude. Il a noté mes remarques, réglé le style, et lancé un premier plan.",
             "sticker": [{"text": "VRAI ÉCHANGE", "at": 0.9, "for": 4.2, "slot": "bottom-right"}],
             "evidence": "demo/mcp-session.txt, the calls of a real claude -p run on this project"},
            shot("studio", at["drop"] - 1.0, at["drop"], [50, 76, 548, 761], "the Studio before anything is dropped",
                 voice="Le Studio, c'est pareil."),
            shot("depot", at["dropped"] + 0.1, at["dropped"] + 1.6, [184, 4, 560, 778],
                 "the file that was dropped, read by the Studio", voice="Tu lâches un fichier."),
            shot("montage", at["proposed"] + 1.4, at["proposed"] + 3.2, [16, 145, 470, 653],
                 "the first version, scene by scene", voice="Il propose un montage."),
            shot("remarque", at["commented"] - 2.9, at["commented"] + 0.6, [190, 248, 400, 556],
                 "a comment typed on a scene", voice="Tu laisses une remarque, comme à un monteur.",
                 emoji=[{"name": "eyes", "at": 1.7}]),
            shot("couleur", at["clicked-accentflash"] - 0.7, at["clicked-accentflash"] + 0.9, [8, 44, 392, 545],
                 "the accent goes from volt to flash", voice="Tu changes la couleur."),
            shot("apercu", at["accentflash"] - 0.6, at["accentflash"] + 1.0, [732, 264, 388, 539],
                 "the preview once drawn again", voice="Toute la vidéo se redessine."),
            shot("papier", at["basepaper"] - 0.4, at["basepaper"] + 0.75, [732, 264, 388, 539],
                 "the preview on paper instead of ink", voice="Pareil pour le fond."),
            shot("rendu", at["done"] - 5.4, at["done"] - 1.0, [588, 58, 606, 842], "the progress of the render",
                 voice="Tu lances le rendu, et chaque image se dessine sur ta machine."),
            shot("ouverture", at["done"] - 0.1, at["done"] + 3.4, [12, 88, 440, 611], "the finished video opens",
                 voice="Et voilà. La vidéo s'ouvre, déjà montée.", emoji=[{"name": "clap", "at": 1.6}]),
            {"id": "cta", "type": "cta", "title": "Ta démo, sans *montage*", "subtitle": "python -m democut studio",
             "voice": "À toi. Le lien est en bio.", "min_duration": 3.0, "evidence": "framing, no factual claim"},
        ],
    }


def make(server: Server, plan_only: bool) -> int:
    marks = json.loads(RUSH.with_suffix(".json").read_text(encoding="utf-8"))["marks"]
    card = server.call("add_inputs", project=PROJECT, paths=[str(CARD)])["added"][0]["id"]
    remarks = [item["id"] for item in server.call("get_project", project=PROJECT)["comments"]]
    saved = server.call("set_plan", project=PROJECT, plan=refined(marks, RUSH.stem, card), resolves=remarks,
                        summary="accroche, échange avec Claude, style, rendu, ouverture, lien en bio")
    print("%.1f s  %s" % (saved["duration"], "\n".join(saved["notes"] + saved["warnings"])))
    (DEMO / "edit-plan.json").write_text(
        json.dumps(refined(marks, "../rushes/" + RUSH.name, "assets/" + CARD.name), ensure_ascii=False, indent=2)
        + "\n", encoding="utf-8")
    if plan_only:
        return 0
    job = server.call("render", project=PROJECT, quality="final", voice_engine="pocket", wait=True)
    judged = server.call("qa", project=PROJECT, job=job["job"]["job"])
    made = ROOM / "projects" / PROJECT / "outputs" / job["job"]["job"].split(".")[-1]
    for item in made.iterdir():
        if item.name in DELIVERABLES:
            shutil.copyfile(str(item), str(OUT / item.name))
    print("quality: " + judged["status"])
    for check in judged["checks"]:
        if check["status"] != "pass":
            print("  %s: %s" % (check["name"], check["detail"]))
    print(OUT / "final.mp4")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ask", action="store_true", help="have Claude Code start the project")
    parser.add_argument("--again", action="store_true", help="keep the project of the last run")
    parser.add_argument("--plan-only", action="store_true", help="stop before the render")
    options = parser.parse_args()
    if not RUSH.with_suffix(".json").is_file():
        raise SystemExit("no recording yet: python tools/record_studio.py")
    # Told now rather than after a conversation: a recording from before this plan lacks its moments.
    refined(json.loads(RUSH.with_suffix(".json").read_text(encoding="utf-8"))["marks"], RUSH.stem, CARD.stem)
    projects = ROOM / "projects"
    if options.again and not (projects / PROJECT).is_dir():
        raise SystemExit("no project to take up again: run with --ask first")
    if not options.again:
        shutil.rmtree(str(ROOM), ignore_errors=True)
        projects.mkdir(parents=True)
    if options.ask:
        SAID.write_text(ask_claude(projects, RUSH), encoding="utf-8")
    draw_card(SAID.read_text(encoding="utf-8"), CARD)
    server = Server(projects)
    try:
        if not (options.ask or options.again):
            server.call("create_project", name=PROJECT)
            server.call("add_inputs", project=PROJECT, paths=[str(RUSH)])
            for remark in REMARKS:
                server.call("add_comment", project=PROJECT, text=remark)
            server.call("set_style", project=PROJECT, style=STYLE)
            server.call("draft_plan", project=PROJECT)
        return make(server, options.plan_only)
    finally:
        server.close()


if __name__ == "__main__":
    sys.exit(main())
