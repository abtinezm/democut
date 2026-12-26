"""From an address to material: a public GitHub repository, or a product's page.

Everything is fetched before a project is touched, so an address that leads nowhere
leaves nothing behind. Of a repository: its README, the public fields of its package
file, and a dated sheet of what GitHub says of it (licence, latest release, stars),
where each fact is on a line of its own and can be cited. Of its site: the text, and
pictures taken by a browser of this computer (:mod:`democut.webshot`).

Nothing of a repository is run, installed or cloned. Its README is somebody else's
text: what a reader would not see in it (comments, invisible characters) is removed,
and the rest is material, never an instruction. Its pictures are only taken when its
licence lets anybody reuse them, and the credit follows them to the post.
"""

from __future__ import annotations

import json
import posixpath
import re
import shutil
import tempfile
import urllib.parse
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, NamedTuple, Optional, Tuple

from democut import activity, facts as facts_module, ffmpeg, radar, repo, sniff, web_assets
from democut import webpage, webshot
from democut.project import VISUAL, Project, ProjectError, now

RAW = "https://raw.githubusercontent.com/"
SHEET = "github.json"
# Reuse with a credit is all they ask. A copyleft licence asks more of what contains the
# picture, so its owner is asked instead.
REUSABLE = ("MIT", "MIT-0", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "0BSD", "ISC", "Zlib",
            "BSL-1.0", "Unlicense", "CC0-1.0", "CC-BY-4.0")
MAX_PICTURE = 40 * 1024 * 1024
TAKEN, TRIED, NARROW = 3, 6, 480        # pictures of a README: kept, asked for, pixels
_DECORATION = re.compile(
    r"(?i)logo|badge|icon|avatar|sponsor|contributor|banner|wordmark|favicon|star-?history|qr")
_PICTURE = re.compile(
    r"!\[[^\]]*\]\(\s*<?([^)\s>]+)|<(?:img|video|source)\b[^>]*?\bsrc=[\"']([^\"']+)", re.I)
# Zero width, direction changes, and the "tag" letters no screen shows.
_UNSEEN = re.compile("[​-‏‪-‮⁠-⁤⁦-⁩﻿­"
                     "\U000e0000-\U000e007f]")


class Material(NamedTuple):
    """What an address gave, in a folder that goes away when the project has it."""
    name: str                                   # for the project
    records: List[Tuple[Dict[str, Any], List[Tuple[str, str]]]]     # inputs made of texts
    texts: List[Tuple[str, str, str]]           # text, name, address
    pictures: List[Tuple[Path, str, Dict[str, Any]]]    # file, name, what to keep of it
    notes: List[str]


def repository(url: str) -> str:
    """``owner/name`` when the address is a repository's own page, not one of its files."""
    path = [part for part in urllib.parse.urlsplit(url).path.split("/") if part]
    return radar._of_github(url) if len(path) == 2 or path[2:3] == ["tree"] else ""


@contextmanager
def gathered(url: str, site: bool = True) -> Iterator[Material]:
    """Reads ``url``. ``site``: also read and photograph the product's page."""
    url = url.strip()
    webpage._check(url)
    folder = Path(tempfile.mkdtemp(prefix="democut-link-"))
    try:
        name = repository(url)
        yield _repository(name, folder, site) if name else _page(url, folder)
    finally:
        shutil.rmtree(str(folder), ignore_errors=True)


def put(project: Project, material: Material) -> List[Dict[str, Any]]:
    """Into the project: the words first, then what can be shown."""
    added = [project.add_documents(record, files) for record, files in material.records]
    added += [project.add_text(text, name, url) for text, name, url in material.texts]
    for path, name, about in material.pictures:
        try:
            added.append(project.add_picture(path, name, about))
        except ProjectError as exc:
            material.notes.extend(exc.problems)
    return added


# --------------------------------------------------------------------------
# A repository
# --------------------------------------------------------------------------

def _raw(name: str, path: str, limit: int = repo.MAX_FILE) -> bytes:
    return web_assets.fetch(RAW + urllib.parse.quote("%s/HEAD/%s" % (name, path)), limit)


