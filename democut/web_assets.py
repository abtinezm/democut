"""Licensed pictures, logos and emoji from the web, cached beside the plan.

    python -m democut assets edit-plan.json

Sources, all free and none needing an account:

* photos: `Openverse <https://openverse.org>`_ and Wikimedia Commons, filtered
  to CC0, public domain and CC BY. Share-alike and no-derivatives are refused:
  a picture that is cropped and printed in two colours inside a video is a
  derivative. Pexels and Unsplash only when the user has set their own key.
* logos: Simple Icons through Iconify, only to name a tool.
* emoji: Microsoft Fluent Emoji 3D (MIT). A dozen ship with the package.

* a product's own pictures, from a page the plan names (``"page"``). They stay
  their owner's: credited as such, shown whole and in their own colours, only to
  identify the product. DemoCut never searches for these on its own.

Everything fetched is written to ``web-assets/`` next to the plan, with
``assets.json`` recording where it came from, who made it and under which
licence. The render reads that cache first, so a plan renders offline once its
assets have been fetched, and renders *without* them when they never were.

Everything that comes back from the network is data: sizes are capped, types
are checked by magic number, photos are re-encoded and SVGs are rejected if
they contain anything but drawing.
"""

from __future__ import annotations

import datetime
import hashlib
import html
import html.parser
import ipaddress
import json
import os
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from democut import assets as bundled
from democut import cache, ffmpeg
from democut import platform_support as plat

USER_AGENT = "DemoCut/0.2 (open-source video tool; local use)"
OFFLINE_ENV = "DEMOCUT_OFFLINE"
DIRECTORY = "web-assets"
MANIFEST = "assets.json"

TIMEOUT = 20.0
RETRIES = 3
MAX_JSON_BYTES = 4 * 1024 * 1024
MAX_IMAGE_BYTES = 30 * 1024 * 1024
MAX_SVG_BYTES = 200 * 1024
MIN_IMAGE_WIDTH = 700
MIN_IMAGE_HEIGHT = 500
MAX_IMAGE_SIDE = 1600
PAGE_SIZE = 20

FLUENT_ROOT = "https://raw.githubusercontent.com/microsoft/fluentui-emoji/main/assets/"
FLUENT_PAGE = "https://github.com/microsoft/fluentui-emoji"

# Drawings by slug, and the list that says under which licence each one is.
ICONIFY_ROOT = "https://api.iconify.design/simple-icons/"
SIMPLE_ICONS_DATA = ("https://raw.githubusercontent.com/simple-icons/simple-icons/"
                     "develop/data/simple-icons.json")
SIMPLE_ICONS_PAGE = "https://simpleicons.org"
# The licences a logo may carry, as Simple Icons writes them.
LOGO_LICENCES = {
    "CC0-1.0": "CC0 1.0", "MIT": "MIT", "Apache-2.0": "Apache 2.0",
    "BSD-3-Clause": "BSD 3-Clause", "Unlicense": "Unlicense",
    "CC-BY-4.0": "CC BY 4.0", "CC-BY-3.0": "CC BY 3.0", "CC-BY-2.5": "CC BY 2.5",
}

# Alias -> folder in the Fluent Emoji repository. English and French names, so
# a plan can say what the author has in mind.
EMOJI = {
    "fire": "Fire", "feu": "Fire",
    "mind-blown": "Exploding head", "exploding-head": "Exploding head",
    "check": "Check mark button", "valide": "Check mark button",
    "zap": "High voltage", "eclair": "High voltage",
    "eyes": "Eyes", "yeux": "Eyes",
    "rocket": "Rocket", "fusee": "Rocket",
    "party": "Party popper", "fete": "Party popper",
    "scissors": "Scissors", "ciseaux": "Scissors",
    "clap": "Clapper board", "film": "Film frames", "camera": "Movie camera",
    "phone": "Mobile phone", "telephone": "Mobile phone",
    "skull": "Skull", "sleeping": "Sleeping face", "dodo": "Sleeping face",
    "yawn": "Yawning face", "monocle": "Face with monocle",
    "100": "Hundred points", "bug": "Bug", "sparkles": "Sparkles",
    "lock": "Locked", "cadenas": "Locked",
    "search": "Magnifying glass tilted left", "loupe": "Magnifying glass tilted left",
    "laptop": "Laptop", "robot": "Robot", "loud": "Loudspeaker",
    "money": "Money with wings", "scream": "Face screaming in fear",
    "nerd": "Nerd face", "cool": "Smiling face with sunglasses",
    "melting": "Melting face", "hourglass": "Hourglass done", "cross": "Cross mark",
    "package": "Package", "gift": "Wrapped gift", "cadeau": "Wrapped gift",
    "test-tube": "Test tube", "stopwatch": "Stopwatch", "chrono": "Stopwatch",
    "memo": "Memo", "alarm": "Alarm clock", "target": "Bullseye", "cible": "Bullseye",
    "trophy": "Trophy", "pleading": "Pleading face", "brain": "Brain",
    "cerveau": "Brain", "idea": "Light bulb", "warning": "Warning",
    "siren": "Police car light", "popcorn": "Popcorn", "palette": "Artist palette",
    "laugh": "Face with tears of joy", "wow": "Star-struck", "magic": "Magic wand",
    "tools": "Hammer and wrench", "chart": "Bar chart",
}
_EMOJI_GLYPHS = {
    "\U0001F525": "fire", "\U0001F92F": "mind-blown", "✅": "check",
    "⚡": "zap", "\U0001F440": "eyes", "\U0001F680": "rocket",
    "\U0001F389": "party", "✂": "scissors", "\U0001F3AC": "clap",
    "\U0001F4F1": "phone", "\U0001F634": "sleeping", "\U0001F4AF": "100",
    "\U0001F480": "skull", "\U0001F916": "robot", "\U0001F381": "gift",
}

