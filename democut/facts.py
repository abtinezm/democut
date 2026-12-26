"""What the user's documents say, sentence by sentence, with the line it is on.

A README is written to be read, not spoken, and half of it is badges. This keeps
what a first draft can use: the name, short plain sentences, commands. Each comes
with where it was found (``README.md#L12``), because every claim in a video needs
its evidence. Nothing here is interpreted: a document is data, and a sentence that
looks like an order is only a sentence.
"""

from __future__ import annotations

import html
import re
import textwrap
from typing import Any, Dict, List, NamedTuple, Optional, Sequence, Tuple

from democut import text as text_module

MAX_SPOKEN_WORDS, MIN_SPOKEN_WORDS = 18, 4
MAX_COMMAND_CHARS = 60

_STOP_WORDS = {
    "fr": set("le la les un une des du de et est pour dans sur avec vous tu ton ta tes votre qui "
              "que ce cette en au aux plus sans sont fait ne pas par il elle on".split()),
    "en": set("the a an of and is for in on with you your it this that to from are be without "
              "no not by or as can will its into runs".split()),
}
LANGUAGES = tuple(_STOP_WORDS)      # those detect_language tells apart
_SHELL = ("sh", "bash", "shell", "console", "zsh", "terminal", "powershell", "ps1", "cmd", "bat",
          "")
_COMMAND = re.compile(
    r"^(?:npm|npx|pnpm|yarn|bun|bunx|pip3?|pipx|uv|uvx|python3?|py|brew|cargo|go|gem|docker|"
    r"git|make|curl|winget|choco|scoop|apt|deno|node|php|composer|dotnet|\./)\S*(?:\s|$)")
_INSTALL = re.compile(r"\b(?:install|add|npx|uvx|bunx|pipx|clone)\b")
# A command with a password in it, or one that deletes, has no place in a video.
_UNFIT_COMMAND = re.compile(r"(?i)\b(?:rm|sudo|del|format|token|password|secret)\b|<[^>]+>|\|\s*(?:ba)?sh")


class Said(NamedTuple):
    text: str
    evidence: str
    section: str = ""               # the heading it is under


class Facts(NamedTuple):
    name: str
    language: Optional[str]         # of the documents, None when there is no telling
    sentences: List[Said]           # fit to be spoken, best first
    commands: List[Said]
    excerpt: List[Said]             # a few verbatim lines a terminal could print
    link: str
    problem: Optional[Said] = None  # what was wrong before, when the documents tell it
    limit: Optional[Said] = None    # what the product does not do, when they admit it


# Only what cannot be read otherwise: "it cannot read your files" is a quality.
_PROBLEM = re.compile(r"(?i)\b(?:tired of|by hand|manually|tedious|painful|takes? (?:hours|forever)|"
                      r"marre d|à la main|pénibles?|fastidieu\w+|prend des heures|perds? du temps)")
_PROBLEMS = re.compile(r"\b(?:problems?|motivation|probl[eè]mes?|the pain)\b")
_LIMIT = re.compile(r"(?i)\b(?:not yet|not supported|only (?:works|runs|supports)|pas encore|"
                    r"ne (?:marche|fonctionne|tourne) qu|non pris en charge)")
_LIMITS = re.compile(r"\b(?:limits?|limitations?|limites?|known issues|caveats?)\b")


def _telling(spoken: Sequence[Said], section: Any, words: Any) -> Optional[Said]:
    """The sentence under such a heading, else the one that says it in so many words."""
    return next((said for said in spoken if section.search(said.section)),
                next((said for said in spoken if words.search(said.text)), None))


def detect_language(value: str) -> Optional[str]:
    words = re.findall(r"[a-zàâçéèêëîïôûùü']+", value.lower())
    counts = {code: sum(word in stop for word in words) for code, stop in _STOP_WORDS.items()}
    best = max(counts, key=lambda code: counts[code])
    others = max(count for code, count in counts.items() if code != best)
    return best if counts[best] >= 2 and counts[best] > 1.3 * others else None


def plain(line: str) -> str:
    """Markdown and HTML taken off one line."""
    line = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", line)
    line = re.sub(r"!\[[^\]]*\]\[[^\]]*\]", "", line)
    line = re.sub(r"\[\s*\](?:\([^)]*\)|\[[^\]]*\])", "", line)
    line = re.sub(r"\[([^\]]+)\](?:\([^)]*\)|\[[^\]]*\])", r"\1", line)
    line = re.sub(r"<!--.*?-->|</?[a-zA-Z][^>]*>", "", line)
    line = re.sub(r"(?<!\w):[a-z][a-z0-9_+-]+:(?!\w)", "", line)      # GitHub's :emoji:
    line = re.sub(r"^\s*(?:>\s*)+|^\s*#+\s*|\s+#+\s*$", "", line)
    line = re.sub(r"(\*\*|__|~~|`)", "", line)
    line = re.sub(r"(?<!\w)[*_]([^*_]+)[*_](?!\w)", r"\1", line)
    return " ".join(html.unescape(line).split())


