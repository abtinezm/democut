"""Escaping helpers, one function per target grammar.

Four different grammars are involved and mixing them up is how injection bugs,
broken accents and "works on my machine" Windows failures happen, so each gets
its own tested function:

``escape_token``      one level of FFmpeg's ``av_get_token`` grammar.
``filter_option``     a value inside a ``-vf`` / ``-filter_complex`` string.
``ass_escape``        text inside an ASS/SSA dialogue line.
``srt_text``          text inside an SRT cue.

On-screen text is never interpolated into a filter string at all: it is written
to a UTF-8 file and passed to ``drawtext`` through ``textfile=`` with
``expansion=none``.

Why ``filter_option`` escapes twice
-----------------------------------
A filtergraph description is tokenised twice before a filter sees an option
value: once by the graph parser (terminators ``[],;``) and once by the option
parser (terminators ``:`` and ``=``). Each pass consumes one layer of quoting,
so a value that must survive intact needs two.
"""

from __future__ import annotations

import re
from pathlib import PurePath, PureWindowsPath

# Characters that force quoting at either tokenisation level.
_SPECIAL = set("\\'\"[],;:= \t\r\n")

_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")


def escape_token(value: str) -> str:
    """Quote a value for one pass of FFmpeg's ``av_get_token``.

    Inside single quotes every character is copied verbatim until the closing
    quote -- including backslashes -- and a literal quote cannot be embedded,
    so it is emitted by closing, escaping, and reopening.
    """
    if value == "":
        return "''"
    return "'" + value.replace("'", "'\\''") + "'"


def filter_option(value: str) -> str:
    """Escape a value for use inside a filtergraph string (two passes)."""
    return escape_token(escape_token(value))


def needs_quoting(value: str) -> bool:
    return any(char in _SPECIAL for char in value)


def filter_path(path, os_name: str = None) -> str:
    """Normalise then escape a filesystem path for a filter option.

    Windows paths are rewritten with forward slashes: libavfilter and libass
    accept them on Windows, and it keeps backslashes out of a grammar where
    they are an escape character. The drive letter is preserved.
    """
    text = str(path)
    looks_windows = (os_name == "win32") or _WINDOWS_DRIVE_RE.match(text) or (
        "\\" in text and "/" not in text
    )
    if looks_windows:
        text = PureWindowsPath(text).as_posix()
    else:
        text = PurePath(text).as_posix() if not text.startswith("./") else text
    return filter_option(text)


def ass_escape(text: str) -> str:
    """Escape text for an ASS dialogue field.

    ``{``/``}`` delimit override blocks and ``\\`` starts an escape, so they are
    neutralised; real line breaks become the ASS hard break ``\\N``.
    """
    text = text.replace("\\", "\u2216")  # set-minus glyph: reads as a backslash
    text = text.replace("{", "(").replace("}", ")")
    text = re.sub(r"\r\n?|\n", r"\\N", text)
    return text


def srt_text(text: str) -> str:
    """Normalise text for an SRT cue: real newlines, no stray markup."""
    text = re.sub(r"\r\n?", "\n", text)
    text = text.replace("<", "\u2039").replace(">", "\u203a")
    return text.strip("\n")


def concat_entry(path) -> str:
    """One line of an FFmpeg concat-demuxer list file.

    The demuxer unescapes ``\\`` + character, so a Windows path must use
    forward slashes here too.
    """
    text = str(path)
    if _WINDOWS_DRIVE_RE.match(text) or ("\\" in text and "/" not in text):
        text = PureWindowsPath(text).as_posix()
    return "file '%s'\n" % text.replace("\\", "\\\\").replace("'", "'\\''")