# Licences a cropped, two-colour print may use. Openverse codes on the left.
OPENVERSE_LICENCES = {"cc0": "CC0 1.0", "pdm": "Public Domain Mark 1.0", "by": "CC BY"}
_COMMONS_FREE = re.compile(r"^(cc0|public domain|pd\b|cc[ -]by[ -]\d|cc[ -]by$)", re.I)
_COMMONS_REFUSED = re.compile(r"\b(sa|nd|nc|gfdl|fair use)\b", re.I)


class AssetError(RuntimeError):
    """One asset could not be had. Never fatal to a render."""


def offline() -> bool:
    return os.environ.get(OFFLINE_ENV, "").strip().lower() in ("1", "true", "yes", "on")


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------

def _check_url(url: str) -> None:
    """Only public HTTPS hosts: a search result must not reach the local network."""
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme != "https" or not host:
        raise AssetError("refused a non-HTTPS address: %s" % url[:120])
    if host == "localhost" or host.endswith((".local", ".internal", ".localhost")):
        raise AssetError("refused a local address: %s" % host)
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return
    if not address.is_global:
        raise AssetError("refused a private address: %s" % host)


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check_url(newurl)
        # An API key belongs to the host it was meant for, not to a redirect.
        following = super().redirect_request(req, fp, code, msg, headers, newurl)
        if following is not None:
            following.headers.pop("Authorization", None)
        return following


def _open(request, timeout):
    """The one place that touches the network. Tests replace it."""
    return urllib.request.build_opener(_CheckedRedirects()).open(request, timeout=timeout)


def fetch(url: str, limit: int, headers: Optional[Dict[str, str]] = None) -> bytes:
    """GET with a timeout, a size cap and a polite retry on a busy server."""
    _check_url(url)
    request = urllib.request.Request(
        url, headers=dict({"User-Agent": USER_AGENT}, **(headers or {})))
    problem = "no answer"
    for attempt in range(RETRIES):
        if attempt:
            time.sleep(1.5 * attempt)
        try:
            with _open(request, TIMEOUT) as response:
                data = response.read(limit + 1)
            if len(data) > limit:
                raise AssetError("%s is larger than %d MB" % (url[:120], limit >> 20))
            return data
        except urllib.error.HTTPError as exc:
            problem = "HTTP %d" % exc.code
            if exc.code not in (429, 500, 502, 503, 504):
                break
        except (urllib.error.URLError, socket.timeout, OSError) as exc:
            problem = str(getattr(exc, "reason", exc))
    raise AssetError("%s: %s" % (urllib.parse.urlsplit(url).hostname, problem))


def _get_json(url: str, headers: Optional[Dict[str, str]] = None) -> Any:
    try:
        return json.loads(fetch(url, MAX_JSON_BYTES, headers).decode("utf-8"))
    except ValueError:
        raise AssetError("%s did not answer with JSON" % urllib.parse.urlsplit(url).hostname)


# --------------------------------------------------------------------------
# Photo search
# --------------------------------------------------------------------------

