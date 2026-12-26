"""``python -m democut connect <client>``: plug DemoCut into an AI application.

Every client keeps its list of MCP servers in its own file, in its own words.
This prints the few lines it wants or, with ``--write``, adds them. Such a file
belongs to the user and holds their other servers, sometimes with comments and
keys. So ours goes in as text, nothing else moves, the result is read back and
compared before it is kept, and the previous version stays next to it.
"""

from __future__ import annotations

import copy
import datetime
import difflib
import json
import os
import re
import shutil
import sys
import tempfile
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, NamedTuple, Optional, Sequence, Tuple

from democut import ffmpeg, node, redact
from democut import platform_support as plat
from democut.project import ROOT_ENV

NAME = "democut"
URL = "http://127.0.0.1:4777/mcp"
HERE = Path(__file__).resolve().parent.parent


class ConnectError(RuntimeError):
    pass


class Client(NamedTuple):
    label: str
    section: str                                # where servers are listed
    places: Callable[["Machine"], List[Path]]   # its files, the likeliest first
    remote: Optional[str]                       # the key of an address; None: no HTTP
    after: str                                  # what to do then
    typed: bool = False                         # it wants "type": "stdio" / "http"
    folder: Optional[str] = None                # the same, for one project only


class Machine(object):
    """Where things are for this user. Tests describe other systems with it."""

    def __init__(self, os_name: Optional[str] = None, home=None,
                 env: Optional[Mapping[str, str]] = None):
        self.env = os.environ if env is None else env
        self.windows = plat.is_windows(os_name)
        self.mac = (os_name or plat.current_os()) == plat.MACOS
        self.home = Path(home) if home else Path.home()

    def _known(self, name: str, *fallback: str) -> Path:
        given = self.env.get(name)
        return Path(given) if given else self.home.joinpath(*fallback)

    @property
    def roaming(self) -> Path:
        return self._known("APPDATA", "AppData", "Roaming")

    @property
    def local(self) -> Path:
        return self._known("LOCALAPPDATA", "AppData", "Local")

    @property
    def config(self) -> Path:
        return self._known("XDG_CONFIG_HOME", ".config")

    @property
    def application(self) -> Path:
        """Where a desktop application keeps its settings."""
        if self.windows:
            return self.roaming
        return self.home / "Library" / "Application Support" if self.mac else self.config


def _claude_desktop(machine: Machine) -> List[Path]:
    file = "claude_desktop_config.json"
    found = []
    if machine.windows:
        # Installed from the Store, it reads a copy of its own, and not %APPDATA%.
        found = sorted(machine.local.glob("Claude-Data/[Cc]laude_*"))
        found += sorted(machine.local.glob("Packages/Claude_*/LocalCache/Roaming/Claude"))
    return [folder / file for folder in found + [machine.application / "Claude"]]


def _claude_code(machine: Machine) -> List[Path]:
    return [machine._known("CLAUDE_CONFIG_DIR") / ".claude.json"]


def _windsurf(machine: Machine) -> List[Path]:
    # Windsurf became Devin Desktop. Which file is read depends on the version.
    newer = machine.roaming if machine.windows else machine.home / ".config"
    return [machine.home / ".codeium" / "windsurf" / "mcp_config.json",
            newer / "devin" / "mcp_config.json"]


