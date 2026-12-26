"""A whole project made by another AI: the Codex CLI, through DemoCut's MCP server.

    python tools/codex_trial.py --out exports/phase27/codex [--attended] FILE [FILE ...]

Codex gets a settings folder of its own in a temporary place, with a copy of the login that is
removed at the end. `democut connect codex --write` registers the server there, as a user would.
The settings of the person at this computer are only read, and compared before and after. The
shell of Codex is switched off: whatever gets done goes through DemoCut's tools. This uses the
subscription of the login, so nothing but a person runs it: no test does.

``--attended`` leaves the approvals as they are for a user: without anybody to answer them,
it shows what Codex refuses.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]

ASKED = """Avec DemoCut, fais-moi une vidéo verticale d'environ 20 secondes, en français, qui \
montre DemoCut lui-même : on dépose ses captures, on choisit un look, on récupère une vidéo.

Ma matière (ce sont de vraies captures de l'application) :
%s

Ce que je veux :
- crée le projet « DemoCut par Codex », ajoute ces fichiers et regarde-les ;
- pars du brouillon de DemoCut, puis réécris le plan toi-même : une accroche courte, une seule \
promesse, chaque phrase prouvée par ce qu'on voit dans les captures ou écrit dans le README ;
- garde ma remarque dans le projet : « pas de superlatifs, tutoiement » ;
- choisis le look qui va le mieux au sujet, en regardant au moins deux aperçus ;
- monte un brouillon, regarde ses images, corrige ce qui ne va pas, puis monte la version finale ;
- lis le contrôle qualité et donne-moi le chemin du MP4, ce que tu as corrigé, et ce qui reste à \
vérifier par un humain.

N'utilise que les outils de DemoCut. Ne publie rien."""


def settings(folder: Path, attended: bool, room: Path) -> Dict[str, str]:
    """A CODEX_HOME that knows DemoCut and nothing else of this computer."""
    login = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "auth.json"
    if not login.is_file():
        raise SystemExit("Codex has no login here: run `codex login` first")
    shutil.copyfile(str(login), str(folder / "auth.json"))
    (folder / "auth.json").chmod(0o600)
    env = dict(os.environ, CODEX_HOME=str(folder), DEMOCUT_PROJECTS=str(room))
    done = subprocess.run([sys.executable, "-m", "democut", "connect", "codex", "--write",
                           "--yes"], cwd=str(ROOT), env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")
    print(done.stdout)
    if done.returncode:
        raise SystemExit("connect codex failed")
    if not attended:
        config = folder / "config.toml"
        text = config.read_text(encoding="utf-8")
        line = "[mcp_servers.democut]\n"
        assert text.count(line) == 1
        config.write_text(text.replace(line, line + 'default_tools_approval_mode = "approve"\n'),
                          encoding="utf-8")
    return env


def mark(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "absent"


def short(value: Any, most: int = 160) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    text = " ".join(text.replace(str(ROOT), "<democut>").replace(str(Path.home()), "~").split())
    return text if len(text) <= most else text[:most - 1] + "…"


def told(result: Any) -> str:
    """The words of a tool's answer; its pictures are only counted."""
    blocks = (result or {}).get("content") or []
    words = " ".join(block.get("text", "") for block in blocks if block.get("type") == "text")
    seen = sum(block.get("type") == "image" for block in blocks)
    return short(words) + (" [+%d pictures]" % seen if seen else "")


def summary(events: List[Dict[str, Any]], facts: List[str]) -> str:
    """The conversation as a table: who asked what, and what DemoCut answered."""
    lines = ["# A project made by the Codex CLI", ""] + ["- " + fact for fact in facts]
    lines += ["", "## What it did", "", "| # | Tool | Asked | Answered |", "|---|---|---|---|"]
    count, said = 0, []
    for event in events:
        item = event.get("item") or {}
        if event.get("type") != "item.completed":
            continue
        if item.get("type") == "mcp_tool_call":
            count += 1
            answer = "**refused by Codex**: " + short(item["error"].get("message", "")) if (
                item.get("error")) else told(item.get("result"))
            if item.get("status") == "failed" and not item.get("error"):
                answer = "**error**: " + answer
            lines.append("| %d | `%s` | %s | %s |" % (
                count, item.get("tool"), short(item.get("arguments")).replace("|", "\\|"),
                answer.replace("|", "\\|")))
        elif item.get("type") == "agent_message":
            said.append(item.get("text", ""))
            lines.append("| | *says* | %s | |" % short(said[-1], 260).replace("|", "\\|"))
        elif item.get("type") not in ("reasoning", "todo_list", "tool_call"):
            lines.append("| | *%s* | %s | |" % (item.get("type"), short(
                item.get("command") or item.get("message") or "").replace("|", "\\|")))
    last = said[-1].replace(str(ROOT), "<democut>").replace(str(Path.home()), "~") if said else "-"
    return "\n".join(lines + ["", "## Its last words", "", last, ""])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--attended", action="store_true")
    parser.add_argument("--effort", default="medium")
    given = parser.parse_args()
    codex = shutil.which("codex")
    if not codex:
        raise SystemExit("codex is not on PATH")
    files = [path.resolve() for path in given.files]
    missing = [str(path) for path in files if not path.is_file()]
    if missing:
        raise SystemExit("not found: " + ", ".join(missing))
    given.out.mkdir(parents=True, exist_ok=True)
    out = given.out.resolve()
    room = out / "projects"
    shutil.rmtree(str(room), ignore_errors=True)
    room.mkdir()
    asked = ASKED % "\n".join("- " + str(path) for path in files)
    real = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    before = [mark(real / name) for name in ("config.toml", "auth.json")]
    home = Path(tempfile.mkdtemp(prefix="democut-codex-"))
    empty = Path(tempfile.mkdtemp(prefix="democut-codex-desk-"))
    events = []     # type: List[Dict[str, Any]]
    started = time.monotonic()
    try:
        env = settings(home, given.attended, room)
        version = subprocess.run([str(codex), "--version"], env=env, stdout=subprocess.PIPE,
                                 encoding="utf-8").stdout.strip()
        with open(str(out / "events.jsonl"), "w", encoding="utf-8") as kept, \
                open(str(out / "stderr.txt"), "w", encoding="utf-8") as noise:
            talk = subprocess.Popen(
                [str(codex), "exec", "--json", "--ephemeral", "--skip-git-repo-check",
                 "--sandbox", "read-only", "--disable", "shell_tool",
                 "--disable", "image_generation", "--web-search", "disabled",
                 "--effort", given.effort, "-C", str(empty), "-"],
                env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=noise,
                encoding="utf-8")
            talk.stdin.write(asked)
            talk.stdin.close()
            for line in talk.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                event["after"] = round(time.monotonic() - started, 1)
                # A picture is a megabyte of letters: its place is enough.
                for block in (((event.get("item") or {}).get("result") or {}).get("content")
                              or []):
                    if block.get("type") == "image":
                        block["data"] = "(%d letters)" % len(block.get("data", ""))
                events.append(event)
                kept.write(json.dumps(event, ensure_ascii=False) + "\n")
                kept.flush()
                item = event.get("item") or {}
                if event.get("type") == "item.completed":
                    print("%6.0f s  %s" % (event["after"], short(
                        item.get("tool") or item.get("text") or item.get("type"), 110)),
                        flush=True)
            code = talk.wait()
    finally:
        shutil.rmtree(str(home), ignore_errors=True)
        shutil.rmtree(str(empty), ignore_errors=True)
    after = [mark(real / name) for name in ("config.toml", "auth.json")]
    calls = [event["item"] for event in events if event.get("type") == "item.completed"
             and (event.get("item") or {}).get("type") == "mcp_tool_call"]
    usage = [event["usage"] for event in events if event.get("usage")]
    facts = [
        "%s, `codex exec`, in %.0f s, exit code %d" % (version, time.monotonic() - started, code),
        "a temporary CODEX_HOME, removed at the end; the real settings and login are %s" % (
            "unchanged" if before == after else "**CHANGED**"),
        "registered by `democut connect codex --write`%s; shell and web search of Codex off" % (
            "" if given.attended else ", tools approved ahead (`default_tools_approval_mode`)"),
        "%d calls to DemoCut: %d refused by Codex, %d answered with an error" % (
            len(calls), sum(bool(call.get("error")) for call in calls),
            sum(call.get("status") == "failed" and not call.get("error") for call in calls)),
        "tokens: %s" % (short(usage[-1]) if usage else "not told"),
        "material: " + ", ".join(path.name for path in files)]
    (out / "TRANSCRIPT.md").write_text(
        summary(events, facts) + "\n## What it was asked\n\n" + asked.replace(
            str(ROOT), "<democut>") + "\n", encoding="utf-8")
    print("\n".join(facts))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