def _plain(value: Any, limit: int = 160) -> str:
    """Third-party text, as one plain line: tags and control characters gone."""
    text = re.sub(r"<[^>]*>", " ", str(value or ""))
    for entity, char in (("&amp;", "&"), ("&quot;", '"'), ("&#39;", "'"), ("&nbsp;", " ")):
        text = text.replace(entity, char)
    text = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _https(value: Any) -> str:
    text = str(value or "").strip()
    if text.startswith("//"):
        text = "https:" + text
    elif text.startswith("http://"):
        text = "https://" + text[7:]
    return text if text.startswith("https://") and not re.search(r"\s", text) else ""


def _candidate(**fields) -> Dict[str, Any]:
    return fields


def search_openverse(query: str) -> List[Dict[str, Any]]:
    url = "https://api.openverse.org/v1/images/?" + urllib.parse.urlencode({
        "q": query, "license": ",".join(OPENVERSE_LICENCES), "page_size": PAGE_SIZE,
        "mature": "false"})
    found = []
    for item in _get_json(url).get("results") or []:
        licence = OPENVERSE_LICENCES.get(str(item.get("license", "")).lower())
        if not licence or item.get("mature"):
            continue
        author = _plain(item.get("creator"))
        if licence == "CC BY":
            if not author:            # attribution is the whole condition
                continue
            licence = "CC BY %s" % (item.get("license_version") or "")
        found.append(_candidate(
            id="openverse:%s" % item.get("id"), provider="Openverse",
            title=_plain(item.get("title")) or query,
            author=author or "unknown author", author_url=_https(item.get("creator_url")),
            licence=licence.strip(), licence_url=_https(item.get("license_url")),
            source_url=_https(item.get("foreign_landing_url")),
            download_url=_https(item.get("url")),
            preview_url=_https(item.get("thumbnail")),
            width=int(item.get("width") or 0), height=int(item.get("height") or 0)))
    return found


def search_commons(query: str) -> List[Dict[str, Any]]:
    url = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode({
        "action": "query", "format": "json", "generator": "search",
        "gsrsearch": "filetype:bitmap " + query, "gsrnamespace": 6,
        "gsrlimit": PAGE_SIZE, "prop": "imageinfo",
        "iiprop": "url|extmetadata|size|mime", "iiurlwidth": MAX_IMAGE_SIDE})
    pages = list(((_get_json(url).get("query") or {}).get("pages") or {}).values())
    found = []
    for page in sorted(pages, key=lambda item: item.get("index", 0)):
        info = (page.get("imageinfo") or [{}])[0]
        if info.get("mime") not in ("image/jpeg", "image/png"):
            continue
        meta = info.get("extmetadata") or {}

        def value(key: str) -> str:
            return _plain((meta.get(key) or {}).get("value"))

        licence = value("LicenseShortName")
        if not _COMMONS_FREE.match(licence) or _COMMONS_REFUSED.search(licence):
            continue
        author = value("Artist")
        if licence.lower().startswith("cc by") and not author:
            continue
        found.append(_candidate(
            id="commons:%s" % page.get("pageid"), provider="Wikimedia Commons",
            title=_plain(re.sub(r"^File:|\.\w+$", "", str(page.get("title") or ""))),
            author=author or "unknown author", author_url="",
            licence=licence, licence_url=_https(value("LicenseUrl")),
            source_url=_https(info.get("descriptionurl")),
            download_url=_https(info.get("thumburl") or info.get("url")),
            preview_url=_https(info.get("thumburl")),
            width=int(info.get("width") or 0), height=int(info.get("height") or 0)))
    return found


def search_pexels(query: str) -> List[Dict[str, Any]]:
    key = os.environ.get("PEXELS_API_KEY", "").strip()
    if not key:
        raise AssetError("Pexels needs your own free key in PEXELS_API_KEY")
    url = "https://api.pexels.com/v1/search?" + urllib.parse.urlencode(
        {"query": query, "per_page": PAGE_SIZE})
    return [_candidate(
        id="pexels:%s" % item.get("id"), provider="Pexels",
        title=_plain(item.get("alt")) or query, author=_plain(item.get("photographer")),
        author_url=_https(item.get("photographer_url")), licence="Pexels License",
        licence_url="https://www.pexels.com/license/", source_url=_https(item.get("url")),
        download_url=_https((item.get("src") or {}).get("large2x")),
        preview_url=_https((item.get("src") or {}).get("medium")),
        width=int(item.get("width") or 0), height=int(item.get("height") or 0),
    ) for item in _get_json(url, {"Authorization": key}).get("photos") or []]


