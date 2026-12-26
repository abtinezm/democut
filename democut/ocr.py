"""What is written in a picture, read by this computer.

macOS has a reader (Vision), reached through ``osascript`` without installing
anything. Elsewhere ``tesseract`` is used when it is on PATH. Without either
nothing is read, and the Studio says so: it never guesses.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import List, Optional

from democut import ffmpeg, redact
from democut import platform_support as plat

SURE = 0.45             # below, Vision is guessing
SHORTEST = 3            # characters: less is an icon taken for a letter
TIMEOUT = 40

_VISION = """
ObjC.import('Vision');
function run(argv) {
  const url = $.NSURL.fileURLWithPath(argv[0]);
  const handler = $.VNImageRequestHandler.alloc.initWithURLOptions(url, $.NSDictionary.dictionary);
  const request = $.VNRecognizeTextRequest.alloc.init;
  request.recognitionLevel = 0;
  request.usesLanguageCorrection = true;
  handler.performRequestsError($.NSArray.arrayWithObject(request), null);
  const found = [];
  for (let i = 0; i < request.results.count; i++) {
    const best = request.results.objectAtIndex(i).topCandidates(1).objectAtIndex(0);
    found.push([ObjC.unwrap(best.string), best.confidence]);
  }
  return JSON.stringify(found);
}
"""


def reader(os_name: Optional[str] = None) -> Optional[str]:
    """``vision``, ``tesseract`` or None."""
    if (os_name or plat.current_os()) == plat.MACOS:
        return "vision"
    return "tesseract" if plat.find_binary("tesseract", os_name=os_name) else None


def read(picture: Path) -> List[str]:
    """The lines found, top to bottom. Nothing found and nothing to read with look alike:
    ask :func:`reader` first."""
    chosen = reader()
    try:
        if chosen == "vision":
            _, output, _ = ffmpeg.run(["osascript", "-l", "JavaScript", "-e", _VISION,
                                       str(picture)], timeout=TIMEOUT)
            found = [text for text, sure in json.loads(output) if sure >= SURE]
        elif chosen == "tesseract":
            program = plat.find_binary("tesseract") or "tesseract"
            _, output, _ = ffmpeg.run([program, str(picture), "stdout"], timeout=TIMEOUT)
            found = output.splitlines()
        else:
            return []
    except (ffmpeg.FFmpegError, ValueError):
        return []
    lines = [redact.text(" ".join(line.split())) for line in found]
    return [line for line in lines if sum(char.isalnum() for char in line) >= SHORTEST]
