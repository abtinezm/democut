"""Refresh the CLI example with exact excerpts from real local commands."""

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from democut import platform_support as plat


def capture(args, accepted=(0,)):
    result = subprocess.run(
        [sys.executable] + args, cwd=str(ROOT), shell=False,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300,
    )
    text = result.stdout.decode("utf-8", "replace")
    if result.returncode not in accepted:
        raise RuntimeError(text)
    return text.splitlines()


def main():
    tests = capture(["-m", "unittest", "tests.test_cache"])
    doctor = capture(["-m", "democut", "doctor"], accepted=(0, 3))
    # Keep exact lines, excluding long separators and private binary paths.
    test_excerpt = [line for line in tests
                    if line.startswith(".........") or line.startswith("Ran ")
                    or line == "OK"]
    doctor_excerpt = [line for line in doctor
                      if line.startswith(("filters    :", "presets    :", "voice (fr) :"))]
    if len(test_excerpt) != 3 or len(doctor_excerpt) != 3:
        raise RuntimeError("unexpected command output; review the excerpts")
    base = ROOT / "examples" / "cli"
    plan_path = base / "edit-plan.json"
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    plan["source_label"] = "COMMANDE R\u00c9ELLE - EXTRAITS VERBATIM"
    plan["_comment"] = [
        "Exact selected excerpts, refreshed by python tools/make_demo_cli.py.",
        "Timing varies by execution; cli-evidence.txt records this run.",
        "The hook replays the last line of the same run, so it opens on the",
        "result instead of on a title card repeating its own voice-over.",
    ]
    plan["preset"] = "light"
    cache_command = "python -m unittest tests.test_cache"
    doctor_command = "python -m democut doctor"
    count = int(re.match(r"Ran (\d+) tests?", test_excerpt[1]).group(1))
    verbatim = "examples/cli/cli-evidence.txt: exact excerpts of `%s`"

    def rows(command, excerpt, start, step):
        found = [{"text": command, "kind": "command", "at": 0.0}]
        found.extend({"text": line, "at": round(start + index * step, 2)}
                     for index, line in enumerate(excerpt))
        found[-1]["kind"] = "result"
        return found

    # The hook opens on the result: the same verbatim run, last line only.
    plan["scenes"] = [
        {
            "id": "hook", "type": "terminal",
            "headline": "Ta CLI est *invisible*",
            "min_duration": 1.6, "max_duration": 1.95, "tail": 0.1,
            "lines": rows(cache_command, test_excerpt[-1:], 0.5, 0),
            "sticker": [{"text": "TOUT VERT", "at": 0.8, "shape": "burst"}],
            "voice": "Neuf tests. Zéro vue." if count == 9 else "Des tests. Zéro vue.",
            "evidence": verbatim % cache_command,
        },
        {
            "id": "tests", "type": "terminal",
            "lines": rows(cache_command, test_excerpt, 1.0, 0.7),
            "sticker": [{"text": "VERBATIM", "at": 1.4}],
            "counter": {"value": count, "label": "tests", "at": 3.1, "for": 2.2,
                        "source": "examples/cli/cli-evidence.txt"},
            "voice": "Rien n'est rejoué, rien n'est inventé. C'est la vraie sortie "
                     "du terminal, au caractère près.",
            "evidence": verbatim % cache_command,
        },
        {
            "id": "statement", "type": "title",
            "title": "Le terminal n'est pas *mort*",
            "web_image": {"query": "vintage computer terminal",
                          "pick": "openverse:9b85a188-6952-4d21-afe7-e8fe578153ac",
                          "mode": "background"},
            "sticker": [{"text": "MAL FILMÉ", "at": 1.9}],
            "voice": "On dit le terminal dépassé. Il est surtout illisible, dès qu'on le filme.",
            "evidence": "opinion, no factual claim; the photo is an illustration",
        },
        {
            "id": "doctor", "type": "terminal",
            "lines": rows(doctor_command, doctor_excerpt, 1.0, 0.7),
            "emoji": [{"name": "eyes", "at": 2.2, "for": 1.2},
                      {"name": "fire", "at": 4.0}],
            "voice": "Les filtres, les styles, la voix. Chaque ligne arrive au bon "
                     "moment, assez grande pour un téléphone.",
            "evidence": verbatim % doctor_command,
        },
        {
            "id": "cta", "type": "cta",
            "title": "Ta CLI mérite une *démo*",
            "subtitle": "python -m democut render edit-plan.json",
            "emoji": [{"name": "laptop", "at": 2.2, "for": 6}],
            "voice": "Copie ta sortie dans un plan. Lance une commande. "
                     "Et poste une vidéo qu'on lit sans zoomer.",
            "evidence": "framing, no factual claim",
        },
    ]
    evidence = ("# Exact selected command output; regenerate with python tools/make_demo_cli.py\n"
                "$ python -m unittest tests.test_cache\n" + "\n".join(test_excerpt)
                + "\n\n$ python -m democut doctor\n" + "\n".join(doctor_excerpt) + "\n")
    plat.write_text(base / "cli-evidence.txt", evidence)
    plat.write_text(plan_path, json.dumps(plan, ensure_ascii=False, indent=2) + "\n")
    print("Updated examples/cli/edit-plan.json and cli-evidence.txt from real output")


if __name__ == "__main__":
    main()