CLIENTS = {
    "claude-desktop": Client(
        "Claude Desktop", "mcpServers", _claude_desktop, None,
        "Quit Claude Desktop completely and open it again."),
    "claude-code": Client(
        "Claude Code", "mcpServers", _claude_code, "url",
        "Start a new session; /mcp shows the connection.", True, ".mcp.json"),
    "cursor": Client(
        "Cursor", "mcpServers", lambda at: [at.home / ".cursor" / "mcp.json"], "url",
        "Settings > MCP shows democut; switch it on if it is off.", False, ".cursor/mcp.json"),
    "vscode": Client(
        "VS Code (Copilot)", "servers",
        lambda at: [at.application / "Code" / "User" / "mcp.json"], "url",
        "Run `MCP: List Servers`, start democut, and use the chat in Agent mode.", True,
        ".vscode/mcp.json"),
    "windsurf": Client(
        "Windsurf (Devin Desktop)", "mcpServers", _windsurf, "serverUrl",
        "Refresh the MCP servers in Cascade, or restart."),
    "codex": Client(
        "Codex CLI and the ChatGPT desktop app", "mcp_servers",
        lambda at: [at._known("CODEX_HOME", ".codex") / "config.toml"], "url",
        "Start a new session; /mcp lists the servers. `codex exec` has nobody to ask, so it "
        "refuses every tool that changes something: to allow DemoCut there, add "
        'default_tools_approval_mode = "approve" under [mcp_servers.democut].',
        False, ".codex/config.toml"),
    "zed": Client(
        "Zed", "context_servers",
        lambda at: [(at.roaming / "Zed" if at.windows else
                     (at.home / ".config" if at.mac else at.config) / "zed") / "settings.json"],
        "url", "The agent panel's settings show democut with a green dot."),
    "lmstudio": Client(
        "LM Studio", "mcpServers", lambda at: [at.home / ".lmstudio" / "mcp.json"], "url",
        "Enable mcp/democut in the Program tab. Use a model that can call tools."),
    "generic": Client(
        "Any other MCP client", "mcpServers", lambda at: [], "url",
        "Most clients read this form. Look for its file in the client's documentation."),
}


# --------------------------------------------------------------------------
# What to add
# --------------------------------------------------------------------------

def _environment() -> Dict[str, str]:
    """What the server needs to be told: an application has not the terminal's PATH."""
    told = {"PYTHONPATH": str(HERE)}
    if os.environ.get(ROOT_ENV):
        told[ROOT_ENV] = str(Path(os.environ[ROOT_ENV]).expanduser().resolve())
    for stem, name, find in (("ffmpeg", "DEMOCUT_FFMPEG", ffmpeg.find_ffmpeg),
                             ("node", "DEMOCUT_NODE", node.find_node),
                             ("npx", "DEMOCUT_NPX", node.find_npx)):
        found = find()
        if found and (os.environ.get(name) or found not in plat.candidate_paths(stem)):
            told[name] = str(Path(found).absolute())
    return told


def entry(client: Client, token: Optional[str] = None, url: str = URL) -> Dict[str, Any]:
    """Our lines, as the client wants them. With a ``token``, over HTTP."""
    if token:
        if not client.remote:
            raise ConnectError("%s does not take a local address in its file: leave --http out"
                               % client.label)
        header = {"Authorization": "Bearer " + token}
        made = {client.remote: url,
                "http_headers" if client.section == "mcp_servers" else "headers": header
                }   # type: Dict[str, Any]
        return dict({"type": "http"}, **made) if client.typed else made
    made = {"command": sys.executable, "args": ["-m", "democut", "mcp"], "env": _environment()}
    if client.section == "mcp_servers":
        # Drawing a board may take longer than the minute Codex allows by default.
        made.update(startup_timeout_sec=30, tool_timeout_sec=300)
    return dict({"type": "stdio"}, **made) if client.typed else made


def snippet(client: Client, added: Dict[str, Any]) -> str:
    if client.section == "mcp_servers":
        return _toml(added)
    return json.dumps({client.section: {NAME: added}}, indent=2, ensure_ascii=False) + "\n"


# --------------------------------------------------------------------------
# JSON files, comments and trailing commas included
# --------------------------------------------------------------------------

