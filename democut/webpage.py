"""Read one public web page as text: a product page, a README on GitHub.

The address often comes from a model, so it is treated as hostile: HTTPS only,
and the machine it leads to must be on the public internet. That is checked on
the address actually connected to, for every redirect, because a name is free
to resolve to ``127.0.0.1``. Pictures are never taken from a page: nothing on it
says who owns them.
"""

from __future__ import annotations

import http.client
import ipaddress
import re
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from typing import List, NamedTuple, Optional, Tuple

from democut import sniff, web_assets

MAX_BYTES = 3 * 1024 * 1024
MAX_CHARS = 200000
TIMEOUT = 20.0


class PageError(RuntimeError):
    """The page cannot be used, and why."""


class Page(NamedTuple):
    url: str
    name: str       # what to call it in a project
    text: str


def check_address(address: str) -> None:
    ip = ipaddress.ip_address(address.split("%")[0])
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped:
        ip = mapped
    if not ip.is_global or ip.is_multicast:
        raise PageError("refused: this address leads to a private network")


class _PublicConnection(http.client.HTTPSConnection):
    """Connects to the very address that was checked."""

    def connect(self):
        if self._tunnel_host:       # through the user's own proxy
            super().connect()
            return
        found = socket.getaddrinfo(self.host, self.port, type=socket.SOCK_STREAM)
        for item in found:
            check_address(item[4][0])
        problem = None  # type: Optional[OSError]
        for family, kind, protocol, _, address in found:
            raw = socket.socket(family, kind, protocol)
            raw.settimeout(self.timeout)
            try:
                raw.connect(address)
            except OSError as exc:
                raw.close()
                problem = exc
                continue
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
            return
        raise problem or OSError("no address for %s" % self.host)


class _PublicHandler(urllib.request.HTTPSHandler):
    def https_open(self, request):
        return self.do_open(_PublicConnection, request, context=ssl.create_default_context())


class _Redirects(urllib.request.HTTPRedirectHandler):
    max_redirections = 5

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _check(url: str) -> None:
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError:
        raise PageError("this is not a web address")
    if parts.username or parts.password:
        raise PageError("refused: the address contains a password")
    if port not in (None, 443):
        raise PageError("refused: only the usual HTTPS port is used")
    try:
        web_assets._check_url(url)
    except web_assets.AssetError as exc:
        raise PageError(str(exc))


def _open(request, timeout):
    """The one place that touches the network. Tests replace it."""
    opener = urllib.request.build_opener(_PublicHandler(), _Redirects())
    return opener.open(request, timeout=timeout)


def _get(url: str) -> Tuple[bytes, str, str]:
    """``(body, content type, final address)``."""
    _check(url)
    if web_assets.offline():
        raise PageError("DEMOCUT_OFFLINE is set: no page is fetched")
    request = urllib.request.Request(url, headers={
        "User-Agent": web_assets.USER_AGENT,
        "Accept": "text/html,text/markdown,text/plain;q=0.9"})
    host = urllib.parse.urlsplit(url).hostname
    try:
        with _open(request, TIMEOUT) as response:
            data = response.read(MAX_BYTES + 1)
            kind = response.headers.get("Content-Type", "") or ""
            final = response.geturl() or url
    except urllib.error.HTTPError as exc:
        raise PageError("%s answered HTTP %d" % (host, exc.code))
    except (OSError, http.client.HTTPException) as exc:
        raise PageError("%s: %s" % (host, getattr(exc, "reason", exc)))
    if len(data) > MAX_BYTES:
        raise PageError("the page is over %d MB" % (MAX_BYTES >> 20))
    return data, kind.lower(), final


_BLOCKS = {"p", "div", "section", "article", "main", "ul", "ol", "table", "tr", "br", "hr",
           "blockquote", "figure", "dl", "dt", "dd", "header", "footer"}
_DROPPED = {"script", "style", "noscript", "template", "svg", "nav", "footer", "form",
            "iframe", "button", "select"}


