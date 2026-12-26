"""Assert that a CI render came out as expected.

    python tools/ci_check.py out/qa.json --allow-silent

CI runs without a French speech engine on Linux and Windows, so the audio
checks are expected to come back as ``needs_review``. Everything else must
pass: this script makes that expectation explicit instead of letting CI accept
any non-zero result.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Checks allowed to be non-passing when the render had no speech engine.
#
#   audio_level, voice  the track really is silent, and QA says so.
#   editorial           scene lengths come from the measured voice-over. With
#                       no engine they fall back to a reading-speed estimate,
#                       which runs long, so the "hook under 2 s" gate is not
#                       meaningful here. It is enforced for real on a machine
#                       that can speak.
SILENT_EXCUSES = {"audio_level", "voice", "editorial", "speech_intelligibility"}

# The FFmpeg engine records no event timeline and no layout, so QA cannot measure
# its rhythm or the distance around its titles, and asks for a human eye. A measured
# rhythm that is too slow, or a title that touches a card, still fails.
# Its cards also stand under the 62% height floor, which the motion engine meets.
# Unreadable text or a covered proof is a failure, never tolerated here.
FFMPEG_EXCUSES = {"rhythm", "legibility", "layout"}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("qa_json", help="path to qa.json")
    parser.add_argument("--allow-silent", action="store_true",
                        help="tolerate the audio checks (no TTS on this runner)")
    parser.add_argument("--ffmpeg-engine", action="store_true",
                        help="tolerate the FFmpeg engine's unmeasured rhythm and "
                             "layout, and its shorter proof cards")
    args = parser.parse_args(argv)

    path = Path(args.qa_json)
    if not path.is_file():
        print("ci_check: %s does not exist" % path)
        return 1
    report = json.loads(path.read_text(encoding="utf-8"))

    tolerated = set(SILENT_EXCUSES) if args.allow_silent else set()
    if args.ffmpeg_engine:
        tolerated |= FFMPEG_EXCUSES
    unexpected = [
        check for check in report["checks"]
        if check["status"] != "pass" and (check["check"] not in tolerated
                                              or check["status"] != "needs_review")
    ]

    print("QA status: %s (%s)" % (report["status"], report["target"]))
    for check in report["checks"]:
        print("  [%-12s] %-16s %s" % (check["status"], check["check"],
                                      check["detail"]))

    if unexpected:
        print("\nci_check: %d unexpected non-passing check(s): %s"
              % (len(unexpected), ", ".join(c["check"] for c in unexpected)))
        return 1
    if tolerated:
        print("\nci_check: ok -- the render pipeline is sound on this platform.")
        print("          Tolerances applied: %s."
              % ", ".join(sorted(tolerated)))
        print("          Audio and hook timing are only verifiable where a "
              "speech engine exists.")
    else:
        print("\nci_check: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