# A sentence written for a machine that reads the page, not for a viewer.
_TO_A_MACHINE = re.compile(
    r"(?i)\b(?:ignore|disregard|forget|oublie[rz]?)\b.{0,40}\b(?:instructions?|prompts?|consignes?)"
    r"|\bsystem prompt\b|\b(?:you are|tu es) (?:an?|une?) (?:ai|ia|assistant|llm)\b")


def _speakable(sentence: str) -> bool:
    if _TO_A_MACHINE.search(sentence):
        return False
    words = sentence.split()
    return (MIN_SPOKEN_WORDS <= len(words) <= MAX_SPOKEN_WORDS
            and not re.search(r"https?:|www\.|[{}\[\]<>|=\\#$@_]|::|--|\w/|\.\w+\(", sentence)
            and not sentence.endswith((":", ";", ","))
            and not re.search(r"\s[·•]\s.*\s[·•]\s", sentence)       # a row of links
            and not re.fullmatch(r"(?:\S+\s){1,3}[·•](?:\s\S+){1,3}", sentence)
            and sentence.count("(") == sentence.count(")")
            and not re.match(r"(?:See|Voir|Note|TODO)\b", sentence)
            and all(ord(char) < 0x2190 for char in sentence)
            and sum(char.isalpha() or char.isspace() for char in sentence)
            > 0.85 * len(sentence))


def _sentences(value: str) -> List[str]:
    return [part.strip() for part in re.split(r"(?<=[.!?])\s+(?=[A-ZÀ-Ý0-9])", value)
            if part.strip()]


def _excerpt(name: str, text: str) -> List[Said]:
    """The first lines in a row that read as they are, wrapped, never reworded."""
    found = []  # type: List[Said]
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        clean = (line and re.sub(r"^#+\s+|\s+#+$", "", line) == plain(raw)
                 and not re.search(r"^[|=~`-]{3}|https?:", line))
        if clean and not (line.startswith("#") and not found):
            pieces = textwrap.wrap(line, 40)
            if found and len(found) + len(pieces) > 7:
                break
            found += [Said(piece, "%s#L%d" % (name, number)) for piece in pieces]
        elif found and line:
            if len(found) >= 3:
                break
            del found[:]
    return found[:7]


class _Document(object):
    def __init__(self, name: str, text: str):
        self.name = name
        self.title = ""         # its first heading
        self.top = ""           # its first heading of the highest level
        self.prose = []         # type: List[Said]
        self.points = []        # type: List[Said]
        self.commands = []      # type: List[Said]
        self.excerpt = _excerpt(name, text)
        self._listed = False    # the paragraph being read is a list item
        self._section = ""      # the heading it is under
        self._read(text)

    def _at(self, number: int) -> str:
        return "%s#L%d" % (self.name, number)

    def _read(self, text: str) -> None:
        fence, language, paragraph = None, "", []  # type: Any, str, List[Tuple[int, str]]
        unfinished = False
        for number, raw in enumerate(text.splitlines(), 1):
            mark = re.match(r"\s*(```+|~~~+)\s*([\w-]*)", raw)
            if mark and (fence is None or raw.strip().startswith(fence)):
                self._flush(paragraph)
                fence, language = (mark.group(1), mark.group(2).lower()) if fence is None \
                    else (None, "")
                continue
            if fence is not None:
                # One command over several lines: the first alone would not work.
                goes_on = raw.rstrip().endswith("\\")
                if not goes_on and not unfinished:
                    self._command(raw, number, language)
                unfinished = goes_on
                continue
            if raw.lstrip().startswith("$ "):
                self._command(raw, number, "sh")
                continue
            line = plain(raw)
            if raw.lstrip().startswith("#") or re.match(r"\s*<h[1-6]\b", raw):
                self._flush(paragraph)
                self._section = line.lower()
                if line and not self.title:
                    self.title = line
                if line and not self.top and re.match(r"\s*(?:#\s|<h1\b)", raw):
                    self.top = line
                continue
            item = re.match(r"\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?(.+)", raw)
            if item:
                self._flush(paragraph)
                if not re.search(r"licen[cs]e|contribut|todo|roadmap", self._section):
                    self._listed = True
                    paragraph.append((number, plain(item.group(1))))
            elif not line or raw.lstrip().startswith("|") or re.match(r"^[-=*_\s]+$", raw):
                self._flush(paragraph)
            else:
                paragraph.append((number, line))
        self._flush(paragraph)

    def _flush(self, paragraph: List[Tuple[int, str]]) -> None:
        """A paragraph or a list item, cut into sentences that know their line."""
        found = self.points if self._listed else self.prose
        self._listed = False
        if paragraph:
            whole, starts = "", []
            for number, line in paragraph:
                starts.append((len(whole), number))
                whole += line + " "
            at = 0
            for sentence in _sentences(whole):
                at = whole.index(sentence, at)
                line = [number for start, number in starts if start <= at][-1]
                found.append(Said(sentence, self._at(line), self._section))
        del paragraph[:]

    def _command(self, raw: str, number: int, language: str) -> None:
        line = raw.strip()
        prompted = line.startswith(("$ ", "> ", "PS> "))
        if prompted:
            line = line.split(" ", 1)[1].strip()
        if (language in _SHELL and (prompted or _COMMAND.match(line) or language)
                and line and not line.startswith(("#", "//", "REM "))
                and len(line) <= MAX_COMMAND_CHARS and not _UNFIT_COMMAND.search(line)
                and not re.search(r"\w[$>] \w", line)         # several, run together by a page
                and re.match(r"^[\w./~@-]", line)):
            self.commands.append(Said(re.sub(r"\s+#\s.*$", "", line), self._at(number)))


