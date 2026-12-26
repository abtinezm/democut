"""Automatic focus: a wide recording is followed where things happen."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from tests.helpers import TempDirCase, have_ffmpeg, make_image

from democut import attention, ffmpeg, render
from democut.plan import EditPlan

WIDTH, HEIGHT = 1440, 900
WHOLE = {"x": 0, "y": 0, "w": WIDTH, "h": HEIGHT}
LEFT, RIGHT = (140, 300), (1050, 500)       # where each half of the clip is busy


def make_screen(path, busy=True) -> str:
    """Four seconds of something moving on the left, then four on the right."""
    graph = "color=c=0xF4F1EA:s=%dx%d:r=15:d=8" % (WIDTH, HEIGHT)
    marks = []
    if busy:
        for (x, y), when in ((LEFT, "lt(t,4)"), (RIGHT, "gte(t,4)")):
            for row in range(3):
                marks.append("drawbox=x=%d:y=%d:w=200:h=16:color=black:t=fill:enable='%s*lt(mod(t*3,3),%d)'"
                             % (x, y + 40 * row, when, row + 1))
    ffmpeg.ffmpeg(["-y", "-f", "lavfi", "-i", graph] + (["-vf", ",".join(marks)] if marks else [])
                  + ["-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)])
    return str(path)


def holds(stop, spot) -> bool:
    x, y = spot[0] + 100, spot[1] + 48
    return stop.x <= x <= stop.x + stop.w and stop.y <= y <= stop.y + stop.h


@unittest.skipUnless(have_ffmpeg(), "needs FFmpeg")
class FollowTests(TempDirCase):
    def setUp(self) -> None:
        super().setUp()
        self.clip = make_screen(self.path("écran d'essai.mp4"))

    def follow(self, **changes):
        asked = dict(source=self.clip, start=0.0, duration=8.0, crop=WHOLE, aspect=0.75, most=0.6)
        return attention.follow(**dict(asked, **changes))

    def test_it_goes_where_things_change_then_where_they_change_next(self) -> None:
        first, last = self.follow()
        self.assertTrue(holds(first, LEFT), first)
        self.assertTrue(holds(last, RIGHT), last)
        self.assertAlmostEqual(last.at, 4.0, delta=0.8)
        for stop in (first, last):
            self.assertLess(stop.w, WIDTH * 0.6)
            self.assertGreaterEqual(min(stop.x, stop.y), 0)
            self.assertLessEqual(stop.x + stop.w, WIDTH)
            self.assertLessEqual(stop.y + stop.h, HEIGHT)

    def test_a_masked_area_is_never_followed(self) -> None:
        for stop in self.follow(masks=((RIGHT[0] - 20, RIGHT[1] - 20, 260, 160),)):
            self.assertFalse(holds(stop, RIGHT), stop)

    def test_a_click_counts_where_nothing_else_moves(self) -> None:
        still = make_screen(self.path("still.mp4"), busy=False)
        stops = self.follow(source=still, clicks=((2.0, RIGHT[0], RIGHT[1]),))
        self.assertTrue(any(stop.x <= RIGHT[0] <= stop.x + stop.w for stop in stops), stops)

    def test_an_empty_or_unreadable_source_does_not_stop_a_render(self) -> None:
        self.assertEqual(self.follow(source=str(self.path("missing.mp4"))), [])
        blank = make_screen(self.path("blank.mp4"), busy=False)
        self.assertEqual(len(self.follow(source=blank)), 1)


class EdgeTests(unittest.TestCase):
    def test_a_view_moves_to_cut_no_line(self) -> None:
        wide, high = attention.WIDE, 200
        ink = bytes(255 if at // 2 % 2 else 0 for at in range(wide))
        rows = [ink if 20 <= row < 30 else b"\x80" * wide for row in range(high)]
        top = attention._between_lines(b"".join(rows), high, 0, wide, 25.0, 100.0)
        self.assertFalse(18 <= top < 32, top)
        self.assertLess(abs(top - 25.0), 15)


@unittest.skipUnless(have_ffmpeg(), "needs FFmpeg")
class PlanTests(TempDirCase):
    def plan(self, **scene) -> EditPlan:
        raw = {"version": 1, "project": "wide", "language": "en", "scenes": [
            dict({"id": "a", "type": "capture", "source": self.clip, "in": 0, "out": 8,
                  "headline": "", "voice": "Watch the list.", "duration": 8, "evidence": "clip"}, **scene),
            {"id": "z", "type": "cta", "title": "Try it", "voice": "Your turn.", "evidence": "clip"}]}
        path = Path(self.path("plan.json"))
        path.write_text(json.dumps(raw), encoding="utf-8")
        return EditPlan.load(str(path))

    def setUp(self) -> None:
        super().setUp()
        self.clip = make_screen(self.path("screen.mp4"))

    def stops(self, **scene):
        plan = self.plan(**scene)
        return render._followed(plan.scenes[0], {"w": 1000, "h": 1200}, 14, WHOLE, 8.0)

    def test_the_ffmpeg_engine_follows_too_at_one_size(self) -> None:
        stops = self.stops()
        self.assertEqual(len(stops), 2)
        self.assertEqual(len({(stop.w, stop.h) for stop in stops}), 1)
        moving = render._pan(stops, "x", WIDTH - stops[0].w)
        self.assertIn("clip((t-", moving)

    def test_what_the_plan_says_wins(self) -> None:
        self.assertEqual(self.stops(fit="whole"), [])
        area = {"x": 0, "y": 0, "w": 800, "h": 400}
        self.assertEqual(self.stops(focus=area), [])
        self.assertEqual(self.stops(zoom=area), [])

    def test_a_picture_may_ask_to_be_shown_whole_and_it_is_written_back(self) -> None:
        image = make_image(self.path("wide.png"), 1600, 700)
        kept = dict(type="artifact", source=image, fit="whole")
        self.assertEqual(self.plan(**kept).scenes[0].to_dict()["fit"], "whole")
        self.assertEqual(self.stops(**kept), [])

    def test_a_mask_keeps_the_picture_still(self) -> None:
        self.assertEqual(len(self.stops(masks=[{"x": 700, "y": 0, "w": 60, "h": 40}])), 1)

    def private_pixels(self, **scene) -> int:
        """Pixels in the green of the private area, over four pictures of a finished video."""
        plan = self.plan(**dict({"source": self.path("private.mp4"), "out": 4, "duration": 4}, **scene))
        plan.raw["voice"] = {"engine": "none"}
        out = Path(self.path("out-%d" % len(scene)))
        result = render.render(plan, out, voice_engine="none", crf=30)
        entry = json.loads((out / "render-report.json").read_text(encoding="utf-8"))["geometry"][0]
        self.assertTrue(entry["followed"])
        found = 0
        for at in (0.4, 1.2, 2.0, 2.8):
            still = self.path("still.rgb")
            ffmpeg.ffmpeg(["-y", "-ss", str(at), "-i", str(result.final), "-frames:v", "1",
                           "-f", "rawvideo", "-pix_fmt", "rgb24", str(still)])
            raw = Path(still).read_bytes()
            found += sum(1 for red, green, blue in zip(raw[::3], raw[1::3], raw[2::3])
                         if green > 180 and red < 90 and blue < 90)
        return found

    def test_no_picture_of_a_followed_recording_shows_what_is_masked(self) -> None:
        area = dict(zip("xywh", (LEFT[0] + 60, LEFT[1] + 60, 120, 40)))
        ffmpeg.ffmpeg(["-y", "-i", self.clip, "-t", "4", "-vf",
                       "drawbox=x=%(x)d:y=%(y)d:w=%(w)d:h=%(h)d:color=0x00FF00:t=fill" % area,
                       "-c:v", "libx264", "-pix_fmt", "yuv420p", str(self.path("private.mp4"))])
        self.assertGreater(self.private_pixels(), 1000)        # or the check below proves nothing
        self.assertEqual(self.private_pixels(masks=[area]), 0)


if __name__ == "__main__":
    unittest.main()
