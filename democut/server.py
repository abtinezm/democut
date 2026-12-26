"""The local HTTP server: the API, MCP over HTTP, and the pages of the Studio.

It listens on 127.0.0.1 only. That does not keep other people's web pages out: a
browser will send their requests here too. Hence three checks: the ``Host`` must
be this computer (a domain made to point here is refused), an ``Origin`` must be
ours, and everything that reads or changes something needs a random token which
no page can guess.
"""

from __future__ import annotations

import base64
import binascii
import collections
import hmac
import json
import os
import queue
import re
import secrets
import select
import shutil
import socket
import sys
import tempfile
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import parse_qs, quote, unquote, urlsplit

from democut import __version__, activity, jobs, mcp, mcp_content, operations, redact
from democut import studio_api
from democut import platform_support as plat
from democut.operations import OPERATIONS, App, Call
from democut.project import MAX_VIDEO_BYTES, Project, ProjectError

ADDRESS = "127.0.0.1"
PORT = 4777
TOKEN_FILE = ".http-token"
TOKEN_HEADER = "X-DemoCut-Token"
SESSION_HEADER = "Mcp-Session-Id"
STATIC = Path(__file__).resolve().parent / "studio"
ASSETS = STATIC.parent / "assets"

MAX_JSON = 32 * 1024 * 1024
MAX_SESSIONS = 64
CHUNK = 256 * 1024
KEEP_ALIVE = 15.0       # seconds without a word before a comment is sent
TICKET_LIFE = 60.0      # seconds a window has to open with its ticket
QUIET = 5.0             # a call that has not answered by then gets a stream
STATUS = {"invalid": 400, "unauthorized": 401, "forbidden": 403, "not_found": 404,
          "method": 405, "busy": 409, "too_large": 413, "type": 415, "failed": 500,
          "unavailable": 503}
_BAD = (mcp.PARSE_ERROR, mcp.INVALID_REQUEST, mcp.INVALID_PARAMS, mcp.HEADER_MISMATCH,
        mcp.BAD_VERSION)
_PAGE_POLICY = ("default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
                "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; "
                "form-action 'none'")
# A file somebody else made must never run as a page of ours.
_FILE_POLICY = "default-src 'none'; img-src 'self'; media-src 'self'; sandbox"