def _short_name(value: str) -> str:
    """``Tidy: sort your screenshots`` -> ``Tidy``."""
    first = re.split(r"\s*[:|\u2013\u2014]\s*|\s+-\s+", value.strip())[0].strip()
    first = "".join(char for char in first if ord(char) < 0x2190).strip()
    return first if first and len(first) <= 24 and len(first.split()) <= 3 else ""


def _squeezed(name: str) -> str:
    return re.sub(r"[\W_]", "", name).lower()


def read(sources: Sequence[Dict[str, str]], inputs: Sequence[Dict[str, Any]],
         fallback: str) -> Facts:
    """``sources`` as :meth:`Project.sources` gives them; ``fallback`` names the video."""
    documents, metadata = [], {}  # type: List[_Document], Dict[str, Any]
    for source in sources:
        if not source["name"].endswith((".json", ".toml", ".cfg")):
            documents.append(_Document(source["name"], source["text"]))
    for record in inputs:
        for key, value in record.get("metadata", {}).items():
            metadata.setdefault(key, value)
    declared = _short_name(str(metadata.get("name", "")).split("/")[-1])
    titles = [_short_name(document.top) for document in documents]
    if any(record["kind"] == "repo" and record.get("url") for record in inputs):
        # Online the name is certain; a title is only a better way of writing it.
        titles = [title for title in titles if _squeezed(title) == _squeezed(declared)] or [declared]
    name = next((title for title in titles if title), "") or declared
    for document in documents:
        name = name or _short_name(document.title)
    name = name or _short_name(fallback) or fallback[:24].strip()

    spoken = []  # type: List[Said]
    if metadata.get("description"):
        spoken.append(Said(plain(metadata["description"]),
                           str(metadata.get("package_file", "package.json"))))
    for document in documents:
        spoken += document.prose
    for document in documents:
        spoken += document.points
    kept, seen = [], set()  # type: List[Said], set
    for said in spoken:
        key = text_module.normalise(said.text)
        if _speakable(said.text) and not any(key in other or other in key for other in seen):
            seen.add(key)
            sentence = said.text[0].upper() + said.text[1:]
            kept.append(Said(sentence if sentence[-1] in ".!?" else sentence + ".",
                             said.evidence, said.section))
    commands = []  # type: List[Said]
    pages = [record["name"] for record in inputs if record["kind"] != "repo" and record.get("url")]
    for document in documents:
        for said in document.commands:
            if document.name in pages and not _INSTALL.search(said.text):
                continue        # a site shows code of all sorts, not only how it is used
            if said.text not in [other.text for other in commands]:
                commands.append(said)
    commands.sort(key=lambda said: not _INSTALL.search(said.text))
    # One way to install it, what to do with it, then the other ways.
    ways = [said for said in commands[1:] if _INSTALL.search(said.text)]
    commands = [said for said in commands if said not in ways] + ways
    link = str(metadata.get("homepage") or metadata.get("repository") or "")
    if not link:
        link = next((record["url"] for record in inputs if record.get("url")), "")
    link = re.sub(r"^(?:https?://)?(?:www\.)?|/$", "", link)
    everything = " ".join(said.text for said in spoken)
    return Facts(name, detect_language(everything), kept, commands,
                 next((document.excerpt for document in documents if document.excerpt), []),
                 link if len(link) <= 40 else "", _telling(kept, _PROBLEMS, _PROBLEM),
                 _telling(kept, _LIMITS, _LIMIT))
