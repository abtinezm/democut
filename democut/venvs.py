"""Isolated Python environments for the optional speech packages.

Pocket TTS, Kyutai's MLX model and faster-whisper each pull in hundreds of
megabytes and pin versions that have no business in the user's own Python.
DemoCut therefore gives each its own virtual environment, inside this folder,
and only ever talks to it by starting its interpreter on a small worker script.
The engine itself stays on the standard library, Python 3.9 included.

    .democut/venvs/pocket/bin/python              macOS, Linux
    .democut\\venvs\\pocket\\Scripts\\python.exe      Windows

Nothing is installed implicitly: ``python -m democut voices install <name>`` is
the only thing that creates one. Deleting the folder uninstalls everything.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
from pathlib import Path, PurePath, PureWindowsPath
from typing import Dict, List, Optional, Sequence, Tuple

from democut import ffmpeg
from democut import platform_support as plat

WORKERS_DIR = Path(__file__).resolve().parent / "workers"

# Tried in this order when the running interpreter does not qualify. The
# newest release comes last: heavy packages publish their wheels for it late.
PYTHON_PREFERENCE = ("3.12", "3.13", "3.11", "3.10", "3.14")

# What each environment holds. ``module`` is what proves it is installed,
# ``weights`` what the model downloads once, at installation.
SPECS = {
    "pocket": {
        "packages": ["pocket-tts", "tokenizers<1"],
        "module": "pocket_tts",
        "python": ((3, 10), (3, 14)),
        "os": (plat.MACOS, plat.WINDOWS, plat.LINUX),
        "env": "DEMOCUT_POCKET_PYTHON",
        "worker": "pocket_worker.py",
        "about": "Kyutai Pocket TTS, on the CPU, every OS (about 800 MB)",
    },
    "kyutai-mlx": {
        "packages": ["moshi_mlx==0.3.0", "sentencepiece", "sphn", "huggingface_hub"],
        "module": "moshi_mlx",
        "python": ((3, 10), (3, 13)),
        "os": (plat.MACOS,),
        "env": "DEMOCUT_KYUTAI_PYTHON",
        "worker": "kyutai_worker.py",
        "about": "Kyutai TTS 1.6B through MLX, Apple Silicon only (about 3 GB)",
    },
    "whisper": {
        "packages": ["faster-whisper"],
        "module": "faster_whisper",
        "python": ((3, 9), (3, 14)),
        "os": (plat.MACOS, plat.WINDOWS, plat.LINUX),
        "env": "DEMOCUT_WHISPER_PYTHON",
        "worker": "whisper_worker.py",
        "about": "faster-whisper: word timings, and QA of what is really said",
    },
}  # type: Dict[str, Dict]


class VenvError(RuntimeError):
    """An environment is missing, or could not be created."""


def home() -> Path:
    """Where DemoCut keeps its own environments. Override: ``DEMOCUT_HOME``."""
    override = os.environ.get("DEMOCUT_HOME")
    if override:
        return Path(override).expanduser()
    return Path(__file__).resolve().parent.parent / ".democut"


def venv_dir(name: str) -> Path:
    return home() / "venvs" / name


def interpreter_in(root, os_name: Optional[str] = None) -> PurePath:
    """The interpreter of a virtual environment, laid out the way its OS does."""
    if plat.is_windows(os_name):
        return PureWindowsPath(str(root)) / "Scripts" / "python.exe"
    return PurePath(str(root)) / "bin" / "python"


def _has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _module_in(root: Path, module: str) -> bool:
    """Look for the package on disk: starting a Python to ask costs a second."""
    layouts = list(root.glob("lib/python*/site-packages")) + [root / "Lib" / "site-packages"]
    return any((folder / module).is_dir() for folder in layouts)


def python_for(name: str, os_name: Optional[str] = None) -> Optional[str]:
    """The interpreter that can import this package, or None.

    An explicit override wins and is never second-guessed; then DemoCut's own
    environment; then the Python running DemoCut, for whoever installed the
    package there by hand (``py -m pip install pocket-tts "tokenizers<1"``).
    """
    spec = SPECS[name]
    if (os_name or plat.current_os()) not in spec["os"]:
        return None
    explicit = os.environ.get(spec["env"])
    if explicit is not None:            # set but empty: the engine is switched off
        path = Path(explicit).expanduser() if explicit else None
        return str(path) if path and path.is_file() else None
    root = venv_dir(name)
    managed = Path(str(interpreter_in(root, os_name)))
    if managed.is_file() and _module_in(root, spec["module"]):
        return str(managed)
    if _has_module(spec["module"]):
        return sys.executable
    return None


def why_missing(name: str, os_name: Optional[str] = None) -> str:
    spec = SPECS[name]
    if (os_name or plat.current_os()) not in spec["os"]:
        return "%s runs on macOS only" % name
    if os.environ.get(spec["env"]) is not None:
        return "%s is set and does not name an interpreter" % spec["env"]
    return "not installed -- python -m democut voices install %s" % name


# --------------------------------------------------------------------------
# Creating one
# --------------------------------------------------------------------------

def python_candidates(name: str, os_name: Optional[str] = None) -> List[List[str]]:
    """Commands that may start a Python this package supports, best first.

    Windows has no ``python3.12`` on PATH: the ``py`` launcher picks a version
    by flag. Elsewhere each version has its own binary name.
    """
    low, high = SPECS[name]["python"]
    found = []  # type: List[List[str]]
    if low <= sys.version_info[:2] <= high:
        found.append([sys.executable])
    launcher = plat.find_binary("py", None, os_name) if plat.is_windows(os_name) else None
    for version in PYTHON_PREFERENCE:
        if not low <= tuple(int(part) for part in version.split(".")) <= high:
            continue
        if launcher:
            found.append([launcher, "-" + version])
        binary = plat.find_binary("python" + version, None, os_name)
        if binary:
            found.append([binary])
    return found


def find_python(name: str) -> List[str]:
    """The first candidate that really starts and really has the version."""
    low, high = SPECS[name]["python"]
    for command in python_candidates(name):
        try:
            code, stdout, _ = ffmpeg.run(
                command + ["-c", "import sys, venv; print('%d.%d' % sys.version_info[:2])"],
                check=False, timeout=60)
        except (ffmpeg.FFmpegError, OSError):
            continue
        match = re.match(r"(\d+)\.(\d+)", stdout.strip())
        if code == 0 and match and low <= (int(match.group(1)), int(match.group(2))) <= high:
            return command
    raise VenvError(
        "%s needs Python %d.%d to %d.%d and none was found. Install one (python.org, "
        "or your package manager) and run this command again."
        % ((name,) + low + high))


def install(name: str, say=print) -> str:
    """Create the environment, install the package in it, return its Python."""
    spec = SPECS.get(name)
    if spec is None:
        raise VenvError("unknown package %r (%s)" % (name, ", ".join(sorted(SPECS))))
    if plat.current_os() not in spec["os"]:
        raise VenvError(why_missing(name))
    existing = python_for(name)
    if existing:
        say("%s is already installed (%s)" % (name, existing))
        return existing
    root = venv_dir(name)
    python = Path(str(interpreter_in(root)))
    if not python.is_file():
        command = find_python(name)
        say("creating %s with %s" % (root, plat.command_line(command)))
        root.parent.mkdir(parents=True, exist_ok=True)
        ffmpeg.run(command + ["-m", "venv", str(root)], timeout=600)
    say("installing %s in it -- a few minutes the first time" % ", ".join(spec["packages"]))
    ffmpeg.run([str(python), "-m", "pip", "install", "--disable-pip-version-check",
                "--quiet"] + list(spec["packages"]), timeout=3600)
    if not _module_in(root, spec["module"]):
        raise VenvError("pip finished but %s is not in %s" % (spec["module"], root))
    return str(python)


# --------------------------------------------------------------------------
# Talking to one
# --------------------------------------------------------------------------

def run_worker(name: str, job: Dict, work_dir, timeout: int = 1800,
               online: bool = False) -> Dict:
    """Run a worker on a JSON job and return the JSON it answers.

    Text travels in the file, never on the command line. Rendering is offline:
    only an installation may download, so a model that is not there yet is an
    error with the command that fetches it, not a silent connection.
    """
    python = python_for(name)
    if not python:
        raise VenvError("%s: %s" % (name, why_missing(name)))
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    job_path = work_dir / ("%s-job.json" % name)
    answer_path = work_dir / ("%s-answer.json" % name)
    if answer_path.is_file():
        answer_path.unlink()
    plat.write_text(job_path, json.dumps(dict(job, online=online), ensure_ascii=False))
    code, _, stderr = ffmpeg.run(
        [python, str(WORKERS_DIR / SPECS[name]["worker"]), str(job_path), str(answer_path)],
        check=False, timeout=timeout)
    if not answer_path.is_file():
        raise VenvError("%s stopped (rc=%s): %s"
                        % (name, code, " | ".join(stderr.strip().splitlines()[-3:])[-400:]))
    answer = json.loads(answer_path.read_text(encoding="utf-8"))
    if answer.get("error"):
        if not online and re.search("ffline|LocalEntryNotFound", answer["error"] + stderr):
            tongue = " --language en" if job.get("language") == "english" else ""
            raise VenvError("its model is not on this machine yet: "
                            "python -m democut voices install %s%s" % (name, tongue))
        raise VenvError("%s: %s" % (name, answer["error"]))
    return answer


def describe() -> List[Dict]:
    found = []
    for name in sorted(SPECS):
        python = python_for(name)
        found.append({"name": name, "installed": bool(python), "python": python,
                      "about": SPECS[name]["about"],
                      "reason": None if python else why_missing(name)})
    return found