def search_unsplash(query: str) -> List[Dict[str, Any]]:
    key = os.environ.get("UNSPLASH_ACCESS_KEY", "").strip()
    if not key:
        raise AssetError("Unsplash needs your own free key in UNSPLASH_ACCESS_KEY")
    url = "https://api.unsplash.com/search/photos?" + urllib.parse.urlencode(
        {"query": query, "per_page": PAGE_SIZE, "content_filter": "high"})
    return [_candidate(
        id="unsplash:%s" % item.get("id"), provider="Unsplash",
        title=_plain(item.get("alt_description")) or query,
        author=_plain((item.get("user") or {}).get("name")),
        author_url=_https(((item.get("user") or {}).get("links") or {}).get("html")),
        licence="Unsplash License", licence_url="https://unsplash.com/license",
        source_url=_https((item.get("links") or {}).get("html")),
        download_url=_https((item.get("urls") or {}).get("regular")),
        preview_url=_https((item.get("urls") or {}).get("small")),
        width=int(item.get("width") or 0), height=int(item.get("height") or 0),
    ) for item in _get_json(url, {"Authorization": "Client-ID " + key}).get("results") or []]


SEARCHES = {"openverse": search_openverse, "commons": search_commons,
            "pexels": search_pexels, "unsplash": search_unsplash}


# --------------------------------------------------------------------------
# A product's own pictures
# --------------------------------------------------------------------------

OWNED = "names the product"
MAX_PAGE_BYTES = 6 * 1024 * 1024
MIN_OWNED_SIDE = 120
_NOT_A_PICTURE = re.compile(r"\.(svg|ico|js|css|woff2?)(\?|$)|img\.shields\.io|avatars\.|/badge|//github\.githubassets\.com", re.I)


class _Pictures(html.parser.HTMLParser):
    """The share image, the touch icon, then every picture in reading order."""

    def __init__(self):
        super().__init__()
        self.site, self.title = "", ""
        self.first, self.rest = [], []  # type: List[Tuple[str, str]], List[Tuple[str, str]]

    def handle_starttag(self, tag, attrs):
        data = {key: value or "" for key, value in attrs}
        name = (data.get("property") or data.get("name") or "").lower()
        if tag == "meta" and name in ("og:image", "og:image:url", "twitter:image"):
            self.first.append((data.get("content", ""), "share image"))
        elif tag == "meta" and name == "og:site_name":
            self.site = data.get("content", "")
        elif tag == "meta" and name == "og:title":
            self.title = data.get("content", "")
        elif tag == "link" and "apple-touch-icon" in data.get("rel", ""):
            self.first.append((data.get("href", ""), "icon"))
        elif tag == "img":
            largest = [part.split()[0] for part in data.get("srcset", "").split(", ") if part.strip()]
            self.rest.append((largest[-1] if largest else data.get("src") or data.get("data-src", ""),
                              data.get("alt", "")))
        elif tag == "video" and data.get("poster"):
            self.rest.append((data["poster"], "video poster"))


def page_pictures(page: str) -> List[Dict[str, Any]]:
    """What a product shows of itself on one page, best known first."""
    if not _https(page):
        raise AssetError("a page starts with https://")
    reader = _Pictures()
    reader.feed(fetch(page, MAX_PAGE_BYTES, {"Accept": "text/html"}).decode("utf-8", "replace"))
    host = re.sub(r"^www\.", "", urllib.parse.urlsplit(page).hostname or "")
    owner = _plain(reader.site, 60) or host
    if host == "github.com":            # the repository's owner, not GitHub
        owner = _plain(urllib.parse.urlsplit(page).path.strip("/").split("/")[0], 60) or host
    found, seen = [], set()
    for address, label in reader.first + reader.rest:
        url = _https(urllib.parse.urljoin(page, address.strip()))
        if not url or url in seen or _NOT_A_PICTURE.search(url):
            continue
        seen.add(url)
        found.append(_candidate(
            id="page:%s" % hashlib.sha256(url.encode("utf-8")).hexdigest()[:10],
            provider=host, title=_plain(label, 80) or _plain(reader.title, 80) or host,
            author=owner, author_url="", licence="\u00a9 %s, all rights reserved" % owner,
            licence_scope=OWNED, licence_url="", source_url=page,
            download_url=url, preview_url=url, width=0, height=0))
    if not found:
        raise AssetError("no picture on %s" % page)
    return found


