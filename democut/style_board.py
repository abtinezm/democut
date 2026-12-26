"""The preview board: four stills of a tiny sample video in the chosen style.

A colour is easier to judge than to describe, and a full render takes minutes.
The board goes through the same preset, layout and components as a real render
-- only the video is a sample, silent, without media or network, and says so.
"""

import json
import shutil
import tempfile
from pathlib import Path
from typing import Dict, List, Tuple

from democut import motion, node
from democut import platform_support as plat
from democut import render as render_module
from democut import style as style_module
from democut.plan import EditPlan

BOARD_NAME = "style-board.png"

SAMPLE = {
    "version": 1,
    "project": "style-preview",
    "language": "fr",
    "preset": "democut",
    "source_label": "EXEMPLE FICTIF - APERÇU DU STYLE",
    "scenes": [
        {"id": "hook", "type": "terminal", "headline": "Ton outil est *invisible*",
         "min_duration": 2.4, "max_duration": 3.0,
         "lines": [{"text": "mon-outil --demo", "kind": "command", "at": 0.0},
                   {"text": "OK", "kind": "result", "at": 0.5}],
         "voice": "Personne ne le voit.", "evidence": "fictional sample"},
        {"id": "proof", "type": "terminal", "min_duration": 5.0,
         "lines": [{"text": "mon-outil verifie", "kind": "command", "at": 0.0},
                   {"text": "3 fichiers lus", "at": 0.9},
                   {"text": "0 erreur", "at": 1.6},
                   {"text": "OK", "kind": "result", "at": 2.3}],
         "voice": "Chaque ligne reste lisible, même sur un petit téléphone.",
         "evidence": "fictional sample"},
        {"id": "sticker", "type": "title", "title": "Une étiquette, un *effet*",
         "min_duration": 4.0,
         "sticker": [{"text": "AVANT", "at": 0.6, "for": 6}, {"text": "APRÈS", "at": 1.3, "for": 6}],
         "voice": "Avant, après : ça se voit.", "evidence": "fictional sample"},
        {"id": "end", "type": "cta", "title": "À toi de *jouer*",
         "subtitle": "/democut", "min_duration": 4.0,
         "voice": "Choisis ta couleur, et lance le rendu.",
         "evidence": "fictional sample"},
    ],
}  # type: Dict


def panels(props: Dict) -> List[Dict]:
    """The four frames worth looking at, each taken once its scene has settled."""
    scenes = {scene["id"]: scene for scene in props["scenes"]}

    def at(name: str, share: float) -> int:
        scene = scenes[name]
        return scene["from"] + int(scene["durationInFrames"] * share)

    proof = at("proof", 0.6)
    # In the middle of a spoken word, so the caption style shows.
    words = [word for pop in props["captions"] if pop["scene"] == "proof"
             for word in pop["words"] if word["to"] - word["from"] >= 6]
    if words:
        spoken = min(words, key=lambda word: abs(word["from"] - proof))
        proof = (spoken["from"] + spoken["to"]) // 2
    return [{"label": "accroche", "frame": at("hook", 0.5)},
            {"label": "preuve + sous-titres", "frame": proof},
            {"label": "étiquettes", "frame": at("sticker", 0.75)},
            {"label": "fin", "frame": at("end", 0.85)}]


def board_props(values: Dict, work: Path, public: Path) -> Tuple[Dict, List[str]]:
    """What the StyleBoard composition draws, and what the style had to adjust."""
    plan = EditPlan(dict(SAMPLE, style=values), base_dir=str(work))
    preset, notices = render_module.preset_for(plan)
    video = motion.prepare(plan, preset, work, public, "none", None,
                           allow_network=False).built.props
    video["audio"] = None
    return {"video": video, "panels": panels(video), "caption": summary(values)}, notices


def summary(values: Dict) -> str:
    """The look and its knobs in one line, the ones left alone included."""
    return "   ".join("%s %s" % (key, "%g" % value if isinstance(value, float) else value)
                      for key, value in style_module.complete(values).items())


def render(values: Dict, out_dir) -> Tuple[Path, List[str]]:
    """Draw the board into ``out_dir``; returns its path and the notices."""
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix="democut-style-")).resolve()
    work = scratch / "work"
    work.mkdir()
    try:
        props, notices = board_props(values, work, work / "public")
        plat.write_text(work / "board.json", json.dumps(props, ensure_ascii=False))
        output = out_dir / BOARD_NAME
        node.run_remotion(["still", node.BOARD_ID, str(output),
                           "--props=" + str(work / "board.json"),
                           "--public-dir=" + str(work / "public"), "--log=error"])
    finally:
        shutil.rmtree(str(scratch), ignore_errors=True)
    return output, notices