class _Json(object):
    """A reader that remembers where every object and value stands in the text."""

    _SPACE = re.compile(r"(?:\s+|//[^\n]*|/\*.*?\*/)*", re.S)
    _STRING = re.compile(r'"(?:[^"\\\n]|\\.)*"')
    _PLAIN = re.compile(r"[^\s,\]}/\"]+")

    def __init__(self, text: str):
        self.text = text
        self.spans = {}     # type: Dict[Tuple[str, ...], Tuple[int, int]]
        at = self._skip(0)
        if at == len(text):
            raise ConnectError("the file is empty")
        self.value, at = self._read(at, ())
        if self._skip(at) != len(text):
            raise self._wrong(at)

    def _wrong(self, at: int) -> ConnectError:
        return ConnectError("line %d is not valid JSON" % (self.text.count("\n", 0, at) + 1))

    def _skip(self, at: int) -> int:
        return self._SPACE.match(self.text, at).end()

    def _read(self, at: int, path: Tuple[str, ...]) -> Tuple[Any, int]:
        start = at
        first = self.text[at:at + 1]
        if first == "{" or first == "[":
            value, at = self._group(at, path, first == "{")
        else:
            found = (self._STRING if first == '"' else self._PLAIN).match(self.text, at)
            if not found:
                raise self._wrong(at)
            try:
                value = json.loads(found.group())
            except ValueError:
                raise self._wrong(at)
            at = found.end()
        self.spans[path] = (start, at)
        return value, at

    def _group(self, at: int, path: Tuple[str, ...], keyed: bool) -> Tuple[Any, int]:
        value = {} if keyed else []     # type: Any
        close = "}" if keyed else "]"
        at = self._skip(at + 1)
        while self.text[at:at + 1] != close:
            if keyed:
                found = self._STRING.match(self.text, at)
                if not found:
                    raise self._wrong(at)
                key = json.loads(found.group())
                at = self._skip(found.end())
                if self.text[at:at + 1] != ":":
                    raise self._wrong(at)
                value[key], at = self._read(self._skip(at + 1), path + (key,))
            else:
                item, at = self._read(at, path + (str(len(value)),))
                value.append(item)
            at = self._skip(at)
            if self.text[at:at + 1] == ",":
                at = self._skip(at + 1)
            elif self.text[at:at + 1] != close:
                raise self._wrong(at)
        return value, at + 1


def _json_with(text: str, section: str, added: Dict[str, Any]) -> str:
    """``text`` with our entry in ``section``, and not another character moved."""
    if not text.strip():
        return json.dumps({section: {NAME: added}}, indent=2, ensure_ascii=False) + "\n"
    read = _Json(text)
    if not isinstance(read.value, dict) or not isinstance(read.value.get(section, {}), dict):
        raise ConnectError("the file does not have the expected form")
    found = re.search(r"\n([ \t]+)\S", text)
    unit = found.group(1) if found else "  "

    def written(value: Any, depth: int) -> str:
        return json.dumps(value, indent=unit, ensure_ascii=False).replace("\n", "\n" + unit * depth)

    def first(path: Tuple[str, ...], key: str, value: Any) -> str:
        """As the first member, so that no line of somebody else needs a comma."""
        start, end = read.spans[path]
        depth = len(path) + 1
        filled = bool(_lookup(read.value, path))
        rest = text[start + 1:]
        if not filled and not text[start + 1:end - 1].strip():
            rest = "\n" + unit * len(path) + text[end - 1:]
        elif filled and not re.match(r"[ \t]*(?://[^\n]*|/\*.*?\*/)?[ \t]*\r?\n", rest):
            rest = "\n" + unit * depth + rest.lstrip(" \t")
        return "%s\n%s%s: %s%s%s" % (text[:start + 1], unit * depth, json.dumps(key),
                                     written(value, depth), "," if filled else "", rest)

    if NAME in read.value.get(section, {}):
        if read.value[section][NAME] == added:
            return text
        start, end = read.spans[(section, NAME)]
        made = text[:start] + written(added, 2) + text[end:]
    elif section in read.value:
        made = first((section,), NAME, added)
    else:
        made = first((), section, {NAME: added})
    wanted = copy.deepcopy(read.value)
    wanted.setdefault(section, {})[NAME] = added
    if _Json(made).value != wanted:
        raise ConnectError("the file is written in a way that cannot be edited safely")
    return made