def choose(candidates: List[Dict[str, Any]], pick: Any) -> List[Dict[str, Any]]:
    """By number, by id, or by a piece of the picture's address or description."""
    if pick is None:
        return candidates
    if isinstance(pick, int):
        if pick >= len(candidates):
            raise AssetError("only %d results, no number %d" % (len(candidates), pick))
        return [candidates[pick]]
    exact = [item for item in candidates if item["id"] == pick]
    if not exact and candidates and candidates[0].get("licence_scope") == OWNED:
        exact = [item for item in candidates
                 if pick.lower() in (item["download_url"] + " " + item["title"]).lower()]
    if not exact:
        raise AssetError("image %s is no longer in the results" % pick)
    return exact


def _licensed(item: Dict[str, Any]) -> bool:
    """Require usable provenance and an explicitly supported licence."""
    if not all(isinstance(item.get(key), str) and item[key].strip()
               for key in ('author', 'source_url', 'licence', 'provider')):
        return False
    if not _https(item['source_url']):
        return False
    # A product's own picture, from the page the author named. No licence is claimed.
    if item.get('licence_scope') == OWNED:
        return item['licence'].startswith('\u00a9 ')
    # A logo needs its own licence: the collection's CC0 does not cover a brand.
    if item.get('kind') == 'logo':
        return (item.get('licence_scope') == 'this icon'
                and item['licence'] in LOGO_LICENCES.values())
    return bool(re.fullmatch(
        r'CC0 1\.0|Public Domain(?: Mark 1\.0)?|PD|CC BY [1-4]\.0|'
        r'Pexels License|Unsplash License|MIT', item['licence'], re.I))


def _usable(item: Dict[str, Any]) -> bool:
    return (_licensed(item) and bool(item["download_url"]) and item["width"] >= MIN_IMAGE_WIDTH
            and item["height"] >= MIN_IMAGE_HEIGHT)


def search(query: str, provider: str = "auto") -> List[Dict[str, Any]]:
    """Candidates large enough and free enough to use, best match first.

    A query that finds nothing is retried without its last word, down to two:
    "film editing scissors" has no answer where "film editing" has twenty.
    """
    providers = ["openverse", "commons"] if provider == "auto" else [provider]
    words = query.split()
    problems = []  # type: List[str]
    for count in range(len(words), min(2, len(words)) - 1, -1):
        shorter = " ".join(words[:count])
        for name in providers:
            try:
                # Looked up at call time, so a test can replace one provider.
                found = [item for item in SEARCHES[name](shorter) if _usable(item)]
            except AssetError as exc:
                problems.append(str(exc))
                continue
            if found:
                return [dict(item, matched_query=shorter) for item in found]
    raise AssetError("no freely licensed picture for %r%s" % (
        query, " (%s)" % "; ".join(sorted(set(problems))) if problems else ""))


# --------------------------------------------------------------------------
# The library
# --------------------------------------------------------------------------

def emoji_key(name: str) -> Optional[str]:
    """The canonical alias of an emoji given by name or by glyph."""
    name = name.strip().replace("️", "")
    name = _EMOJI_GLYPHS.get(name, name.lower().replace(" ", "-").replace("_", "-"))
    return name if name in EMOJI else None


def request_of(overlay) -> Optional[Dict[str, Any]]:
    """What an overlay needs from the web, or None."""
    if overlay.kind == "emoji":
        return {"kind": "emoji", "name": EMOJI[emoji_key(overlay.data["name"])]}
    if overlay.kind == "logo":
        return {"kind": "logo", "name": overlay.data["name"]}
    if overlay.kind == "web_image":
        if overlay.data.get("page"):
            return {"kind": "image", "query": overlay.data["query"] or "official",
                    "page": overlay.data["page"], "pick": overlay.data["pick"]}
        return {"kind": "image", "query": overlay.data["query"],
                "provider": overlay.data["provider"], "pick": overlay.data["pick"]}
    return None


def requests_of(plan) -> List[Dict[str, Any]]:
    """Every distinct asset a plan needs, in order of appearance."""
    found = []  # type: List[Dict[str, Any]]
    for scene in list(plan.scenes) + list(plan.hook_variants):
        for overlay in scene.overlays:
            request = request_of(overlay)
            if request and request not in found:
                found.append(request)
    return found


def _slug(text: str) -> str:
    from democut.text import strip_accents
    return re.sub(r"[^a-z0-9]+", "-", strip_accents(text).lower()).strip("-")[:40] or "asset"


def _icon_slug(title: Any) -> str:
    """The slug Simple Icons derives from a title: ``Node.js`` -> ``nodedotjs``."""
    from democut.text import strip_accents
    text = str(title or "").lower()
    for char, name in (("+", "plus"), (".", "dot"), ("&", "and")):
        text = text.replace(char, name)
    return re.sub(r"[^a-z0-9]", "", strip_accents(text))


