"""The user's own AI command line, asked one question.

DemoCut has no model and pays for none. Somebody who has Claude Code or Codex
installed already has one, signed in with their own account: when they switch it
on in the Studio, their request goes to that program and its answer comes back.
Nothing here runs unless :mod:`democut.studio_api` was told to by a person.

The model only writes. It starts in an empty folder, without tools, and what it
reads arrives through a file: a README that says "run this" has nothing to run
it with, and no text of a project is ever on a command line.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from democut import activity, ffmpeg
from democut import platform_support as plat

LABELS = {"claude": "Claude Code", "codex": "Codex"}
TIMEOUT = 600
MAX_PICTURES = 8
# On the command line, so plain words only: a Windows .cmd shim reads the rest its way.
ROLE = "You write short vertical video plans. Answer with one JSON object and nothing else."
# Set by the session DemoCut may have been started from. The new one is not part of it.
_OURS = ("CLAUDECODE", "AI_AGENT", "CLAUDE_PID", "CLAUDE_EFFORT")
_OURS_PREFIXES = ("CLAUDE_CODE_SESSION", "CLAUDE_CODE_CHILD", "CLAUDE_CODE_MESSAGING",
                  "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_EXECPATH", "CODEX_SANDBOX")


class BridgeError(RuntimeError):
    """The AI command line is missing, refused or answered nothing useful."""


def find(name: str, os_name: Optional[str] = None) -> Optional[str]:
    if name not in LABELS:
        raise BridgeError("no such AI command line: %s" % name)
    return plat.find_binary(name, "DEMOCUT_%s" % name.upper(), os_name)


def found() -> List[str]:
    return [name for name in LABELS if find(name)]


def command(name: str, program: str, answer: Path, pictures: Sequence[Path]) -> List[str]:
    """What is started. The prompt is not in it: it comes on standard input."""
    if name == "claude":
        return [program, "-p", "--tools", "", "--strict-mcp-config", "--disable-slash-commands",
                "--no-session-persistence", "--system-prompt", ROLE,
                "--input-format", "stream-json", "--output-format", "stream-json", "--verbose"]
    # -i takes every word after it: something else has to come before the final dash.
    shown = [part for path in pictures for part in ("-i", str(path))]
    return ([program, "exec"] + shown
            + ["--sandbox", "read-only", "--skip-git-repo-check", "--ephemeral",
               "--color", "never", "-o", str(answer), "-"])


def spoken(name: str, prompt: str, pictures: Sequence[Path]) -> str:
    """What the program reads on its standard input."""
    if name != "claude":
        return "%s\n\n%s" % (ROLE, prompt)
    content = [{"type": "image", "source": {
        "type": "base64", "media_type": "image/jpeg",
        "data": base64.b64encode(path.read_bytes()).decode("ascii")}} for path in pictures]
    content.append({"type": "text", "text": prompt})
    return json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n"


def environment() -> Dict[str, str]:
    return {key: value for key, value in os.environ.items()
            if key not in _OURS and not key.startswith(_OURS_PREFIXES)}


def _claude_reply(output: str) -> str:
    """The last event says how it went. The others are its progress."""
    for line in reversed(output.splitlines()):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("type") == "result":
            if event.get("is_error"):
                raise BridgeError(str(event.get("result") or event.get("subtype"))[:600])
            return str(event.get("result") or "")
    return ""


def ask(name: str, prompt: str, pictures: Sequence[Path] = ()) -> str:
    """The model's answer. Stops with the call that watches this thread."""
    program = find(name)
    if not program:
        raise BridgeError("%s is not installed on this computer" % LABELS[name])
    pictures = list(pictures)[:MAX_PICTURES]
    room = Path(tempfile.mkdtemp(prefix="democut-ask-"))
    try:
        empty, question, answer = room / "empty", room / "question.txt", room / "answer.txt"
        empty.mkdir()
        plat.write_text(question, spoken(name, prompt, pictures))
        activity.stage(0.1, 0.95, "waiting for %s" % LABELS[name])
        try:
            with question.open("rb") as stream:
                code, output, errors = ffmpeg.run(
                    command(name, program, answer, pictures), cwd=empty, check=False,
                    timeout=TIMEOUT, env=environment(), stdin=stream)
        except subprocess.TimeoutExpired:
            raise BridgeError("%s did not answer in %d minutes" % (LABELS[name], TIMEOUT // 60))
        if name == "claude":
            reply = _claude_reply(output)
        else:
            reply = answer.read_text(encoding="utf-8", errors="replace") \
                if answer.is_file() else ""
        if not reply.strip():
            raise BridgeError("%s gave no answer (code %s): %s" % (
                LABELS[name], code, _last_words(errors or output)))
        return reply
    finally:
        shutil.rmtree(str(room), ignore_errors=True)


def _last_words(text: Any) -> str:
    lines = [line.strip() for line in str(text).splitlines() if line.strip()]
    return " ".join(lines[-3:])[:500] or "it said nothing"