class Refused(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def saved_token(root: Path, renew: bool = False) -> str:
    """The same from one start to the next, so that a configured client keeps working."""
    path = root / TOKEN_FILE
    if not renew and path.is_file():
        kept = path.read_text(encoding="utf-8").strip()
        if len(kept) >= 32:
            return kept
    made = secrets.token_urlsafe(32)
    root.mkdir(parents=True, exist_ok=True)
    handle = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        stream.write(made + "\n")
    return made


# --------------------------------------------------------------------------
# Bodies
# --------------------------------------------------------------------------

class _Body(object):
    """What the client sends, however it is delimited, and never more than ``limit``."""

    def __init__(self, stream, headers, limit: int):
        self._stream = stream
        self._chunked = "chunked" in (headers.get("Transfer-Encoding") or "").lower()
        self._limit = limit
        self._read = 0
        self._over = False
        if self._chunked:
            self.length = None      # type: Optional[int]
            self._left = 0
        else:
            announced = headers.get("Content-Length")
            if announced is None or not re.match(r"^\d{1,15}$", announced.strip()):
                raise Refused("invalid", "Content-Length is missing or is not a number")
            self.length = self._left = int(announced)
            if self.length > limit:
                raise Refused("too_large", "the body is over the limit")

    def read(self, size: int) -> bytes:
        if self._chunked and not self._left and not self._over:
            self._next_chunk()
        data = self._stream.read(min(size, self._left)) if self._left else b""
        if not data and self._left:
            raise Refused("invalid", "the body ended too early")
        self._left -= len(data)
        self._read += len(data)
        if self._read > self._limit:
            raise Refused("too_large", "the body is over the limit")
        if self._chunked and not self._left and data:
            if self._stream.read(2) != b"\r\n":
                raise Refused("invalid", "the chunk must end with CRLF")
        return data

    def _next_chunk(self) -> None:
        header = self._stream.readline(64)
        if not header.endswith(b"\r\n"):
            raise Refused("invalid", "the chunk header is incomplete or too long")
        line = header[:-2].split(b";")[0]
        if not re.match(rb"^[0-9A-Fa-f]{1,12}$", line):
            raise Refused("invalid", "the chunked body is malformed")
        self._left = int(line, 16)
        if self._read + self._left > self._limit:
            raise Refused("too_large", "the body is over the limit")
        if not self._left:
            self._over = True
            total = 0
            while True:
                trailer = self._stream.readline(8192)
                total += len(trailer)
                if not trailer.endswith(b"\r\n") or total > 8192:
                    raise Refused("invalid", "the chunk trailers are incomplete or too long")
                if trailer == b"\r\n":
                    break

    def all(self) -> bytes:
        parts = []
        while True:
            data = self.read(CHUNK)
            if not data:
                return b"".join(parts)
            parts.append(data)


def _form_files(body: _Body, content_type: str, save: Callable[[str], Any]) -> None:
    """Hand each file of a multipart form over, piece by piece.

    ``save(name)`` returns a stream to write to. Ordinary fields are ignored.
    """
    found = re.search(r'boundary="?([^";,]{1,200})"?', content_type)
    if not found:
        raise Refused("invalid", "the form has no boundary")
    mark = b"\r\n--" + found.group(1).encode("latin-1")
    held = b"\r\n"                      # so that the first boundary looks like the others
    target = None                       # type: Any
    inside = False
    try:
        while True:
            at = held.find(mark)
            if at < 0:
                data = body.read(CHUNK)
                if not data:
                    raise Refused("invalid", "the form ended too early")
                # The end may be the beginning of a boundary: keep that much.
                loose = max(0, len(held) - len(mark))
                if target:
                    target.write(held[:loose])
                held = held[loose:] + data
                continue
            if target:
                target.write(held[:at])
                target.close()
                target = None
            held = held[at + len(mark):]
            while b"\r\n\r\n" not in held and not held.startswith(b"--"):
                data = body.read(CHUNK)
                if not data or len(held) > CHUNK * 2:
                    raise Refused("invalid", "the form is malformed")
                held += data
            if held.startswith(b"--"):
                while body.read(CHUNK):
                    pass
                return
            head, _, held = held.partition(b"\r\n\r\n")
            # A part may be empty: its boundary then follows its headers at once.
            held = b"\r\n" + held if held.startswith(mark[2:]) else held
            named = re.search(r'filename\*?="?([^"\r\n]+)', head.decode("utf-8", "replace"))
            if named:
                target = save(named.group(1).rsplit("''", 1)[-1])
    finally:
        if target:
            target.close()


# --------------------------------------------------------------------------
# The server
# --------------------------------------------------------------------------

class _Session(object):
    """A client that opened with ``initialize``: what it is told waits in a queue."""

    def __init__(self):
        self.id = secrets.token_urlsafe(24)
        self.told = queue.Queue(500)        # type: queue.Queue
        self.peer = mcp.Peer(self._push)
        self.seen = time.monotonic()
        self.over = threading.Event()

    def _push(self, message: Dict[str, Any]) -> None:
        try:
            self.told.put_nowait(message)
        except queue.Full:
            pass                            # nobody listens


class Server(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    # On Windows this flag would let another program take the port over.
    allow_reuse_address = not plat.is_windows(plat.current_os())

    def __init__(self, app: App, port: int = PORT, token: Optional[str] = None,
                 hosts: Sequence[str] = ()):
        self.app = app
        self.token = token or saved_token(app.store.root)
        self.mcp = mcp.Server(app)
        self.closing = self.mcp.closing
        self.sessions = collections.OrderedDict()   # type: Dict[str, _Session]
        self.windows = 0            # pages of the Studio that are open
        self._tickets = {}          # type: Dict[str, float]
        self._lock = threading.Lock()
        super().__init__((ADDRESS, port), Handler)
        self.port = self.server_address[1]
        own = ["%s:%d" % (name, self.port) for name in (ADDRESS, "localhost")]
        self.hosts = set(own) | set(item.lower() for item in hosts)
        self.origins = (set("http://" + item for item in own)
                        | set("https://" + item.lower() for item in hosts))

    @property
    def url(self) -> str:
        return "http://%s:%d" % (ADDRESS, self.port)

    def window(self, change: int) -> None:
        with self._lock:
            self.windows += change

    def ticket(self) -> str:
        """Opens the page once, in the token's place.

        The address of a window is an argument of the browser's command line, which every
        program of the computer can read. A ticket that has been used is worth nothing.
        """
        made, now = secrets.token_urlsafe(24), time.monotonic()
        with self._lock:
            self._tickets = {key: until for key, until in self._tickets.items() if until > now}
            self._tickets[made] = now + TICKET_LIFE
        return made

    def redeem(self, ticket: str) -> str:
        with self._lock:
            until = self._tickets.pop(ticket, 0.0)
        if until < time.monotonic():
            raise Refused("unauthorized", "this address was already used: open DemoCut again")
        return self.token

    def open_session(self) -> _Session:
        made = _Session()
        with self._lock:
            self.sessions[made.id] = made
            idle = [item for item in self.sessions.values() if not item.peer.running]
            extra = idle[:max(0, len(self.sessions) - MAX_SESSIONS)]
        for session in extra:
            self.end_session(session)
        return made

    def session(self, identifier: str) -> Optional[_Session]:
        with self._lock:
            found = self.sessions.get(identifier)
            if found:
                self.sessions.move_to_end(identifier)
            return found

    def end_session(self, session: _Session) -> None:
        with self._lock:
            self.sessions.pop(session.id, None)
        session.over.set()
        self.mcp.leave(session.peer)

    def handle_error(self, request, client_address) -> None:
        if not isinstance(sys.exc_info()[1], (ConnectionError, socket.timeout)):
            traceback.print_exc(file=sys.stderr)

    def start(self) -> "Server":
        """Serve from a thread. For tests, and for whoever embeds it."""
        threading.Thread(target=self.serve_forever, args=(0.1,), daemon=True).start()
        return self

    def close(self) -> None:
        self.mcp.close()
        self.shutdown()
        self.server_close()


class _HttpCall(Call):
    """An operation asked over HTTP. The work stops if the client hangs up."""

    def __init__(self, handler: "Handler"):
        self._handler = handler

    def cancelled(self) -> bool:
        return self._handler.gone() or self._handler.server.closing.is_set()


class Handler(BaseHTTPRequestHandler):
    server_version = "DemoCut/" + __version__
    sys_version = ""
    protocol_version = "HTTP/1.1"
    timeout = 75
    server = None       # type: Server

    def log_message(self, format, *args):
        pass            # an address may hold the token

    # -- answers ---------------------------------------------------------------------
    def _head(self, status: int, headers: Dict[str, Any]) -> None:
        self.send_response(status)
        common = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                  "Cache-Control": "no-store", "Cross-Origin-Resource-Policy": "same-origin"}
        for name, value in dict(common, **headers).items():
            self.send_header(name, str(value))
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()

    def _send(self, status: int, data: bytes, kind: str, **headers) -> None:
        self._head(status, dict({"Content-Type": kind, "Content-Length": len(data)}, **{
            name.replace("_", "-"): value for name, value in headers.items()}))
        if self.command != "HEAD":
            self.wfile.write(data)

    def _json(self, status: int, value: Any, **headers) -> None:
        self._send(status, json.dumps(value, ensure_ascii=False).encode("utf-8", "replace"),
                   "application/json; charset=utf-8", **headers)

    def _empty(self, status: int, **headers) -> None:
        self._head(status, dict({"Content-Length": 0}, **headers))

    def _fail(self, code: str, message: str, problems: Sequence[str] = (), **headers) -> None:
        self._json(STATUS.get(code, 500), {"error": {
            "code": code, "message": message, "problems": list(problems) or [message]}},
            **headers)

    # -- streams ----------------------------------------------------------------------
    def _open_stream(self, **headers) -> None:
        self.close_connection = True        # its end is the end of the connection
        self._head(200, dict({"Content-Type": "text/event-stream; charset=utf-8",
                              "X-Accel-Buffering": "no"}, **headers))
        self.wfile.flush()

    def _event(self, name: str, value: Any) -> None:
        self.wfile.write(("event: %s\ndata: %s\n\n" % (name, json.dumps(
            value, ensure_ascii=False))).encode("utf-8", "replace"))
        self.wfile.flush()

    def _follow(self, name: str, waiting: "queue.Queue", over: Callable[[], bool]) -> None:
        """Send what comes, until ``None`` comes, the client leaves or ``over``."""
        spoke = time.monotonic()
        while True:
            try:
                item = waiting.get(timeout=0.5)
            except queue.Empty:
                if over() or self.gone():
                    return
                if time.monotonic() - spoke > KEEP_ALIVE:
                    self.wfile.write(b": still here\n\n")
                    self.wfile.flush()
                    spoke = time.monotonic()
                continue
            if item is None:
                return
            self._event(*(item if isinstance(item, tuple) else (name, item)))
            spoke = time.monotonic()

    def gone(self) -> bool:
        """Has the client hung up?"""
        try:
            ready, _, _ = select.select([self.connection], [], [], 0)
            return bool(ready) and self.connection.recv(1, socket.MSG_PEEK) == b""
        except (OSError, ValueError):
            return True

    # -- every request comes in here ------------------------------------------------------
    def _handle(self) -> None:
        try:
            address = urlsplit(self.path)
            self.query = parse_qs(address.query)
            path = unquote(address.path)
            self._check_origin()
            route = self._route(path)
            if self.command not in ("GET", "HEAD"):
                # Refusing early leaves a body unread: the connection cannot go on.
                self.close_connection = True
            route()
        except Refused as exc:
            self.close_connection = True
            self._fail(exc.code, exc.message)
        except ConnectionError:
            self.close_connection = True
        except activity.Cancelled:
            self.close_connection = True
        except Exception as exc:
            self.close_connection = True
            told = operations.failure(exc)
            if not isinstance(exc, (ValueError, RuntimeError)):
                traceback.print_exc(file=sys.stderr)
            self._fail(told["code"], told["message"], told["problems"])
        if self.close_connection and self.command in ("POST", "PUT"):
            self._linger()

    def _linger(self) -> None:
        """Let the client finish its sentence.

        Closing on bytes nobody read resets the connection, and the client may
        then lose the answer that explains the refusal.
        """
        try:
            self.wfile.flush()
            self.connection.shutdown(socket.SHUT_WR)
            self.connection.settimeout(1.0)
            until = time.monotonic() + 5.0
            while time.monotonic() < until and self.rfile.read1(CHUNK):
                pass
        except (OSError, ValueError):
            pass

    do_GET = do_HEAD = do_POST = do_DELETE = do_PUT = do_OPTIONS = _handle

    def _check_origin(self) -> None:
        host = (self.headers.get("Host") or "").strip().lower()
        if host not in self.server.hosts:
            raise Refused("forbidden", "this server only answers to %s" % self.server.url)
        origin = self.headers.get("Origin")
        if origin is not None and origin.strip().lower() not in self.server.origins:
            raise Refused("forbidden", "requests from other sites are refused")

    def _check_token(self) -> None:
        kind, _, bearer = (self.headers.get("Authorization") or "").partition(" ")
        given = [self.headers.get(TOKEN_HEADER) or "", self.query.get("token", [""])[0],
                 bearer.strip() if kind.lower() == "bearer" else ""]
        expected = self.server.token.encode("utf-8")
        if not any([hmac.compare_digest(item.encode("utf-8", "replace"), expected)
                    for item in given]):
            raise Refused("unauthorized", "the token is missing or wrong: `python -m democut "
                                          "serve` prints it")

    def _allow(self, *methods: str) -> None:
        if self.command not in methods:
            raise Refused("method", "%s is not possible here, %s is" % (
                self.command, " or ".join(methods)))

    def _route(self, path: str) -> Callable[[], None]:
        parts = path.strip("/").split("/")
        if parts[0] == "mcp" and len(parts) == 1:
            self._check_token()
            return self._mcp
        if path == "/openapi.json":
            self._allow("GET", "HEAD")
            return self._openapi
        if parts[0] != "api":
            self._allow("GET", "HEAD")
            return lambda: self._static(path)
        if parts[1:] == ["health"]:
            self._allow("GET", "HEAD")
            return lambda: self._json(200, {"name": "democut", "version": __version__})
        if parts[1:] == ["enter"]:
            self._allow("POST")
            return self._enter
        self._check_token()
        if parts[1:] == ["ticket"]:
            self._allow("POST")
            return lambda: self._json(200, {"ticket": self.server.ticket()})
        if parts[1:] == ["events"]:
            self._allow("GET")
            return self._changes
        if len(parts) == 2 and parts[1] in OPERATIONS:
            self._allow("POST")
            return lambda: self._operation(parts[1])
        if len(parts) == 3 and parts[1] == "studio" and parts[2] in studio_api.ROUTES:
            self._allow("POST")
            return lambda: self._json(200, studio_api.run(
                self.server.app, parts[2], self._given(), _HttpCall(self)))
        if len(parts) == 4 and parts[1] == "jobs" and parts[3] == "events":
            self._allow("GET")
            return lambda: self._job_events(parts[2])
        if len(parts) == 4 and parts[1] == "projects" and parts[3] == "upload":
            self._allow("POST", "PUT")
            return lambda: self._upload(parts[2])
        if len(parts) > 4 and parts[1] == "projects" and parts[3] == "files":
            self._allow("GET", "HEAD")
            return lambda: self._file(parts[2], "/".join(parts[4:]))
        raise Refused("not_found", "nothing at %s: /openapi.json lists what there is"
                      % path[:200])

    def _enter(self) -> None:
        given = self._given()
        ticket = given.get("ticket") if isinstance(given, dict) else None
        self._json(200, {"token": self.server.redeem(str(ticket or ""))})

    # -- pages and files -------------------------------------------------------------------
    def _static(self, path: str) -> None:
        parts = [part for part in path.split("/") if part] or ["index.html"]
        if any(part.startswith(".") or "\\" in part or ":" in part for part in parts):
            raise Refused("not_found", "no such page")
        # The renderer's own fonts and logo: the page wears the same ones as the videos.
        shared = parts[0] == "fonts" or parts == ["wordmark.svg"]
        found = (ASSETS if shared else STATIC).joinpath(*parts)
        kinds = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
                 ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml",
                 ".woff2": "font/woff2", ".ttf": "font/ttf", ".png": "image/png",
                 ".json": "application/json", ".webmanifest": "application/manifest+json",
                 ".mp4": "video/mp4", ".jpg": "image/jpeg", ".ico": "image/x-icon"}
        if not found.is_file() or found.suffix not in kinds:
            raise Refused("not_found", "no such page")
        self._stream_file(found, kinds[found.suffix], {
            "Content-Security-Policy": _PAGE_POLICY, "Cache-Control": "no-cache"})

    def _openapi(self) -> None:
        from democut import openapi
        self._json(200, openapi.document(self.server.url))

    def _file(self, project_id: str, relative: str) -> None:
        path = mcp_content.project_file(self.server.app.store.open(project_id), relative)
        kind = mcp_content.media_type(path)
        extra = {"Content_Security_Policy": _FILE_POLICY}
        if "download" in self.query:
            extra["Content_Disposition"] = "attachment; filename*=UTF-8''" + quote(path.name)
        if kind in mcp_content.WRITTEN:
            self._send(200, mcp_content.written(path).encode("utf-8"),
                       kind + "; charset=utf-8", **extra)
            return
        self._stream_file(path, kind, dict({"Cache-Control": "private, no-cache"}, **{
            name.replace("_", "-"): value for name, value in extra.items()}))

    def _stream_file(self, path: Path, kind: str, headers: Dict[str, Any]) -> None:
        size = path.stat().st_size
        first, last = self._range(size)
        headers = dict({"Content-Type": kind, "Content-Length": last - first + 1,
                        "Accept-Ranges": "bytes"}, **headers)
        partial = last - first + 1 != size
        if partial:
            headers["Content-Range"] = "bytes %d-%d/%d" % (first, last, size)
        self._head(206 if partial else 200, headers)
        if self.command == "HEAD":
            return
        with path.open("rb") as stream:
            stream.seek(first)
            left = last - first + 1
            while left > 0:
                data = stream.read(min(CHUNK, left))
                if not data:
                    self.close_connection = True    # the file shrank under us
                    return
                self.wfile.write(data)
                left -= len(data)

    def _range(self, size: int) -> Tuple[int, int]:
        """A player asks for parts of a video. Anything unusual gets the whole."""
        asked = re.match(r"^bytes=(\d{0,15})-(\d{0,15})$", self.headers.get("Range") or "")
        if not asked or not size or asked.group(0) == "bytes=-":
            return 0, size - 1
        first, last = asked.groups()
        if not first:
            return max(0, size - int(last)), size - 1
        if int(first) >= size or (last and int(last) < int(first)):
            return 0, size - 1
        return int(first), min(int(last), size - 1) if last else size - 1

    # -- operations ------------------------------------------------------------------------
    def _read_json(self) -> Any:
        kind = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if kind and kind != "application/json":
            raise Refused("type", "the body must be application/json")
        data = _Body(self.rfile, self.headers, MAX_JSON).all()
        self.close_connection = self._leaving()
        try:
            return json.loads(data.decode("utf-8")) if data.strip() else {}
        except (ValueError, RecursionError) as exc:     # nested thousands of levels deep
            raise ProjectError("the body is not valid JSON: %s" % exc)

    def _leaving(self) -> bool:
        return (self.headers.get("Connection") or "").lower() == "close"

    def _given(self) -> Any:
        if self.headers.get("Content-Length") is None and not self.headers.get(
                "Transfer-Encoding"):
            return {}
        return self._read_json()

    def _operation(self, name: str) -> None:
        done = operations.run(self.server.app, name, self._given(), _HttpCall(self))
        self._json(200, done.data)

    def _upload(self, project_id: str) -> None:
        """One file as the body, with ``?name=``, or a form with several."""
        app = self.server.app
        project = app.store.open(project_id)
        body = _Body(self.rfile, self.headers, MAX_VIDEO_BYTES)
        if body.length and body.length + (200 << 20) > shutil.disk_usage(
                str(project.folder)).free:
            raise Refused("too_large", "there is not enough free space on this disk")
        received = []       # type: List[Tuple[str, Path]]

        def save(name: str):
            handle, path = tempfile.mkstemp(".part", "upload-", str(project.folder))
            received.append((name, Path(path)))
            return os.fdopen(handle, "wb")

        kind = self.headers.get("Content-Type") or ""
        try:
            if kind.lower().startswith("multipart/form-data"):
                _form_files(body, kind, save)
            else:
                name = self.query.get("name", [""])[0]
                if not name.strip():
                    raise ProjectError("name the file: ?name=recording.mp4, or send a form")
                with save(name) as stream:
                    while True:
                        data = body.read(CHUNK)
                        if not data:
                            break
                        stream.write(data)
            self.close_connection = self._leaving()
            if not received:
                raise ProjectError("the form holds no file")
            self._json(200, self._admit(project, received))
        finally:
            for _, path in received:
                if path.exists():
                    path.unlink()

    def _admit(self, project: Project, received: Sequence[Tuple[str, Path]]) -> Dict[str, Any]:
        added, failed = [], []
        for name, path in received:
            try:
                added.extend(project.add_file(path, "copy", name, move=True))
            except (ProjectError, RuntimeError, OSError) as exc:
                failed.append({"what": redact.text(name)[:200],
                               "problem": operations.failure(exc)["message"]})
        if not added:
            raise ProjectError([item["problem"] for item in failed])
        self.server.app.touched(project.id)
        return {"project": project.id, "added": [project.input_view(item) for item in added],
                "failed": failed, "notes": [], "next": "inspect_inputs, then draft_plan."}

    # -- events ---------------------------------------------------------------------------------
    def _job_events(self, identifier: str) -> None:
        """``progress`` at every change, then ``done`` with the last state."""
        app = self.server.app
        seen = app.jobs.status(identifier)
        self._open_stream()
        spoke = time.monotonic()
        last = None
        while True:
            if seen != last:
                self._event("progress" if seen["state"] in jobs.ACTIVE else "done", seen)
                last, spoke = seen, time.monotonic()
            if seen["state"] not in jobs.ACTIVE or self.gone() or self.server.closing.is_set():
                return
            if time.monotonic() - spoke > KEEP_ALIVE:
                self.wfile.write(b": still here\n\n")
                self.wfile.flush()
                spoke = time.monotonic()
            with app.jobs.changed:
                app.jobs.changed.wait(0.5)
            seen = app.jobs.status(identifier)

    def _changes(self) -> None:
        """``project`` each time one changes, whoever changed it in this process."""
        waiting = queue.Queue()     # type: queue.Queue

        def tell(project_id: str) -> None:
            waiting.put(("project", {"project": project_id}))

        self.server.app.listen(tell)
        self.server.window(1)
        try:
            self._open_stream()
            self._event("ready", {"version": __version__})
            self._follow("project", waiting, self.server.closing.is_set)
        finally:
            self.server.window(-1)
            self.server.app.forget(tell)

    # -- MCP ---------------------------------------------------------------------------------------
    def _mcp(self) -> None:
        self._allow("POST", "GET", "DELETE")
        name = self.headers.get(SESSION_HEADER)
        if self.command == "POST":
            self._mcp_post(name)
            return
        if not name:        # without a session there is nothing to listen to, or to end
            raise Refused("method", "only POST is possible here")
        session = self.server.session(name)
        if not session:
            raise Refused("not_found", "no such session")
        if self.command == "DELETE":
            self.server.end_session(session)
            self._empty(204)
            return
        self._open_stream()
        self._follow("message", session.told,
                     lambda: self.server.closing.is_set() or session.over.is_set())

    def _mcp_post(self, name: Optional[str]) -> None:
        try:
            message = self._read_json()
        except ProjectError as exc:
            self._json(400, mcp.error(None, mcp.PARSE_ERROR, str(exc)))
            return
        method = message.get("method") if isinstance(message, dict) else None
        spoken = (self.headers.get("MCP-Protocol-Version") or "").strip()
        identifier = message.get("id") if isinstance(message, dict) else None
        if mcp.is_modern(message) or spoken in mcp.MODERN:
            wrong = self._mismatch(message, spoken)
            if wrong:
                self._json(400, mcp.error(identifier, mcp.HEADER_MISMATCH,
                                          "Header mismatch: " + wrong))
                return
            self._exchange(message, None, {})
            return
        if spoken and spoken not in mcp.LEGACY:
            self._json(400, mcp.error(identifier, mcp.BAD_VERSION,
                                      "Unsupported protocol version",
                                      {"supported": list(mcp.VERSIONS),
                                       "requested": spoken[:40]}))
            return
        if method == "initialize":
            session = self.server.open_session()
            self._exchange(message, session, {SESSION_HEADER: session.id})
            if session.peer.version is None:        # it was refused
                self.server.end_session(session)
            return
        if not name:
            self._json(400, mcp.error(identifier, mcp.INVALID_REQUEST,
                                      "open with initialize and send %s, or put the protocol "
                                      "version in _meta" % SESSION_HEADER))
            return
        session = self.server.session(name)
        if not session:
            self._json(404, mcp.error(identifier, mcp.INVALID_REQUEST,
                                      "no such session: initialize again"))
            return
        self._exchange(message, session, {})

    def _mismatch(self, message: Any, spoken: str) -> str:
        """Since 2026-07-28 the headers repeat the body, and must say the same."""
        if not isinstance(message, dict) or "id" not in message or not mcp.is_modern(message):
            return ""
        params = message["params"]
        expected = [("MCP-Protocol-Version", params["_meta"][mcp.VERSION_KEY], spoken),
                    ("Mcp-Method", message.get("method"), self.headers.get("Mcp-Method"))]
        key = {"tools/call": "name", "prompts/get": "name", "resources/read": "uri"}.get(
            message.get("method"))
        if key:
            expected.append(("Mcp-Name", params.get(key), self.headers.get("Mcp-Name")))
        for name, wanted, given in expected:
            if not given:
                return "%s header is required" % name
            if name == "Mcp-Name" and given.startswith("=?base64?") and given.endswith("?="):
                try:
                    given = base64.b64decode(given[9:-2], validate=True).decode("utf-8")
                except (binascii.Error, ValueError):
                    return "%s header is not valid Base64" % name
            if given != wanted:
                return "%s header value %r does not match body value %r" % (
                    name, given[:200], str(wanted)[:200])
        return ""

    def _exchange(self, message: Any, session: Optional[_Session],
                  headers: Dict[str, str]) -> None:
        """Answer with one JSON object, or with a stream if something comes before."""
        peer = session.peer if session else None
        core = self.server.mcp
        if isinstance(message, dict) and ("id" not in message or "method" not in message):
            wrong = core.receive(message, peer, lambda _: None)
            if wrong:
                self._json(400, wrong)
            else:
                self._empty(202)
            return
        streams = "text/event-stream" in (self.headers.get("Accept") or "")
        waiting = queue.Queue()         # type: queue.Queue
        stop = threading.Event()
        FINAL = "answer"

        def send(item: Dict[str, Any]) -> None:
            if streams:
                waiting.put(("message", item))
            elif "id" in item and peer:
                peer.answered({"id": item["id"], "error": {
                    "message": "this client does not read event streams"}})

        def work() -> None:
            answer = None
            try:
                answer = core.receive(message, peer, send, stop)
            finally:
                waiting.put((FINAL, answer))

        if peer and isinstance(message, dict) and mcp._is_id(message["id"]):
            peer.running[message["id"]] = stop
        threading.Thread(target=work, daemon=True).start()
        opened, spoke = False, time.monotonic()
        try:
            while True:
                try:
                    name, item = waiting.get(timeout=0.5)
                except queue.Empty:
                    now = time.monotonic()
                    if self.gone():
                        raise ConnectionResetError()
                    if streams and now - spoke > (KEEP_ALIVE if opened else QUIET):
                        if not opened:
                            self._open_stream(**headers)
                            opened = True
                        self.wfile.write(b": still here\n\n")
                        self.wfile.flush()
                        spoke = now
                    continue
                if name != FINAL:
                    if not opened:
                        self._open_stream(**headers)
                        opened = True
                    self._event(name, item)
                    spoke = time.monotonic()
                    continue
                if opened:
                    if item is not None:
                        self._event("message", item)
                elif item is None:
                    self._empty(202, **headers)
                else:
                    self._json(self._status(item, session), item, **headers)
                return
        except (OSError, ValueError):
            # Since 2026-07-28 hanging up is how a client cancels. Before, it was not.
            if session is None:
                stop.set()
            raise ConnectionResetError()

    @staticmethod
    def _status(answer: Any, session: Optional[_Session]) -> int:
        if session is not None or not isinstance(answer, dict) or "error" not in answer:
            return 200
        code = answer["error"]["code"]
        return 404 if code == mcp.NO_METHOD else 400 if code in _BAD else 500