def _sanitise_svg(data: bytes) -> bytes:
    """Accept a plain drawing, refuse anything that could run or load."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise AssetError("the logo is not UTF-8 SVG")
    if not re.match(r"\s*<svg[\s>]", text) or "<path" not in text:
        raise AssetError("no such logo")
    if re.search(r"<\s*(script|foreignObject|image|use|style|iframe|!)|\son\w+\s*=|href\s*=|url\(",
                 text, re.I):
        raise AssetError("the logo contains more than a drawing")
    return data


class Library(object):
    """The cached assets of one plan: ``<plan directory>/web-assets``."""

    def __init__(self, root, allow_network: bool = True):
        self.root = Path(root)
        self.allow_network = allow_network and not offline()
        self.records = self._load()
        self.warnings = []  # type: List[str]

    @classmethod
    def for_plan(cls, plan, allow_network: bool = True) -> "Library":
        return cls(Path(plan.base_dir) / DIRECTORY, allow_network)

    def _load(self) -> Dict[str, Dict[str, Any]]:
        path = self.root / MANIFEST
        if not path.is_file():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return {item["id"]: item for item in data["assets"]}
        except (ValueError, KeyError, TypeError):
            raise AssetError("%s is not a DemoCut asset list" % path)

    def _save(self) -> None:
        plat.write_text(self.root / MANIFEST, json.dumps(
            {"version": 1, "assets": [self.records[key] for key in sorted(self.records)]},
            indent=2, ensure_ascii=False) + "\n")

    @staticmethod
    def key(request: Dict[str, Any]) -> str:
        if request["kind"] == "image":
            return "image:%s-%s" % (_slug(request["query"]),
                                    cache.content_key(request)[:6])
        return "%s:%s" % (request["kind"], _slug(request["name"]))

    def path(self, record: Dict[str, Any]) -> Path:
        base = bundled.EMOJI_DIR if record.get("bundled") else self.root
        path = (base / record["file"]).resolve()
        if base.resolve() not in path.parents:
            raise AssetError("%s points outside the asset cache" % record["id"])
        return path

    def cached(self, request: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if request["kind"] == "emoji":
            record = bundled_emoji(request["name"])
            if record:
                return record
        record = self.records.get(self.key(request))
        if not record or not _licensed(record):
            return None
        try:
            return record if self.path(record).is_file() else None
        except (AssetError, KeyError, TypeError, ValueError, OSError):
            # A damaged or moved cache is optional input, just like a failed
            # download. Never use an escaping path or abort an offline render.
            self.warnings.append("ignored invalid cached path for %s" % self.key(request))
            return None

    def get(self, request: Dict[str, Any], refresh: bool = False) -> Optional[Dict[str, Any]]:
        """The asset, fetched if needed. None, with a warning, when it cannot be had."""
        record = self.cached(request)
        if record and (not refresh or record.get("bundled")):
            return record
        name = request.get("name") or request.get("query")
        if not self.allow_network:
            if not record:
                self.warnings.append("%s %r is not cached and the network is off: "
                                     "rendered without it" % (request["kind"], name))
            return record
        try:
            fetched = getattr(self, "_fetch_" + request["kind"])(request)
        except (AssetError, ffmpeg.FFmpegError) as exc:
            self.warnings.append("%s %r could not be fetched (%s): %s" % (
                request["kind"], name, str(exc).splitlines()[0],
                "kept the cached copy" if record else "rendered without it"))
            return record
        self.records[fetched["id"]] = fetched
        self._save()
        return fetched

    def ensure(self, plan, refresh: bool = False) -> List[Dict[str, Any]]:
        records = [self.get(request, refresh) for request in requests_of(plan)]
        return [record for record in records if record]

    def _record(self, request: Dict[str, Any], name: str, data: bytes, **fields) -> Dict:
        if not _licensed(dict(fields, kind=request['kind'])):
            raise AssetError('asset has no supported licence or complete provenance')
        self.root.mkdir(parents=True, exist_ok=True)
        plat.write_bytes(self.root / name, data)
        return dict({"id": self.key(request), "kind": request["kind"], "file": name,
                     "sha256": hashlib.sha256(data).hexdigest(),
                     "retrieved": datetime.date.today().isoformat()}, **fields)

    def _fetch_emoji(self, request: Dict[str, Any]) -> Dict[str, Any]:
        name = request["name"]
        url = FLUENT_ROOT + "%s/3D/%s_3d.png" % (
            urllib.parse.quote(name), name.lower().replace(" ", "_"))
        data = fetch(url, MAX_IMAGE_BYTES)
        if not data.startswith(b"\x89PNG"):
            raise AssetError("the emoji is not a PNG")
        return self._record(request, "emoji-%s.png" % _slug(name), data,
                            title="Fluent Emoji: %s" % name, author="Microsoft",
                            licence="MIT", licence_url=FLUENT_PAGE + "/blob/main/LICENSE",
                            source_url=FLUENT_PAGE, provider="Fluent Emoji")

    def _fetch_logo(self, request: Dict[str, Any]) -> Dict[str, Any]:
        """A one-colour logo whose own licence is known to allow this use.

        Most of Simple Icons lists no licence: those marks belong to their
        brand, whose guidelines decide. They are refused here, by name, rather
        than credited to a licence nobody granted.
        """
        slug = request["name"]
        data = _get_json(SIMPLE_ICONS_DATA)
        icons = data.get("icons") if isinstance(data, dict) else data
        entry = next((item for item in icons or [] if isinstance(item, dict)
                      and (item.get("slug") or _icon_slug(item.get("title"))) == slug), None)
        if entry is None:
            raise AssetError("Simple Icons has no %r" % slug)
        title = _plain(entry.get("title"), 60)
        stated = str((entry.get("license") or {}).get("type") or "")
        if stated not in LOGO_LICENCES:
            raise AssetError("%s is %s; ask its brand guidelines and name it in a sticker "
                             "instead" % (title, "under " + stated if stated
                                          else "listed without a licence"))
        drawing = _sanitise_svg(fetch(
            ICONIFY_ROOT + urllib.parse.quote(slug) + ".svg", MAX_SVG_BYTES))
        return self._record(
            request, "logo-%s.svg" % _slug(slug), drawing, title="%s logo" % title,
            author="%s (drawn by Simple Icons)" % title, licence=LOGO_LICENCES[stated],
            licence_scope="this icon",
            licence_url=(_https((entry.get("license") or {}).get("url"))
                         or "https://spdx.org/licenses/%s.html" % stated),
            source_url=_https(entry.get("source")) or SIMPLE_ICONS_PAGE,
            provider="Simple Icons",
            note="a trademark of its owner, shown only to name the tool")

    def _fetch_image(self, request: Dict[str, Any]) -> Dict[str, Any]:
        candidates = choose(page_pictures(request["page"]) if request.get("page")
                            else search(request["query"], request["provider"]), request["pick"])
        problem = AssetError("nothing to download")
        for item in candidates[:4]:
            try:
                return self._download_image(request, item)
            except (AssetError, ffmpeg.FFmpegError) as exc:
                problem = exc
        raise problem

    def _download_image(self, request: Dict[str, Any], item: Dict[str, Any]) -> Dict:
        if not _licensed(item):
            raise AssetError('image has no supported licence or complete provenance')
        raw = fetch(item["download_url"], MAX_IMAGE_BYTES)
        suffix = image_suffix(raw)
        if not suffix:
            raise AssetError("%s is not a JPEG, PNG or WebP" % item["id"])
        self.root.mkdir(parents=True, exist_ok=True)
        owned = item.get("licence_scope") == OWNED   # kept as it is, transparency included
        ending = ".png" if owned else ".jpg"
        name = self.key(request).replace(":", "-") + ending
        source, target = self.root / (".download" + suffix), self.root / (".ready" + ending)
        try:
            source.write_bytes(raw)
            # Re-encoded, so what the browser opens is a file FFmpeg wrote, at
            # a sane size and without the original's metadata.
            ffmpeg.ffmpeg(["-i", str(source), "-vf",
                           "scale='min(%d,iw)':'min(%d,ih)':force_original_aspect_ratio="
                           "decrease:flags=lanczos,format=%s"
                           % (MAX_IMAGE_SIDE, MAX_IMAGE_SIDE, "rgba" if owned else "yuvj420p"),
                           "-frames:v", "1", "-update", "1"]
                          + ([] if owned else ["-q:v", "4"]) + [str(target)])
            size = ffmpeg.probe(target).display_size()
            if owned and min(size) < MIN_OWNED_SIDE:
                raise AssetError("%s is only %d x %d" % (item["id"], size[0], size[1]))
            data = target.read_bytes()
        finally:
            for path in (source, target):
                if path.exists():
                    path.unlink()
        return self._record(
            request, name, data, query=request["query"],
            matched_query=item.get("matched_query", request["query"]),
            origin=item["id"], title=item["title"], author=item["author"],
            author_url=item["author_url"], licence=item["licence"],
            licence_url=item["licence_url"], source_url=item["source_url"],
            provider=item["provider"], width=size[0], height=size[1],
            **({"licence_scope": OWNED, "note": "shown to identify the product; "
                "no affiliation or endorsement"} if owned else
               {"modified": "cropped and printed in two colours by DemoCut"}))


def image_suffix(data: bytes) -> Optional[str]:
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    return None


def collect(page: str, folder: Path) -> List[Dict[str, Any]]:
    """Download what a page shows, for the author to choose from.

    Stills become PNG. An animated GIF becomes an MP4, which a ``capture`` scene can play.
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    kept = []
    for number, item in enumerate(page_pictures(page)):
        source = folder / ".download"
        try:
            raw = fetch(item["download_url"], MAX_IMAGE_BYTES)
            suffix = image_suffix(raw)
            if not suffix:
                continue
            source = folder / (".download" + suffix)
            source.write_bytes(raw)
            size = ffmpeg.probe(source).display_size()
            if min(size) < MIN_OWNED_SIDE:
                continue
            target = folder / ("%02d.%s" % (number, "mp4" if suffix == ".gif" else "png"))
            if suffix == ".gif":
                ffmpeg.ffmpeg(["-i", str(source), "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p",
                               "-c:v", "libx264", "-crf", "16", "-movflags", "+faststart", str(target)])
            else:
                ffmpeg.ffmpeg(["-i", str(source), "-frames:v", "1", "-update", "1", str(target)])
            kept.append(dict(item, number=number, file=target.name, width=size[0], height=size[1]))
        except (AssetError, ffmpeg.FFmpegError):
            continue
        finally:
            if source.exists():
                source.unlink()
    if not kept:
        raise AssetError("no usable picture on %s" % page)
    plat.write_text(folder / "pictures.json", json.dumps(
        {"page": page, "pictures": kept}, indent=2, ensure_ascii=False) + "\n")
    cards = "".join(
        '<figure><%s src="%s"%s><figcaption><b>pick %d</b> %s<br>%d x %d</figcaption></figure>' % (
            "video" if item["file"].endswith("mp4") else "img", item["file"],
            " muted loop autoplay></video" if item["file"].endswith("mp4") else "",
            item["number"], html.escape(item["title"]), item["width"], item["height"]) for item in kept)
    plat.write_text(folder / "index.html", (
        '<!doctype html><meta charset="utf-8"><title>%s</title><style>body{font:16px system-ui;margin:24px;'
        'display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:20px;background:#ddd}'
        'figure{margin:0;background:#fff;padding:10px}img,video{width:100%%;height:200px;object-fit:contain;'
        'background:#bbb}</style>%s') % (html.escape(page), cards))
    return kept