class _Reader(HTMLParser):
    """The words of a page, headings and lists kept as Markdown."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.all = []       # type: List[str]
        self.main = []      # type: List[str]
        self._dropped, self._main = 0, 0
        self._pre, self._in_title = 0, False

    def _add(self, text: str) -> None:
        self.all.append(text)
        if self._main:
            self.main.append(text)

    def handle_starttag(self, tag, attrs):
        if tag in _DROPPED:
            self._dropped += 1
        elif tag == "title":
            self._in_title = True
        elif tag in ("main", "article"):
            self._main += 1
        if re.match(r"h[1-6]$", tag):
            self._add("\n\n%s " % ("#" * int(tag[1])))
        elif tag == "li":
            self._add("\n- ")
        elif tag == "pre":
            self._pre += 1
            self._add("\n\n```\n")
        elif tag in _BLOCKS:
            self._add("\n")

    def handle_endtag(self, tag):
        if tag in _DROPPED:
            self._dropped = max(0, self._dropped - 1)
        elif tag == "title":
            self._in_title = False
        elif tag == "pre":
            self._pre = max(0, self._pre - 1)
            self._add("\n```\n")
        elif re.match(r"h[1-6]$", tag) or tag in _BLOCKS:
            self._add("\n")
        if tag in ("main", "article"):
            self._main = max(0, self._main - 1)

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._dropped:
            self._add(data if self._pre else re.sub(r"\s+", " ", data))


def _tidy(parts: List[str]) -> str:
    text = "".join(parts)
    text = "\n".join(line.rstrip() for line in text.replace("\r", "").split("\n"))
    text = re.sub(r"(?m)^#+ *\n+|^- *$\n?", "", text + "\n")
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def html_to_text(html: str) -> Tuple[str, str]:
    """``(title, text)``. The main part of the page when it says which it is."""
    reader = _Reader()
    reader.feed(html)
    reader.close()
    main = _tidy(reader.main)
    text = main if len(main) >= 200 else _tidy(reader.all)
    return " ".join(reader.title.split()), text


def _github(url: str) -> List[Tuple[str, str]]:
    """Where GitHub serves a repository's README, or one file, as plain text."""
    parts = urllib.parse.urlsplit(url)
    if parts.hostname not in ("github.com", "www.github.com"):
        return []
    path = [part for part in parts.path.split("/") if part]
    root = "https://raw.githubusercontent.com/"
    if len(path) == 2:
        repo = re.sub(r"\.git$", "", path[1])
        return [("%s%s/%s/HEAD/%s" % (root, path[0], repo, name), "%s-%s" % (repo, name))
                for name in ("README.md", "readme.md", "README.rst", "README")]
    if len(path) > 4 and path[2] == "blob":
        return [(root + "/".join(path[:2] + path[3:]), path[-1])]
    return []


def read(url: str) -> Page:
    """Fetch ``url`` and return its text. Raises :class:`PageError`."""
    url = url.strip()
    _check(url)
    problem = None  # type: Optional[PageError]
    for address, name in _github(url):
        try:
            data, _, _ = _get(address)
        except PageError as exc:
            problem = problem or exc
            continue
        text = sniff.decode(data)
        if text and text.strip():
            return Page(url, name, text[:MAX_CHARS])
    if problem:
        raise problem
    data, kind, final = _get(url)
    if kind.startswith(("image/", "video/", "audio/")):
        raise PageError("this address is a media file, and nothing says who owns it: if it is "
                        "yours, download it and add the file")
    charset = re.search(r"charset=\"?([\w-]+)", kind)
    try:
        text = data.decode(charset.group(1)) if charset else sniff.decode(data)
    except (LookupError, UnicodeDecodeError):
        text = sniff.decode(data)
    if text is None:
        raise PageError("this address does not lead to a text or a web page")
    parts = urllib.parse.urlsplit(final)
    last = [part for part in parts.path.split("/") if part][-1:] or [parts.hostname or "page"]
    name = urllib.parse.unquote(last[0])
    if "html" in kind or re.match(r"\s*<(?:!doctype html|html)", text, re.I):
        title, text = html_to_text(text)
        if title and not text.startswith("# "):
            text = "# %s\n\n%s" % (title, text)
        name = re.sub(r"\.x?html?$", "", name) + ".md"
    if len(text.strip()) < 40:
        raise PageError("the page holds almost no text: it is probably drawn by a script. "
                        "Paste its text instead")
    return Page(url, name, text[:MAX_CHARS])