def close_after(server: Server, patience: float, first: float) -> threading.Thread:
    """Stop the server once its last window has been closed for ``patience`` seconds.

    A page that reloads is back before that, and a render or an installation under way
    is waited for. ``first`` is how long the first window may take to appear.
    """
    def watch() -> None:
        until = time.monotonic() + first
        while not server.closing.wait(0.25):
            if server.windows or server.app.busy():
                until = time.monotonic() + patience
            elif time.monotonic() > until:
                server.shutdown()
                return

    watcher = threading.Thread(target=watch, name="democut-windows", daemon=True)
    watcher.start()
    return watcher


def serve(root=None, port: int = PORT, hosts: Sequence[str] = (), renew: bool = False,
          say: Callable[[str], None] = print, ready: Optional[Callable[[str], None]] = None
          ) -> int:
    app = App(root)
    try:
        server = Server(app, port, saved_token(app.store.root, renew), hosts)
    except OSError as exc:
        raise RuntimeError("port %d cannot be used (%s): is DemoCut already running? "
                           "Otherwise choose another one with --port" % (port, exc.strerror))
    page = "%s/#token=%s" % (server.url, server.token)
    say("Studio   %s" % page)
    say("API      %s/api   description: %s/openapi.json" % (server.url, server.url))
    say("MCP      %s/mcp" % server.url)
    say("Token    %s" % server.token)
    say("Send it as `Authorization: Bearer <token>`. Whoever has it can use DemoCut on this "
        "computer.")
    say("Projects %s" % redact.paths(str(app.store.root)))
    say("Ctrl+C stops the server and the renders under way.")
    if ready:
        ready(page)
    app.queue.keep()        # what the last session left undone
    try:
        server.serve_forever(0.25)
    except KeyboardInterrupt:
        say("Stopping.")
    finally:
        server.mcp.close()
        server.server_close()
        app.close()
    return 0