def bundled_emoji(name: str) -> Optional[Dict[str, Any]]:
    """The dozen reactions that ship with DemoCut, so a hook pops offline too."""
    file = "%s_3d.png" % name.lower().replace(" ", "_")
    if not (bundled.EMOJI_DIR / file).is_file():
        return None
    return {"id": "emoji:%s" % _slug(name), "kind": "emoji", "file": file,
            "bundled": True, "title": "Fluent Emoji: %s" % name, "author": "Microsoft",
            "licence": "MIT", "licence_url": FLUENT_PAGE + "/blob/main/LICENSE",
            "source_url": FLUENT_PAGE, "provider": "Fluent Emoji"}


# --------------------------------------------------------------------------
# Credits
# --------------------------------------------------------------------------

def credits(records: Sequence[Dict[str, Any]]) -> List[str]:
    """Markdown credit lines, ready for post.md. One line for all the emoji."""
    lines = []
    for record in records:
        if record["kind"] == "emoji":
            continue
        line = "\"%s\" by %s, %s" % (record["title"], record["author"], record["licence"])
        if record.get("licence_url"):
            line += " (%s)" % record["licence_url"]
        if record.get("source_url"):
            line += ", via %s: %s" % (record["provider"], record["source_url"])
        for key in ("modified", "note"):
            if record.get(key):
                line += " -- %s" % record[key]
        lines.append(line)
    if any(record["kind"] == "emoji" for record in records):
        lines.append("Emoji: Fluent Emoji by Microsoft, MIT (%s)" % FLUENT_PAGE)
    return lines
