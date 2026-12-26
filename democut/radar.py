"""What to show this week: young repositories on the rise, and how filmable they are.

    python -m democut radar
    python -m democut radar --topic cli

Two public sources that need no key: GitHub's API (search, star history,
contributors) and Hacker News' search, for the repositories people presented there.
GitHub allows 60 requests an hour without a key, so a list is kept for a day and
details are asked only for what is shown. GitHub's Trending page is not read: it has
no API, and Product Hunt's forbids commercial use.

Stars can be bought. Nothing here says that somebody did: the numbers that are hard
to buy (contributors, issues, a discussion) stand beside them, and a repository with
many stars and nothing else is marked.

Everything read is somebody else's text: one plain line, never an instruction.
"""

from __future__ import annotations

import concurrent.futures
import datetime
import json
import math
import re
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional

from democut import platform_support as plat
from democut import web_assets
from democut.project import ProjectError, _FileLock, now

FOLDER, FILE = ".radar", "radar.json"
FRESH = 24 * 3600               # seconds a list and a repository's details are kept
YOUNG = 14                      # days
TALKED = 60                     # days: a discussion older than this is about something else
MIN_STARS, MIN_STARS_ON_TOPIC, MIN_POINTS = 300, 30, 40
MAX_COUNT, MAX_TOPIC, MAX_SEARCHES, MAX_LOOKUPS = 20, 60, 8, 10
MANY = 100                      # contributors: counted up to here

KEEP, REFUSE, FORGET = DECISIONS = ("keep", "refuse", "forget")
EASY, MEDIUM, HARD = EASES = ("easy", "medium", "hard")
PLACES = ("terminal", "browser", "phone", "desktop", "unclear", "nothing")
NO_LICENCE, UNCLEAR_LICENCE, ALONE, QUIET = WARNINGS = (
    "no_licence", "unclear_licence", "one_contributor", "stars_only")

GITHUB, HN = "https://api.github.com", "https://hn.algolia.com/api/v1/search"
_ACCEPT = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
NAME = re.compile(r"^[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}$")

# Never proposed: adult content, piracy, and ways around a protection.
_LEFT_OUT = re.compile(
    r"\b(nsfw|uncensored|18\+|adults?[ -](only|content|video)|content for adults|futa\w*|hentai|porn\w*|"
    r"ai[ -]?(girl|waifu|girlfriend)s?|nudify|undress|jail ?break\w*|crack(ed|s)?|keygen|warez|"
    r"pirat(e|ed|ing)|aimbot|cheats?|wallhack|permasign\w*|fairplay|activator|casino|betting|"
    r"stealer|phishing|ransomware|bypass\w*|refusals?|anna.s archive)\b|18\+|破甲|破解", re.I)

# What there is to film, the first that matches.
_KINDS = (
    ("nothing", HARD, r"awesome|curated|prompts?|dataset|weights|foundation model|"
                      r"multimodal model|paper|knowledge base|cookbook|roadmap|interview|"
                      r"esp32\S*|firmware|raspberry|pcb|hardware|driver|kernel|bootloader|jepa"),
    ("terminal", EASY, r"cli|tui|terminal|command[- ]line|shell|claude[- ]code|codex|agent[- ]skills?|"
                       r"git|ssh"),
    ("browser", EASY, r"web ?app|browser|webgl|webgpu|three\.?js|website|playground|online|css|"
                      r"react|dashboard|editor|self[- ]hosted"),
    ("phone", MEDIUM, r"ios|android|iphone|ipad"),
    ("desktop", MEDIUM, r"desktop|macos|windows|linux|menu ?bar|swiftui|electron|tauri|app|game"),
    ("nothing", HARD, r"library|framework|sdk|compiler|language|engine|runtime|protocol|api|model"),
)
_KINDS = tuple((place, ease, re.compile(r"(?<![\w-])(%s)(?!\w)" % words, re.I))
               for place, ease, words in _KINDS)


def filming(repo: Dict[str, Any]) -> Dict[str, str]:
    """Where it would be filmed and how hard that is, guessed from its own words."""
    page = repo["site"] and repo["language"] in ("JavaScript", "TypeScript", "HTML")
    # Its sentence says what it is; topics are chosen to be found.
    for said in (repo["name"].split("/")[1] + " " + repo["about"], " ".join(repo["topics"])):
        for place, ease, words in _KINDS:
            if words.search(said.replace("_", " ")):
                # A page that is already online needs nothing installed.
                if place == "desktop" and page:
                    return {"place": "browser", "ease": EASY}
                return {"place": place, "ease": ease}
    if page:
        return {"place": "browser", "ease": EASY}
    return {"place": "unclear", "ease": MEDIUM}


