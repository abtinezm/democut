"""What a file is, from what is in it. The extension is only a hint.

A screen recording saved as ``demo.bin`` is still a recording, and a program
renamed ``shot.png`` is not a picture. The first bytes give the family; for
containers that may hold sound, pictures or both, FFmpeg settles it.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import NamedTuple, Optional

HEAD = 4096

IMAGE, VIDEO, GIF, AUDIO, TEXT, MARKDOWN = "image", "video", "gif", "audio", "text", "markdown"
KINDS = (IMAGE, VIDEO, GIF, AUDIO, TEXT, MARKDOWN)

MEDIA_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".mp4", ".mov", ".m4v",
                  ".webm", ".mkv", ".avi", ".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac")


class Sniffed(NamedTuple):
    kind: Optional[str]     # None: DemoCut cannot use this file
    suffix: str             # the extension its content deserves
    mime: str
    reason: str = ""        # why not, when kind is None
    ambiguous: bool = False  # a container: ask FFmpeg what it holds


_STILL_BRANDS = (b"heic", b"heix", b"mif1", b"msf1", b"hevc", b"avif", b"avis")


def _refused(reason: str) -> Sniffed:
    return Sniffed(None, "", "application/octet-stream", reason)


def head_of(path) -> bytes:
    with open(str(path), "rb") as handle:
        return handle.read(HEAD)


def sniff_bytes(head: bytes, name: str = "") -> Sniffed:
    """Judge the first bytes of a file. ``name`` only breaks ties between texts."""
    if not head:
        return _refused("the file is empty")
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return Sniffed(IMAGE, ".png", "image/png")
    if head.startswith(b"\xff\xd8\xff"):
        return Sniffed(IMAGE, ".jpg", "image/jpeg")
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return Sniffed(GIF, ".gif", "image/gif")
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return Sniffed(IMAGE, ".webp", "image/webp")
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return Sniffed(AUDIO, ".wav", "audio/wav")
    if head[:4] == b"RIFF" and head[8:11] == b"AVI":
        return Sniffed(VIDEO, ".avi", "video/x-msvideo", ambiguous=True)
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in _STILL_BRANDS:
            return _refused("HEIC and AVIF pictures are not supported: export it as PNG or JPEG")
        if brand[:3] in (b"M4A", b"M4B"):
            return Sniffed(AUDIO, ".m4a", "audio/mp4", ambiguous=True)
        if brand == b"qt  ":
            return Sniffed(VIDEO, ".mov", "video/quicktime", ambiguous=True)
        return Sniffed(VIDEO, ".mp4", "video/mp4", ambiguous=True)
    if head[4:8] in (b"moov", b"mdat", b"wide", b"free"):
        return Sniffed(VIDEO, ".mov", "video/quicktime", ambiguous=True)
    if head.startswith(b"\x1aE\xdf\xa3"):
        webm = b"webm" in head[:64]
        return Sniffed(VIDEO, ".webm" if webm else ".mkv",
                       "video/webm" if webm else "video/x-matroska", ambiguous=True)
    if head.startswith(b"OggS"):
        return Sniffed(AUDIO, ".ogg", "audio/ogg", ambiguous=True)
    if head.startswith(b"fLaC"):
        return Sniffed(AUDIO, ".flac", "audio/flac")
    if head[:4] == b"FORM" and head[8:12] in (b"AIFF", b"AIFC"):
        return Sniffed(AUDIO, ".aiff", "audio/aiff")
    if head[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return _text(head, name)
    if head[0] == 0xFF and len(head) > 1 and head[1] & 0xF6 == 0xF0:
        return Sniffed(AUDIO, ".aac", "audio/aac", ambiguous=True)
    if head.startswith(b"ID3") or (head[0] == 0xFF and len(head) > 1
                                   and head[1] & 0xE0 == 0xE0 and head[1] & 0x06):
        return Sniffed(AUDIO, ".mp3", "audio/mpeg", ambiguous=True)
    for magic, what in ((b"%PDF", "a PDF"), (b"PK\x03\x04", "an archive or an Office document"),
                        (b"MZ", "a Windows program"), (b"\x7fELF", "a program"),
                        (b"\xcf\xfa\xed\xfe", "a program"), (b"\xca\xfe\xba\xbe", "a program"),
                        (b"BM", "a BMP picture"), (b"II*\x00", "a TIFF picture"),
                        (b"MM\x00*", "a TIFF picture")):
        # Two letters are also how a text may start; a program or a bitmap has zeros.
        if head.startswith(magic) and (len(magic) > 2 or b"\x00" in head):
            hint = ("export it as PNG" if "picture" in what
                    else "paste its text, or export the pages you want to show as PNG"
                    if "PDF" in what or "archive" in what else "it is never opened or run")
            return _refused("this is %s: %s" % (what, hint))
    return _text(head, name)


def _text(head: bytes, name: str) -> Sniffed:
    sample = decode(head, partial=True)
    if sample is None:
        return _refused("not a recording, a picture, a sound or a text DemoCut can read")
    if re.match(r"\s*<svg|\s*<\?xml[^>]*>\s*(?:<!--.*?-->\s*)?<svg", sample, re.S):
        return _refused("SVG is not supported: export it as PNG")
    if "PRIVATE KEY-----" in sample:
        return _refused("this looks like a private key: it was not read")
    marked = re.search(r"(?m)^(?:#{1,6} \S|```|\[!\[)|\]\(https?://", sample)
    if name.lower().endswith((".md", ".markdown", ".mdown")) or marked:
        return Sniffed(MARKDOWN, ".md", "text/markdown")
    if name.lower().endswith(MEDIA_SUFFIXES):   # often the error page of a failed download
        return _refused("named like a picture, a recording or a sound, but there is only text "
                        "in it: download or export it again")
    return Sniffed(TEXT, ".txt", "text/plain")


def decode(data: bytes, partial: bool = False) -> Optional[str]:
    """UTF-8, or UTF-16 when it says so; None for anything binary."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return data[:len(data) - len(data) % 2].decode("utf-16")
        except UnicodeDecodeError:
            return None
    if b"\x00" in data:
        return None
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    # A window may stop in the middle of a character.
    for cut in range(4 if partial else 1):
        try:
            return data[:len(data) - cut].decode("utf-8")
        except UnicodeDecodeError:
            continue
    # What Notepad wrote before Windows 10: every byte is a letter, controls are not.
    if any(byte < 9 or 13 < byte < 32 for byte in data):
        return None
    return data.decode("cp1252", "replace")