def _lookup(value: Any, path: Sequence[str]) -> Any:
    for key in path:
        value = value[key]
    return value


# --------------------------------------------------------------------------
# The TOML file of Codex
# --------------------------------------------------------------------------

def _toml_value(value: Any) -> str:
    if isinstance(value, list):
        return "[%s]" % ", ".join(_toml_value(item) for item in value)
    return json.dumps(value, ensure_ascii=False)    # the same strings and numbers as JSON


def _toml(added: Dict[str, Any]) -> str:
    lines = ["[mcp_servers.%s]" % NAME]
    lines += ["%s = %s" % (key, _toml_value(value)) for key, value in added.items()
              if not isinstance(value, dict)]
    for key, value in added.items():
        if isinstance(value, dict):
            lines += ["", "[mcp_servers.%s.%s]" % (NAME, key)]
            lines += ["%s = %s" % item for item in ((name, _toml_value(told))
                                                    for name, told in value.items())]
    return "\n".join(lines) + "\n"


_HEADER = re.compile(r"^\s*\[\[?\s*([^\]\n]+?)\s*\]\]?\s*(?:#.*)?$")


def _toml_with(text: str, added: Dict[str, Any]) -> str:
    """Our tables replaced where they are, or added at the end."""
    kept, ours, quoted, first = [], False, None, None    # type: Any
    remarks = []    # the last lines of our tables may be about the table that follows
    table = ""
    for line in text.splitlines(True):
        header = None if quoted else _HEADER.match(line)
        if header:
            table = re.sub(r"[\"'\s]", "", header.group(1))
            ours = (table + ".").startswith("mcp_servers.%s." % NAME)
            if ours and first is None:
                first = len(kept)
            if not ours:
                kept += remarks
            remarks = []
        elif not quoted and not ours:
            key = re.sub(r"[\"'\s]", "", line.split("=")[0])
            if ((not table and (key == "mcp_servers" or
                                (key + ".").startswith("mcp_servers.%s." % NAME)))
                    or (table == "mcp_servers" and (key + ".").startswith(NAME + "."))):
                raise ConnectError("the servers are listed inline there: add the lines by hand")
        for mark in re.findall(r'"""|\'\'\'', line):
            quoted = mark if not quoted else None if mark == quoted else quoted
        if not ours:
            kept.append(line)
        elif not header:
            remarks = remarks + [line] if line.strip()[:1] in ("", "#") else []
    if quoted:
        raise ConnectError("a text is not closed in the file")
    kept += remarks
    block = _toml(added)
    if first is None:
        before, after = "".join(kept), ""
    else:
        before, after = "".join(kept[:first]), "".join(kept[first:])
    if before.strip():
        before = before.rstrip("\n") + "\n\n"
    made = before + block + ("\n" + after.lstrip("\n") if after.strip() else "")
    _check_toml(text, made, added)
    return made


def _check_toml(before: str, after: str, added: Dict[str, Any]) -> None:
    try:
        import tomllib
    except ImportError:         # before Python 3.11
        return
    try:
        wanted = tomllib.loads(before)
    except ValueError as exc:
        raise ConnectError("the file is not valid TOML: %s" % exc)
    wanted.setdefault("mcp_servers", {})[NAME] = added
    if tomllib.loads(after) != wanted:
        raise ConnectError("the file is written in a way that cannot be edited safely")


# --------------------------------------------------------------------------
# Files
# --------------------------------------------------------------------------

class Change(NamedTuple):
    path: Path
    before: str
    after: str


def targets(client: Client, machine: Machine, folder=None) -> List[Path]:
    """The files to write: those of the versions installed here, or the usual one."""
    if folder is not None:
        if not client.folder:
            raise ConnectError("%s has no settings for a single project" % client.label)
        if not Path(folder).is_dir():
            raise ConnectError("%s is not a folder" % folder)
        return [Path(folder).resolve() / client.folder]
    places = client.places(machine)
    there = [path for path in places if path.is_file()]
    return there or [path for path in places if path.parent.is_dir()][:1] or places[-1:]


