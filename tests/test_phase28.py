"""Independent checks of the result screen's quality claims."""

import subprocess
import unittest
import io
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from democut import clearance, node
from tools import look_stills


class ResultQualityReview(unittest.TestCase):
    def test_final_resolution_does_not_claim_editorial_approval(self):
        program = node.find_node()
        if not program:
            self.skipTest("Node is optional; needed for the DOM simulation")
        script = Path(__file__).with_name("studio_result_quality.mjs")
        done = subprocess.run([program, str(script)], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, shell=False, timeout=15)
        self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace"))


class LookStillReview(unittest.TestCase):
    def test_the_command_rejects_a_crowded_layout_and_keeps_the_sheet(self):
        def shape(name, y):
            return {"what": name, "from": 0, "until": 60,
                    "corners": clearance.quad({"x": 90, "y": y, "w": 700, "h": 100})}

        for card_y, expected in ((210, 1), (240, 0)):
            with self.subTest(card_y=card_y), tempfile.TemporaryDirectory() as folder:
                layout = {"min_gap": clearance.MIN_GAP, "row_gap": clearance.ROW_GAP,
                          "scenes": [{"scene": "hook", "shapes": [
                              shape("title", 100), shape("card", card_y)]}]}
                close = clearance.crowded(layout)
                with mock.patch("sys.argv", ["look_stills.py", "examples/cli", folder,
                                             "manga"]), \
                        mock.patch.object(look_stills, "still", return_value=("manga", close)), \
                        mock.patch.object(look_stills.ffmpeg, "ffmpeg") as draw, \
                        redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(look_stills.main(), expected)
                draw.assert_called_once()
                self.assertIn("SHEET.png", output.getvalue())
                if close:
                    self.assertIn("under 28", output.getvalue())