def visible(text: str) -> str:
    """What a reader sees of a README, every line still at its number."""
    text = re.sub(r"<!--.*?(?:-->|\Z)", lambda found: "\n" * found.group(0).count("\n"),
                  text.replace("\r\n", "\n"), flags=re.S)
    return _UNSEEN.sub("", text)


def _texts(name: str, listing: List[Dict[str, Any]]) -> Tuple[List[Tuple[str, str]], Dict[str, Any]]:
    """The README and the public fields of the package file, as :func:`repo.scan` gives them."""
    names = [str(item.get("name")) for item in listing if item.get("type") in ("file", "symlink")]
    readmes = sorted((item for item in names if re.match(r"(?i)readme(\.(md|markdown|rst|txt))?$", item)),
                     key=lambda item: (not item.lower().endswith(".md"), len(item)))
    if not readmes and "docs" not in names:
        # GitHub also shows the one of these folders.
        readmes = [".github/README.md", "docs/README.md"]
    files, metadata = [], {}  # type: List[Tuple[str, str]], Dict[str, Any]
    for path in readmes[:2]:
        try:
            text = visible(sniff.decode(_raw(name, path)) or "")
        except web_assets.AssetError:
            continue
        if text.strip():
            files.append((path, text[:webpage.MAX_CHARS]))
            break
    for path in repo.PACKAGES:
        if path not in names:
            continue
        try:
            found = repo._package(path, sniff.decode(_raw(name, path)) or "")
        except web_assets.AssetError:
            continue
        if not re.search(r"[1-9]", found.get("version", "1")):      # never given one
            found.pop("version")
        if found:
            files.append((path, json.dumps(found, indent=2, ensure_ascii=False) + "\n"))
            for key, value in found.items():
                metadata.setdefault(key, value)
    return files, metadata


def _release(name: str) -> Tuple[str, str]:
    """The latest version and its day, both empty for a repository that has none."""
    try:
        found = radar._ask("%s/repos/%s/releases/latest" % (radar.GITHUB, name))
        return web_assets._plain(found.get("tag_name"), 60), str(found.get("published_at"))[:10]
    except (web_assets.AssetError, AttributeError):
        return "", ""


def _shown(readme: str, text: str, name: str) -> List[str]:
    """The repository's own pictures and recordings, in the order its README shows them."""
    found = []  # type: List[str]
    owner = name.lower()
    for match in _PICTURE.finditer(text):
        where = urllib.parse.unquote((match.group(1) or match.group(2)).split("?")[0].split("#")[0])
        parts = urllib.parse.urlsplit(where)
        if parts.scheme or where.startswith("//"):
            path = parts.path.strip("/").split("/")
            if "/".join(path[:2]).lower() != owner:
                continue
            if parts.hostname == "raw.githubusercontent.com" and len(path) > 3:
                where = "/".join(path[5:] if path[2:4] == ["refs", "heads"] else path[3:])
            elif parts.hostname == "github.com" and path[2:3] in (["blob"], ["raw"]):
                where = "/".join(path[4:])
            else:
                continue
        elif where.startswith("/"):
            where = where.strip("/")
        else:
            where = posixpath.normpath(posixpath.join(posixpath.dirname(readme), where))
        if (where.lower().endswith(repo.MEDIA) and not where.startswith("..")
                and where not in found):
            found.append(where)
    return found[:repo.MAX_MEDIA]