def _repo(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """What is kept of GitHub's description of a repository."""
    name = str(item.get("full_name") or "")
    if not NAME.match(name) or item.get("archived") or item.get("fork") or item.get("disabled"):
        return None
    site = web_assets._https(item.get("homepage"))
    host = urllib.parse.urlsplit(site).hostname or ""
    if host in ("github.com", "x.com", "twitter.com", "t.me", "discord.gg"):
        site = ""
    licence = (item.get("license") or {}).get("spdx_id") or ""
    return {
        "name": name, "url": "https://github.com/" + name,
        "about": web_assets._plain(item.get("description"), 220), "site": site[:300],
        "licence": "" if licence == "NOASSERTION" else web_assets._plain(licence, 40),
        "licence_unclear": licence == "NOASSERTION",
        "language": web_assets._plain(item.get("language"), 30),
        "topics": [web_assets._plain(topic, 40) for topic in (item.get("topics") or [])[:12]],
        "created": str(item.get("created_at") or "")[:10],
        "stars": int(item.get("stargazers_count") or 0),
        "forks": int(item.get("forks_count") or 0),
        "issues": int(item.get("open_issues_count") or 0), "hn": None}


def proper(repo: Dict[str, Any]) -> bool:
    return not _LEFT_OUT.search(" ".join(
        [repo["name"].replace("-", " "), repo["about"]]
        + [topic.replace("-", " ") for topic in repo["topics"]]))


def _talk(hit: Dict[str, Any]) -> Dict[str, Any]:
    return {"points": int(hit.get("points") or 0), "comments": int(hit.get("num_comments") or 0),
            "url": "https://news.ycombinator.com/item?id=%d" % int(hit.get("objectID") or 0)}


def _of_github(url: Any) -> str:
    """The repository an address is about, or an empty text."""
    parts = urllib.parse.urlsplit(str(url or ""))
    if (parts.hostname or "").lower() not in ("github.com", "www.github.com"):
        return ""
    name = "/".join(parts.path.strip("/").split("/")[:2])
    name = name[:-4] if name.endswith(".git") else name
    return name if NAME.match(name) else ""


def _ask(url: str) -> Any:
    if web_assets.offline():
        raise web_assets.AssetError("DEMOCUT_OFFLINE is set")
    try:
        return web_assets._get_json(url, _ACCEPT if url.startswith(GITHUB) else None)
    except web_assets.AssetError as exc:
        if url.startswith(GITHUB) and re.search(r"HTTP (403|429)$", str(exc)):
            raise web_assets.AssetError(
                "GitHub's hourly limit is reached: try again in an hour") from exc
        raise


def _several(work, items) -> List[Any]:
    """The answers in order, None where one failed."""
    def quietly(item):
        try:
            return work(item)
        except (web_assets.AssetError, KeyError, TypeError, ValueError, AttributeError):
            return None
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        return list(pool.map(quietly, items))


def search(topic: str = "") -> List[Dict[str, Any]]:
    """Every candidate, before anybody chose: GitHub's most starred, and Show HN's."""
    today = datetime.datetime.now(datetime.timezone.utc)
    since = today - datetime.timedelta(days=YOUNG)
    found = _ask(GITHUB + "/search/repositories?" + urllib.parse.urlencode({
        "q": " ".join(part for part in (topic, "created:>%s" % since.date().isoformat(), "stars:>%d" % (
            MIN_STARS_ON_TOPIC if topic else MIN_STARS)) if part),
        "sort": "stars", "per_page": 100}))
    repos = {}      # type: Dict[str, Dict[str, Any]]
    for item in found.get("items") or []:
        repo = _repo(item)
        if repo:
            repos[repo["name"].lower()] = repo
    try:
        shown = _ask(HN + "?" + urllib.parse.urlencode({
            "tags": "show_hn", "query": topic, "hitsPerPage": 100, "numericFilters":
            "created_at_i>%d,points>%d" % (since.timestamp(), MIN_POINTS)})).get("hits") or []
    except web_assets.AssetError:
        shown = []
    talks = {_of_github(hit.get("url")): _talk(hit) for hit in reversed(shown)}
    talks.pop("", None)
    unknown = [name for name in talks if name.lower() not in repos][:MAX_LOOKUPS]
    for repo in _several(lambda name: _repo(_ask(GITHUB + "/repos/" + name)), unknown):
        if repo:
            repos[repo["name"].lower()] = repo
    for name, talk in talks.items():
        if name.lower() in repos:
            repos[name.lower()]["hn"] = talk
    return list(repos.values())


def _week(history: Any) -> int:
    """Stars of the last seven days, from GitHub's weeks of days."""
    today = datetime.datetime.now(datetime.timezone.utc).date()
    total = 0
    for week in history:
        first = datetime.datetime.fromtimestamp(int(week["week"]), datetime.timezone.utc).date()
        for number, count in enumerate(week["days"]):
            if 0 <= (today - first).days - number < 7:
                total += int(count)
    return total


def details(repo: Dict[str, Any]) -> Dict[str, Any]:
    """What tells a real rise from a number: three questions about one repository."""
    root = GITHUB + "/repos/" + repo["name"]

    def talk(_):
        hits = _ask(HN + "?" + urllib.parse.urlencode({
            "tags": "story", "query": repo["name"], "restrictSearchableAttributes": "url",
            "numericFilters": "created_at_i>%d" % (time.time() - TALKED * 86400),
            "hitsPerPage": 20})).get("hits") or []
        about = [_talk(hit) for hit in hits
                 if _of_github(hit.get("url")).lower() == repo["name"].lower()]
        return max(about, key=lambda item: item["points"]) if about else {}
    asked = (lambda _: _week(_ask(root + "/stargazers/history")),
             lambda _: len(_ask(root + "/contributors?anon=1&per_page=%d" % MANY)), talk)
    week, people, said = _several(lambda work: work(None), asked)
    return {"week": week, "contributors": people, "hn": said or repo["hn"],
            "complete": None not in (week, people, said)}


def warnings(repo: Dict[str, Any]) -> List[str]:
    found = []
    if not repo["licence"]:
        found.append(UNCLEAR_LICENCE if repo["licence_unclear"] else NO_LICENCE)
    if repo.get("contributors") == 1:
        found.append(ALONE)
    # One fork for ten to twenty stars is usual; the rest is what people leave behind.
    if repo["stars"] >= 500 and not repo.get("hn") and (
            repo["forks"] * 100 < repo["stars"]
            or (repo["issues"] <= 3 and (repo.get("contributors") or 9) <= 1)):
        found.append(QUIET)
    return found


def score(repo: Dict[str, Any]) -> float:
    """How good a subject: rising, discussed, easy to film, free to show."""
    week = repo.get("week")
    points = math.log10(1 + (repo["stars"] if week is None else week))
    points += 0.8 * math.log10(1 + (repo["hn"] or {}).get("points", 0))
    points += {EASY: 1.2, MEDIUM: 0.4, HARD: -1.5}[filming(repo)["ease"]]
    said = warnings(repo)
    points -= 1.0 * (NO_LICENCE in said) + 0.4 * (UNCLEAR_LICENCE in said) + 1.5 * (QUIET in said)
    # Its screens are probably not in a language this audience reads.
    foreign = sum(1 for char in repo["about"] if ord(char) > 0x2E80)
    return points - (1.0 if foreign * 5 > len(repo["about"]) or not repo["about"] else 0.0)


def _age(at: str) -> float:
    made = datetime.datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ")
    return (datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) - made).total_seconds()