def moves(path) -> bool:
    """Does this GIF hold more than one picture? Its blocks say so, not its length."""
    data = Path(str(path)).read_bytes()

    def table(flags: int) -> int:
        return 3 * 2 ** ((flags & 7) + 1) if flags & 0x80 else 0

    pictures = 0
    try:
        at = 13 + table(data[10])
        while data[at] != 0x3B:
            if data[at] == 0x2C:            # a picture, its colours, then its code size
                pictures += 1
                at += 11 + table(data[at + 9])
            elif data[at] == 0x21:          # an extension
                at += 2
            else:
                break
            while data[at]:                 # both end with a list of sized pieces
                at += data[at] + 1
            at += 1
    except IndexError:
        pass
    return pictures > 1


def sniff(path) -> Sniffed:
    """Judge a file on disk, asking FFmpeg about containers."""
    from democut import ffmpeg

    found = sniff_bytes(head_of(path), Path(str(path)).name)
    if not found.kind or found.kind in (TEXT, MARKDOWN):
        return found
    try:
        info = ffmpeg.probe(path)
    except ffmpeg.FFmpegError as error:
        if error.returncode == 127:         # the file is not at fault
            return _refused("FFmpeg is needed to read it and was not found: "
                            "`python -m democut doctor` says how to install it")
        return _refused("the file is damaged or incomplete: FFmpeg cannot open it")
    if found.kind in (IMAGE, GIF):
        if not info.display_size():
            return _refused("the picture is damaged: FFmpeg cannot open it")
        return found
    # Cover art in a song is a video stream without a frame rate worth the name.
    pictures = info.video and info.video.codec not in ("mjpeg", "png", "bmp")
    if found.ambiguous and pictures:
        if found.kind == AUDIO:
            return Sniffed(VIDEO, ".mp4" if found.suffix == ".m4a" else ".mkv", "video/mp4")
        return found
    if info.has_audio and not (found.kind == VIDEO and info.video):
        if found.kind == VIDEO:
            return Sniffed(AUDIO, ".m4a", "audio/mp4")
        return found
    if info.video:
        return found if found.kind == VIDEO else _refused("no sound in this file")
    return _refused("no picture and no sound in this file: it is damaged or incomplete")