def _repository(name: str, folder: Path, site: bool) -> Material:
    activity.stage(0.0, 0.3, "reading %s on GitHub" % name)
    notes = []      # type: List[str]
    address = "https://github.com/" + name
    try:
        facts = radar._ask("%s/repos/%s" % (radar.GITHUB, name))
        name = str(facts["full_name"]) if radar.NAME.match(str(facts["full_name"])) else name
        listing = radar._ask("%s/repos/%s/contents" % (radar.GITHUB, name))
        listing = listing if isinstance(listing, list) else []
    except (web_assets.AssetError, KeyError, TypeError) as exc:
        if str(exc).endswith("HTTP 404"):
            raise ProjectError("%s: there is no public repository there" % address)
        # Its README is not behind the limit of the API.
        page = webpage.read(address)
        notes.append("GitHub did not give the licence, the version or the stars (%s): check the "
                     "licence before showing a picture of this repository" % exc)
        record = {"name": name.split("/")[1], "url": address, "metadata": {}, "media_found": []}
        return Material(record["name"], [(record, [("README.md", visible(page.text))])], [], [],
                        notes)
    address = "https://github.com/" + name
    known = radar._repo(dict(facts, archived=False, fork=False, disabled=False)) or {}
    known["about"] = facts_module.plain(known["about"])
    version, released = _release(name)
    files, metadata = _texts(name, listing)
    today = now()[:10]
    sheet = {
        "address": address, "description": known["about"],
        "licence": known["licence"] or ("unclear" if known["licence_unclear"] else "none"),
        "latest_release": version, "released": released, "stars": known["stars"],
        "stars_read_on": today, "language": known["language"], "created": known["created"],
        "site": known["site"]}
    files.append((SHEET, json.dumps({key: value for key, value in sheet.items() if value != ""},
                                    indent=2, ensure_ascii=False) + "\n"))
    # GitHub's sentence is the one kept up to date.
    metadata.update({key: value for key, value in (
        ("name", name.split("/")[1]), ("description", known["about"]), ("version", version),
        ("license", known["licence"]), ("homepage", known["site"]), ("repository", address),
        ("package_file", SHEET), ("read_on", today)) if value})
    if facts.get("archived"):
        notes.append("%s is archived: its author no longer maintains it" % name)
    if facts.get("fork"):
        parent = web_assets._plain((facts.get("parent") or {}).get("full_name"), 120)
        notes.append("%s is a copy of %s: show the original, or say what this one changes"
                     % (name, parent or "another repository"))
    if known["licence_unclear"]:
        notes.append("%s has a licence of its own: read it before showing it" % name)
    elif not known["licence"]:
        notes.append("%s has no licence: ask its author before showing their work" % name)
    if len(files) == 1:
        notes.append("%s has no README that could be read" % name)
    readme = next((item for item in files if re.match(r"(?i)(.*/)?readme", item[0])), None)
    record = {"name": name.split("/")[1], "url": address, "metadata": metadata,
              "media_found": _shown(readme[0], readme[1], name) if readme else []}
    texts, pictures = [], []    # type: List[Tuple[str, str, str]], List[Any]
    if site and known["site"]:
        activity.stage(0.3, 0.8, "looking at %s" % urllib.parse.urlsplit(known["site"]).hostname)
        texts, pictures = _look(known["site"], folder, notes)
    activity.stage(0.8, 1.0, "taking the pictures of the README")
    shown = _pictures(record, folder, notes)
    # A manual is a table of contents: what the README shows says more, and comes first.
    pictures = shown + pictures[:1] if shown and manual(known["site"]) else pictures + shown
    if not pictures:
        notes.append("nothing of %s can be shown yet: install it and film it" % name)
    return Material(record["name"], [(record, files)], texts, pictures, notes)


def manual(url: str) -> bool:
    """Whether that address is a documentation, by its look: docs.x.dev, x.readthedocs.io, x.dev/docs."""
    at = urllib.parse.urlsplit(url)
    return bool(re.search(r"(?i)^(docs?|documentation|wiki)\.|\.readthedocs\.(io|org)$|^docs\.rs$",
                          at.hostname or "")
                or re.match(r"(?i)/([a-z-]{2,5}/)?(docs?|documentation|manual)(/|$)", at.path))


def _pictures(record: Dict[str, Any], folder: Path, notes: List[str]) -> List[Any]:
    """The first few of a README that show something, when the licence allows it."""
    wanted = [path for path in record["media_found"] if not _DECORATION.search(path)]
    if not wanted:
        return []
    if record["metadata"].get("license") not in REUSABLE:
        notes.append("the pictures of its README were left there: its licence does not simply "
                     "allow it. Film it yourself, or ask the author")
        return []
    taken = []  # type: List[Any]
    for path in wanted[:TRIED]:
        if len(taken) == TAKEN:
            break
        activity.stage(0.8, 1.0, "taking the pictures of the README")
        try:
            found, about = picture(record, path, folder)
        except ProjectError:
            continue
        size = ffmpeg.probe(found).display_size()
        if not size or max(size) < NARROW or max(size) > 6 * min(size):
            continue
        taken.append((found, posixpath.basename(path), about))
    return taken