class Radar(object):
    """The lists of the day and what was decided, under one store of projects."""

    def __init__(self, store):
        self.store = store
        self.path = Path(store.root) / FOLDER / FILE

    def _read(self) -> Dict[str, Any]:
        try:
            kept = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            kept = {}
        return {key: kept.get(key) or {} for key in ("searches", "details", "judged")}

    def _change(self, change) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with _FileLock(self.path.parent / ".lock"):
            kept = self._read()
            change(kept)
            plat.write_text(self.path, json.dumps(kept, indent=1, ensure_ascii=False) + "\n")

    def treated(self) -> Dict[str, str]:
        """Repositories a project is already about."""
        found = {}
        for project in self.store.list():
            for record in project.data.get("inputs", []):
                name = _of_github(record.get("url")).lower()
                if name:
                    found[name] = project.id
        return found

    def find(self, topic: str = "", count: int = 10, again: bool = False,
             ask: bool = True) -> Dict[str, Any]:
        """The best subjects nobody settled. ``ask`` False never touches the network."""
        topic = " ".join(re.sub(r"[^\w .#+-]", " ", topic).split()).lower()[:MAX_TOPIC]
        kept, notes = self._read(), []
        listed = kept["searches"].get(topic)
        if ask and (again or not listed or _age(listed["at"]) > FRESH):
            try:
                listed = {"at": now(), "repos": search(topic)}
            except web_assets.AssetError as exc:
                if not listed:
                    raise ProjectError("the radar could not look: %s" % exc)
                notes.append("%s. This is the list of %s" % (exc, listed["at"][:10]))
            else:
                self._change(lambda kept: _remember(kept["searches"], topic, listed))
        if not listed:
            return {"at": None, "subjects": [], "left_out": 0, "notes": notes}
        settled = set(kept["judged"]) | set(self.treated())
        proposed = [repo for repo in listed["repos"] if proper(repo)]
        left = sorted((repo for repo in proposed if repo["name"].lower() not in settled),
                      key=score, reverse=True)
        chosen = left[:count]
        if ask:
            old = [repo for repo in chosen if not self._known(kept, repo, again)]
            fresh = {repo["name"].lower(): dict(seen, at=now())
                     for repo, seen in zip(old, _several(details, old)) if seen}
            kept["details"].update(fresh)
            if fresh:
                self._change(lambda kept: _details(kept, fresh))
        if any(not (kept["details"].get(repo["name"].lower()) or {}).get("complete")
               for repo in chosen):
            notes.append("some numbers are missing: a service did not answer, or GitHub's "
                         "hourly limit is reached")
        subjects = [self._shown(kept, repo) for repo in chosen]
        subjects.sort(key=lambda repo: repo.pop("score"), reverse=True)
        return {"at": listed["at"], "subjects": subjects,
                "left_out": len(listed["repos"]) - len(proposed), "notes": notes}

    @staticmethod
    def _known(kept, repo, again) -> bool:
        seen = kept["details"].get(repo["name"].lower())
        return bool(seen and not again and _age(seen["at"]) < FRESH)

    @staticmethod
    def _shown(kept, repo) -> Dict[str, Any]:
        seen = kept["details"].get(repo["name"].lower()) or {}
        whole = dict(repo, week=seen.get("week"), contributors=seen.get("contributors"),
                     hn=seen.get("hn") or repo["hn"])
        shown = {key: whole[key] for key in (
            "name", "url", "about", "site", "licence", "language", "created", "stars", "week",
            "forks", "issues", "contributors", "hn")}
        return dict(shown, film=filming(repo), warnings=warnings(whole), score=score(whole))

    def judge(self, name: str, decision: str) -> None:
        """Keep a subject for later, refuse it for good, or forget what was said."""
        if not NAME.match(name):
            raise ProjectError("repo: expected owner/name, got %r" % name[:80])
        kept = self._read()
        known = next((repo for listed in kept["searches"].values() for repo in listed["repos"]
                      if repo["name"].lower() == name.lower()), None)
        if known is None and name.lower() not in kept["judged"]:
            raise ProjectError("no subject %r in the last lists" % name, "not_found")

        def change(kept):
            if decision == FORGET:
                kept["judged"].pop(name.lower(), None)
            else:
                subject = kept["judged"].get(name.lower(), {}).get("subject") \
                    or self._shown(kept, known)
                subject.pop("score", None)
                kept["judged"][name.lower()] = {"decision": decision, "at": now(),
                                                "subject": subject}
        self._change(change)

    def kept(self) -> List[Dict[str, Any]]:
        """Subjects somebody kept, the last first, with the project made of each."""
        treated = self.treated()
        found = [item for item in self._read()["judged"].values() if item["decision"] == KEEP]
        return [dict(item["subject"], project=treated.get(item["subject"]["name"].lower()))
                for item in sorted(found, key=lambda item: item["at"], reverse=True)]


def _remember(searches, topic, listed) -> None:
    searches[topic] = listed
    for old in sorted(searches, key=lambda key: searches[key]["at"])[:-MAX_SEARCHES]:
        del searches[old]


def _details(kept, fresh) -> None:
    kept["details"].update(fresh)
    kept["details"] = {name: seen for name, seen in kept["details"].items()
                       if _age(seen["at"]) < 7 * FRESH}
