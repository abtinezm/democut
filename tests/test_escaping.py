"""Escaping: the layer where a wrong assumption becomes an injection bug.

The Windows cases are simulated with ``PureWindowsPath`` -- no Windows machine
is available here, so they prove the *string* transformation only. See
STATUS.md: real Windows behaviour is unverified until CI runs.
"""

from __future__ import annotations

import unittest
from pathlib import PureWindowsPath

from tests.helpers import TempDirCase, requires_ffmpeg

from democut import escaping as esc
from democut import ffmpeg


def unescape_token(text: str) -> str:
    """Reference implementation of FFmpeg's ``av_get_token``, for one pass.

    Mirrors libavutil/avstring.c: a backslash escapes the next character, a
    single quote opens a literal run that ends at the next single quote.
    """
    out = []
    index = 0
    while index < len(text):
        char = text[index]
        index += 1
        if char == "\\" and index < len(text):
            out.append(text[index])
            index += 1
        elif char == "'":
            while index < len(text) and text[index] != "'":
                out.append(text[index])
                index += 1
            index += 1  # skip the closing quote
        else:
            out.append(char)
    return "".join(out)


NASTY = [
    "simple.srt",
    "/tmp/démo d'été/sous-titres.srt",
    "with,comma;and[brackets].ass",
    "key=value:other",
    "back\\slash",
    "quote's and \"double\"",
    "trailing space ",
    "",
    "a'b'c",
    "100% \u2014 accentué",
]


class TokenEscapingTests(unittest.TestCase):
    def test_one_pass_round_trip(self):
        for value in NASTY:
            self.assertEqual(unescape_token(esc.escape_token(value)), value,
                             "failed for %r" % value)

    def test_two_pass_round_trip(self):
        # A filtergraph string is tokenised twice: by the graph parser and by
        # the option parser. filter_option must survive both.
        for value in NASTY:
            once = unescape_token(esc.filter_option(value))
            self.assertEqual(unescape_token(once), value, "failed for %r" % value)

    def test_empty_value_is_quoted_not_dropped(self):
        self.assertEqual(esc.escape_token(""), "''")

    def test_needs_quoting(self):
        self.assertTrue(esc.needs_quoting("a:b"))
        self.assertTrue(esc.needs_quoting("a b"))
        self.assertFalse(esc.needs_quoting("plain.srt"))


class WindowsPathTests(unittest.TestCase):
    """Simulated: these check the string transformation, not a real Windows run."""

    def test_drive_letter_becomes_forward_slashes(self):
        path = PureWindowsPath(r"C:\Users\Élodie\Démo vidéo.mp4")
        escaped = esc.filter_path(path, os_name="win32")
        value = unescape_token(unescape_token(escaped))
        self.assertEqual(value, "C:/Users/Élodie/Démo vidéo.mp4")

    def test_backslashes_never_survive_into_the_filter_value(self):
        escaped = esc.filter_path(r"D:\rushes\d'été\capture #1.mov", os_name="win32")
        value = unescape_token(unescape_token(escaped))
        self.assertNotIn("\\", value)
        self.assertEqual(value, "D:/rushes/d'été/capture #1.mov")

    def test_unc_path(self):
        escaped = esc.filter_path(r"\\server\share\démo.ass", os_name="win32")
        value = unescape_token(unescape_token(escaped))
        self.assertEqual(value, "//server/share/démo.ass")

    def test_posix_path_is_left_alone(self):
        escaped = esc.filter_path("/tmp/démo d'été/x.ass")
        value = unescape_token(unescape_token(escaped))
        self.assertEqual(value, "/tmp/démo d'été/x.ass")

    def test_relative_path_stays_relative(self):
        value = unescape_token(unescape_token(esc.filter_path("fonts/Barlow-Bold.ttf")))
        self.assertEqual(value, "fonts/Barlow-Bold.ttf")

    def test_concat_entry_quotes_and_normalises(self):
        line = esc.concat_entry(PureWindowsPath(r"C:\a b\c'd.mp4"))
        self.assertEqual(line, "file 'C:/a b/c'\\''d.mp4'\n")


class SubtitleEscapingTests(unittest.TestCase):
    def test_ass_newlines_become_hard_breaks(self):
        self.assertEqual(esc.ass_escape("deux\nlignes"), "deux\\Nlignes")

    def test_ass_override_blocks_are_neutralised(self):
        self.assertEqual(esc.ass_escape("{\\an8}texte"), "(\u2216an8)texte")

    def test_ass_keeps_accents(self):
        self.assertEqual(esc.ass_escape("à l'écran : ça"), "à l'écran : ça")

    def test_srt_strips_angle_brackets(self):
        self.assertEqual(esc.srt_text("<b>gras</b>"), "\u2039b\u203agras\u2039/b\u203a")

    def test_srt_normalises_crlf(self):
        self.assertEqual(esc.srt_text("a\r\nb"), "a\nb")


@requires_ffmpeg
class EscapingAgainstRealFFmpegTests(TempDirCase):
    """The escaping has to survive a real FFmpeg, not just a model of one."""

    def test_filter_reads_a_file_with_an_awkward_name(self):
        from democut import assets, captions, presets

        directory = self.path("dossier, [bizarre]; d'été")
        import os

        os.makedirs(directory)
        ass_path = os.path.join(directory, "sous-titres = démo.ass")
        style = dict(presets.load("studio")["caption"])
        captions.write_ass(
            [captions.Cue(0.0, 1.0, ["Ça marche", "à l'écran"])],
            ass_path, style, 540, 960,
        )
        output = self.path("frame.png")
        ffmpeg.ffmpeg(
            ["-f", "lavfi", "-i", "color=c=black:s=540x960:d=1",
             "-vf", "ass=filename=%s:fontsdir=%s"
                    % (esc.filter_path(ass_path),
                       esc.filter_path(assets.FONTS_DIR)),
             "-frames:v", "1", "-update", "1", output]
        )
        data, _, _ = ffmpeg.read_gray_frame(output, 0)
        self.assertGreater(ffmpeg.gray_stats(data)["max"], 128,
                           "libass drew nothing: the path was mangled")


if __name__ == "__main__":
    unittest.main()