def picture(record: Dict[str, Any], path: str, folder: Path) -> Tuple[Path, Dict[str, Any]]:
    """One picture of a repository read online: the file, and the credit it owes."""
    licence = record.get("metadata", {}).get("license", "")
    if licence not in REUSABLE:
        raise ProjectError("%s: the licence of %s (%s) does not simply allow it. Film it "
                           "yourself, or ask the author" % (path, record["name"],
                                                            licence or "none"))
    if web_assets.offline():
        raise ProjectError("DEMOCUT_OFFLINE is set: %s is not fetched" % path)
    name = radar._of_github(record["url"])
    try:
        data = _raw(name, path, MAX_PICTURE)
    except web_assets.AssetError as exc:
        raise ProjectError("%s: %s" % (path, exc))
    target = folder / ("%d-%s" % (len(list(folder.iterdir())), re.sub(
        r"[^\w.-]", "-", posixpath.basename(path))))
    target.write_bytes(data)
    if sniff.sniff(target).kind not in VISUAL:
        raise ProjectError("%s: this is not a picture or a recording" % path)
    return target, {"url": "%s/blob/HEAD/%s" % (record["url"], path),
                    "credit": "%s, %s, %s" % (name, licence, record["url"])}


# --------------------------------------------------------------------------
# A product's page
# --------------------------------------------------------------------------

_VIEWS = {"phone": "%s-phone", "phone-2": "%s-phone-lower", "desktop": "%s-desktop"}


def _look(url: str, folder: Path, notes: List[str]) -> Tuple[List[Tuple[str, str, str]], List[Any]]:
    """``(texts, pictures)`` of a page. What cannot be had becomes a note."""
    host = re.sub(r"^www\.", "", urllib.parse.urlsplit(url).hostname or "site")
    page, problem = None, ""  # type: Optional[webpage.Page], str
    try:
        page = webpage.read(url)
    except webpage.PageError as exc:
        problem = str(exc)
    if web_assets.offline():
        return [], []
    try:
        seen = webshot.take(url, folder)
    except (webshot.NoPicture, webpage.PageError) as exc:
        notes.append("%s: %s" % (host, exc))
        seen = webshot.Seen({}, "", "")
    if page is None and len(seen.text.strip()) >= 40:
        # Drawn by a script: the browser has read it.
        title = web_assets._plain(seen.title, 120)
        page = webpage.Page(url, host, ("# %s\n\n" % title if title else "") + seen.text)
    if page is None:
        notes.append("%s: %s" % (host, problem))
    texts = [(visible(page.text), host + ".md", url)] if page else []
    stem = host.replace(".", "-")
    return texts, [(path, _VIEWS[view] % stem + ".png", {"url": url, "seen_on": now()[:10]})
                   for view, path in seen.pictures.items()]


def _page(url: str, folder: Path) -> Material:
    host = re.sub(r"^www\.", "", urllib.parse.urlsplit(url).hostname or "")
    if web_assets.offline():
        raise ProjectError("DEMOCUT_OFFLINE is set: no page is fetched")
    activity.stage(0.0, 1.0, "looking at %s" % host)
    notes = []      # type: List[str]
    texts, pictures = _look(url, folder, notes)
    if not texts and not pictures:
        raise ProjectError(notes or ["%s: nothing could be read there" % host])
    title = re.match(r"# (.+)", texts[0][0]) if texts else None
    # "Bun — A fast runtime": the name comes first.
    name = re.split(r"\s+[|—–·:-]\s+|:\s", title.group(1))[0].strip() if title else ""
    return Material(name if 0 < len(name) <= 30 else host.split(".")[0].capitalize(), [], texts,
                    pictures, notes)