def change(client: Client, path: Path, added: Dict[str, Any]) -> Change:
    before = ""
    if path.is_file():
        try:
            before = path.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            raise ConnectError("%s is not UTF-8" % redact.paths(str(path)))
    mark = "﻿" if before.startswith("﻿") else ""
    windows = "\r\n" in before
    text = before[len(mark):].replace("\r\n", "\n")
    try:
        made = (_toml_with(text, added) if client.section == "mcp_servers"
                else _json_with(text, client.section, added))
    except ConnectError as exc:
        raise ConnectError("%s was left alone: %s" % (redact.paths(str(path)), exc))
    return Change(path, before, mark + (made.replace("\n", "\r\n") if windows else made))


def diff(changed: Change) -> str:
    """What changes, without the lines around: they may hold somebody's keys."""
    name = redact.paths(str(changed.path))
    lines = difflib.unified_diff(changed.before.splitlines(), changed.after.splitlines(),
                                 name, name + " (new)", n=0, lineterm="")
    shown = [redact.secrets(line) for line in lines]
    return "\n".join(line if len(line) < 400 else line[:400] + "..." for line in shown)


def write(changed: Change) -> Optional[Path]:
    """Replace the file, and say where the previous version is."""
    # A settings file is often a link into a folder of dotfiles: keep the link.
    path = Path(os.path.realpath(str(changed.path)))
    path.parent.mkdir(parents=True, exist_ok=True)
    backup = None
    if path.is_file():
        if path.read_bytes().decode("utf-8") != changed.before:
            raise ConnectError("%s changed in the meantime: try again" % path.name)
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        handle, name = tempfile.mkstemp(prefix="%s.democut-backup-%s-" % (path.name, stamp),
                                        dir=str(path.parent))
        os.close(handle)
        backup = Path(name)
        shutil.copy2(str(path), str(backup))
    made = path.with_name(path.name + ".democut-tmp")
    handle = os.open(str(made), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(handle, "wb") as stream:
        stream.write(changed.after.encode("utf-8"))
    if backup:
        shutil.copymode(str(backup), str(made))
    os.replace(str(made), str(path))
    return backup


# --------------------------------------------------------------------------
# The command
# --------------------------------------------------------------------------

def run(name: str, install: bool = False, folder=None, token: Optional[str] = None,
        url: str = URL, machine: Optional[Machine] = None, say: Callable[[str], None] = print,
        agreed: Callable[[], bool] = lambda: True) -> int:
    client = CLIENTS[name]
    machine = machine or Machine()
    added = entry(client, token, url)
    if not install:
        places = targets(client, machine, folder)
        say("%s: put this in %s" % (client.label, " and ".join(
            redact.paths(str(path)) for path in places) or "its MCP settings"))
        say("")
        say(snippet(client, added))
        if places:
            again = name
            if token:
                again += " --http"
                port = urllib.parse.urlsplit(url).port
                if url != URL and port:
                    again += " --port %d" % port
            if folder:
                again += ' --project "%s"' % folder
            say("Or let DemoCut do it, after a look at the change and a backup: "
                "python -m democut connect %s --write" % again)
        say(client.after)
        return 0
    if name == "generic":
        raise ConnectError("there is no file to write for a client DemoCut does not know: "
                           "leave --write out and copy the lines")
    changes = [change(client, path, added) for path in targets(client, machine, folder)]
    left = [item for item in changes if item.before != item.after]
    if not left:
        say("%s is already connected." % client.label)
        return 0
    for item in left:
        say(diff(item))
        say("")
    if not agreed():
        say("Nothing was written.")
        return 1
    for item in left:
        backup = write(item)
        say("Written: %s" % redact.paths(str(item.path)))
        if backup:
            say("Before:  %s" % redact.paths(str(backup)))
    say(client.after)
    return 0
