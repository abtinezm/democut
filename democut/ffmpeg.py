"""FFmpeg access layer: binary discovery, probing without ffprobe, raw reads.

Everything that touches a subprocess goes through here. Rules:
  * argument lists only, ``shell=False`` -- never a command string;
  * sources are opened read-only, we never write next to a source file;
  * filter strings are assembled with :mod:`democut.escaping`, never by
    interpolating user text at the call site.
"""

from __future__ import annotations

import collections
import math
import os
import re
import subprocess
import threading
import time
from pathlib import Path, PureWindowsPath
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from democut import activity
from democut import platform_support as plat

DEFAULT_TIMEOUT = 1800


class FFmpegError(RuntimeError):
    """A subprocess returned non-zero or could not be started."""

    def __init__(self, args: Sequence[str], returncode: int, stderr: str):
        self.args_list = [str(a) for a in args]
        self.returncode = returncode
        self.stderr = stderr
        tail = "\n".join(stderr.strip().splitlines()[-15:])
        super().__init__(
            "command failed (rc=%s): %s\n%s"
            % (returncode, plat.command_line(self.args_list[:4]), tail)
        )


def find_ffmpeg() -> Optional[str]:
    """Absolute path to ffmpeg. Override with ``DEMOCUT_FFMPEG``."""
    return plat.find_binary("ffmpeg", "DEMOCUT_FFMPEG")


def find_ffprobe() -> Optional[str]:
    """Absolute path to ffprobe, or None.

    ffprobe is genuinely absent on the development machine, so :func:`probe`
    has a tested fallback and ``doctor`` reports which route is in use.
    """
    found = plat.find_binary("ffprobe", "DEMOCUT_FFPROBE")
    if found or os.environ.get("DEMOCUT_FFPROBE"):
        return found
    binary = find_ffmpeg()
    if binary:
        parent = PureWindowsPath(binary).parent if plat.is_windows() else Path(binary).parent
        for name in plat.executable_names("ffprobe"):
            candidate = str(parent / name)
            if Path(candidate).is_file() and os.access(candidate, os.X_OK):
                return candidate
    return None


def ffmpeg_bin() -> str:
    path = find_ffmpeg()
    if not path:
        raise FFmpegError(
            ["ffmpeg"],
            127,
            "ffmpeg not found. Install it, or point DEMOCUT_FFMPEG at the "
            "binary. Looked on PATH and in: %s"
            % ", ".join(plat.candidate_paths("ffmpeg")),
        )
    return path


def run(
    args: Sequence[str],
    cwd=None,
    check: bool = True,
    timeout: int = DEFAULT_TIMEOUT,
    binary_stdout: bool = False,
    env: Optional[Dict[str, str]] = None,
    on_line: Optional[Callable[[str], None]] = None,
    stdin=None,
):
    """Run a subprocess from an argument list. Never uses a shell.

    ``stdin`` is an open binary file to read from; nothing is given otherwise.

    ``on_line`` gets each line of stdout as it comes. It is only called when
    somebody watches this thread (see :mod:`democut.activity`).
    """
    argv = [str(a) for a in args]
    options = dict(
        cwd=str(cwd) if cwd else None,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        stdin=subprocess.DEVNULL if stdin is None else stdin,
        shell=False,
    )
    watcher = activity.current()
    try:
        if watcher:
            code, raw_stdout, raw_stderr = _run_watched(argv, options, timeout,
                                                        watcher, on_line)
        else:
            proc = subprocess.run(argv, timeout=timeout, **options)  # noqa: S603
            code, raw_stdout, raw_stderr = proc.returncode, proc.stdout, proc.stderr
    except FileNotFoundError as exc:
        raise FFmpegError(argv, 127, str(exc))
    stderr = raw_stderr.decode("utf-8", "replace")
    if check and code != 0:
        raise FFmpegError(argv, code, stderr)
    stdout = raw_stdout if binary_stdout else raw_stdout.decode("utf-8", "replace")
    return code, stdout, stderr


def _run_watched(argv: List[str], options: Dict, timeout: int, watcher,
                 on_line: Optional[Callable[[str], None]]):
    """``subprocess.run`` that can be stopped, with everything it started."""
    watcher.check()
    proc = subprocess.Popen(argv, **dict(options, **plat.own_group()))  # noqa: S603
    kept = {"stdout": [], "stderr": []}  # type: Dict[str, List[bytes]]

    def drain(name: str, pipe) -> None:
        with pipe:
            if name == "stdout" and on_line:
                for line in iter(pipe.readline, b""):
                    kept[name].append(line)
                    lines.append(line.decode("utf-8", "replace").strip())
            else:
                for block in iter(lambda: pipe.read(65536), b""):
                    kept[name].append(block)

    # Lines are handed over in this thread: what they report belongs to it.
    lines = collections.deque()  # type: Any
    readers = [threading.Thread(target=drain, args=(name, getattr(proc, name)), daemon=True)
               for name in kept]
    for reader in readers:
        reader.start()
    deadline = time.monotonic() + timeout
    try:
        while True:
            try:
                proc.wait(timeout=0.2)
            except subprocess.TimeoutExpired:
                pass
            while lines:
                on_line(lines.popleft())
            if proc.returncode is not None:
                break
            watcher.check()
            if time.monotonic() > deadline:
                raise subprocess.TimeoutExpired(argv, timeout)
    except BaseException:
        plat.end_process_tree(proc)
        raise
    finally:
        for reader in readers:
            reader.join(timeout=5)
    return proc.returncode, b"".join(kept["stdout"]), b"".join(kept["stderr"])


def ffmpeg(
    args: Sequence[str],
    cwd=None,
    check: bool = True,
    timeout: int = DEFAULT_TIMEOUT,
    binary_stdout: bool = False,
):
    """Run ffmpeg with the flags every call wants."""
    base = [ffmpeg_bin(), "-hide_banner", "-nostdin", "-y"]
    return run(
        base + [str(a) for a in args],
        cwd=cwd,
        check=check,
        timeout=timeout,
        binary_stdout=binary_stdout,
    )


_VERSION_RE = re.compile(r"ffmpeg version n?(\d+)\.")

# Cache: the answer cannot change inside one process.
_CFR_FLAG = None  # type: Optional[List[str]]


def major_version(version_line: str) -> Optional[int]:
    """Major version from an ``ffmpeg -version`` first line, or None.

    Git builds report ``N-119583-g...`` with no number, which is always newer
    than any release, so the caller treats None as "modern".
    """
    match = _VERSION_RE.match(version_line.strip())
    return int(match.group(1)) if match else None


def cfr_flag_for_version(version_line: str) -> List[str]:
    """Pick the constant-frame-rate option this build understands.

    ``-vsync`` was replaced by ``-fps_mode`` in FFmpeg 5 and *removed* in
    FFmpeg 9, while FFmpeg 4 only knows ``-vsync``. Both are still in the wild
    (Ubuntu 22.04 ships 4.4), so the flag is chosen at run time instead of
    assuming the build on the developer's machine.
    """
    major = major_version(version_line)
    if major is not None and major < 5:
        return ["-vsync", "cfr"]
    return ["-fps_mode", "cfr"]


def cfr_flag() -> List[str]:
    global _CFR_FLAG
    if _CFR_FLAG is None:
        code, stdout, _ = run([ffmpeg_bin(), "-version"], check=False, timeout=60)
        first_line = stdout.splitlines()[0] if code == 0 and stdout else ""
        _CFR_FLAG = cfr_flag_for_version(first_line)
    return list(_CFR_FLAG)


def capabilities() -> Dict[str, bool]:
    """What this FFmpeg build can actually do (encoders, filters)."""
    result = {}
    try:
        _, encoders, _ = ffmpeg(["-encoders"], check=False, timeout=120)
        _, filters, _ = ffmpeg(["-filters"], check=False, timeout=120)
    except FFmpegError:
        return {}
    result["libx264"] = " libx264 " in encoders
    result["aac"] = re.search(r"^\s*\S*A\S*\s+aac\s", encoders, re.M) is not None
    for name in ("ass", "subtitles", "drawtext", "drawbox", "loudnorm",
                 "ebur128", "tpad", "concat", "overlay", "scale", "crop"):
        result[name] = re.search(r"^\s*\S+\s+%s\s" % re.escape(name), filters, re.M) is not None
    return result


# --------------------------------------------------------------------------
# Probing
# --------------------------------------------------------------------------

_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d\d):(\d\d(?:\.\d+)?)")
_STREAM_RE = re.compile(r"^\s*Stream #(\d+):(\d+)[^:]*: (Video|Audio): (.*)$")
_SIZE_RE = re.compile(r"(?<![\dx])(\d{2,5})x(\d{2,5})(?![\dx])")
_FPS_RE = re.compile(r"([\d.]+) fps")
_TBR_RE = re.compile(r"([\d.]+) tbr")
_ROTATION_RE = re.compile(r"rotation of (-?[\d.]+) degrees")
_AUDIO_RATE_RE = re.compile(r"(\d+) Hz")
_TIME_RE = re.compile(r"time=\s*(\d+):(\d\d):(\d\d(?:\.\d+)?)")
_PIXFMT_RE = re.compile(r"^(yuv|yuvj|rgb|bgr|gray|nv|pal|gbr)[\w]*$")


class Stream(object):
    """One stream description (only the fields DemoCut needs)."""

    def __init__(self, index: int, kind: str, codec: str, raw: str = ""):
        self.index = index
        self.kind = kind  # "video" | "audio"
        self.codec = codec
        self.raw = raw
        self.width = None  # type: Optional[int]
        self.height = None  # type: Optional[int]
        self.fps = None  # type: Optional[float]
        self.pix_fmt = None  # type: Optional[str]
        self.sample_rate = None  # type: Optional[int]
        self.channels = None  # type: Optional[str]
        self.rotation = 0.0

    def to_dict(self) -> Dict:
        data = {"index": self.index, "type": self.kind, "codec": self.codec}
        if self.kind == "video":
            data.update(
                {
                    "width": self.width,
                    "height": self.height,
                    "fps": self.fps,
                    "pix_fmt": self.pix_fmt,
                    "rotation": self.rotation,
                }
            )
        else:
            data.update({"sample_rate": self.sample_rate, "channels": self.channels})
        return data


class MediaInfo(object):
    """Result of :func:`probe`."""

    def __init__(self, path: str, probed_with: str):
        self.path = str(path)
        self.probed_with = probed_with  # "ffprobe" | "ffmpeg -i"
        self.duration = None  # type: Optional[float]
        self.duration_source = "container"
        self.streams = []  # type: List[Stream]
        self.warnings = []  # type: List[str]

    @property
    def video(self) -> Optional[Stream]:
        for stream in self.streams:
            if stream.kind == "video":
                return stream
        return None

    @property
    def audio(self) -> Optional[Stream]:
        for stream in self.streams:
            if stream.kind == "audio":
                return stream
        return None

    @property
    def has_audio(self) -> bool:
        return self.audio is not None

    def display_size(self) -> Optional[Tuple[int, int]]:
        """Size as FFmpeg hands it to the filter graph, i.e. after auto-rotation."""
        video = self.video
        if not video or not video.width:
            return None
        if int(round(abs(video.rotation))) % 180 == 90:
            return (video.height, video.width)
        return (video.width, video.height)

    def to_dict(self) -> Dict:
        size = self.display_size()
        return {
            "path": self.path,
            "probed_with": self.probed_with,
            "duration": round(self.duration, 3) if self.duration else None,
            "duration_source": self.duration_source,
            "display_size": list(size) if size else None,
            "has_audio": self.has_audio,
            "streams": [stream.to_dict() for stream in self.streams],
            "warnings": self.warnings,
        }


def _parse_ffmpeg_identify(path: str, text: str) -> MediaInfo:
    info = MediaInfo(path, "ffmpeg -i")
    match = _DURATION_RE.search(text)
    if match:
        info.duration = (
            int(match.group(1)) * 3600 + int(match.group(2)) * 60 + float(match.group(3))
        )
    current = None  # type: Optional[Stream]
    for line in text.splitlines():
        stream_match = _STREAM_RE.match(line)
        if stream_match:
            kind = stream_match.group(3).lower()
            rest = stream_match.group(4)
            codec = rest.split(" ")[0].split(",")[0]
            current = Stream(int(stream_match.group(2)), kind, codec, rest)
            if kind == "video":
                # Drop "[SAR a:b DAR c:d]" so it cannot be misread as a size.
                cleaned = re.sub(r"\[[^\]]*\]", "", rest)
                size = _SIZE_RE.search(cleaned)
                if size:
                    current.width = int(size.group(1))
                    current.height = int(size.group(2))
                fps = _FPS_RE.search(rest) or _TBR_RE.search(rest)
                if fps:
                    current.fps = float(fps.group(1))
                for token in rest.split(", "):
                    base = token.strip().split("(")[0].strip()
                    if _PIXFMT_RE.match(base):
                        current.pix_fmt = base
                        break
            else:
                rate = _AUDIO_RATE_RE.search(rest)
                if rate:
                    current.sample_rate = int(rate.group(1))
                for token in rest.split(", "):
                    cleaned = token.strip()
                    if cleaned in ("mono", "stereo") or "channels" in cleaned:
                        current.channels = cleaned
                        break
            info.streams.append(current)
            continue
        if current is not None and current.kind == "video":
            rotation = _ROTATION_RE.search(line)
            if rotation:
                current.rotation = float(rotation.group(1))
    return info


def measure_duration_by_decode(path) -> Optional[float]:
    """Exact playable duration: decode everything, read the last ``time=``.

    Slower than the container header, but it is the only honest answer when the
    header is missing or wrong -- and we have no ffprobe to ask.
    """
    code, _, stderr = ffmpeg(["-i", str(path), "-f", "null", "-"], check=False)
    if code != 0:
        return None
    matches = _TIME_RE.findall(stderr)
    if not matches:
        return None
    hours, minutes, seconds = matches[-1]
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def probe(path, exact_duration: bool = False) -> MediaInfo:
    """Describe a media file.

    Uses ffprobe when present; otherwise parses ``ffmpeg -i``, which carries
    everything DemoCut needs (size, fps, pix_fmt, rotation side data, sample
    rate). ``probed_with`` records the route taken so reports can state it
    instead of pretending.
    """
    target = Path(path)
    if not target.is_file():
        raise FFmpegError(["probe", str(path)], 2, "no such file: %s" % path)

    probe_bin = find_ffprobe()
    if probe_bin:
        info = _probe_with_ffprobe(probe_bin, str(target))
    else:
        # `ffmpeg -i` with no output exits non-zero by design; stderr is the report.
        _, _, stderr = ffmpeg(["-i", str(target)], check=False, timeout=300)
        info = _parse_ffmpeg_identify(str(target), stderr)
        info.warnings.append("ffprobe not available, parsed `ffmpeg -i` output")

    if info.duration is None or exact_duration:
        decoded = measure_duration_by_decode(target)
        if decoded is not None:
            if info.duration is None or abs(decoded - info.duration) > 0.1:
                info.duration = decoded
                info.duration_source = "full decode"
    return info


def _probe_with_ffprobe(probe_bin: str, path: str) -> MediaInfo:
    import json

    _, stdout, _ = run(
        [probe_bin, "-v", "error", "-print_format", "json",
         "-show_format", "-show_streams", path],
        timeout=300,
    )
    data = json.loads(stdout)
    info = MediaInfo(path, "ffprobe")
    try:
        info.duration = float(data.get("format", {}).get("duration"))
    except (TypeError, ValueError):
        info.duration = None
    for raw in data.get("streams", []):
        kind = raw.get("codec_type")
        if kind not in ("video", "audio"):
            continue
        stream = Stream(int(raw.get("index", 0)), kind, raw.get("codec_name", "?"))
        if kind == "video":
            stream.width = raw.get("width")
            stream.height = raw.get("height")
            stream.pix_fmt = raw.get("pix_fmt")
            stream.fps = _parse_fraction(
                raw.get("avg_frame_rate") or raw.get("r_frame_rate")
            )
            for side in raw.get("side_data_list") or []:
                if "rotation" in side:
                    stream.rotation = float(side["rotation"])
        else:
            try:
                stream.sample_rate = int(raw.get("sample_rate"))
            except (TypeError, ValueError):
                stream.sample_rate = None
            stream.channels = raw.get("channel_layout")
        info.streams.append(stream)
    return info


def _parse_fraction(value: Optional[str]) -> Optional[float]:
    if not value:
        return None
    if "/" in value:
        num, den = value.split("/", 1)
        try:
            denominator = float(den)
            return float(num) / denominator if denominator else None
        except ValueError:
            return None
    try:
        return float(value)
    except ValueError:
        return None


# --------------------------------------------------------------------------
# Pixel-level reads, so QA inspects real frames and not just metadata
# --------------------------------------------------------------------------

def read_gray_frame(
    path,
    time: float,
    crop: Optional[Tuple[int, int, int, int]] = None,
    scale_width: Optional[int] = None,
) -> Tuple[bytes, int, int]:
    """Return one frame (or a sub-rectangle of it) as raw gray8 bytes.

    ``scale_width`` downscales before the read, for checks that work on the
    shape of the picture rather than on individual pixels -- a whole 1080x1920
    frame is two million bytes to walk in pure Python.
    """
    chain = ["format=gray"]
    width = height = None
    if crop:
        x, y, w, h = crop
        chain.insert(0, "crop=%d:%d:%d:%d" % (w, h, x, y))
        width, height = w, h
    if scale_width:
        if width is None:
            size = probe(path).display_size()
            if not size:
                raise FFmpegError(["probe", str(path)], 1, "no video stream")
            width, height = size
        height = max(1, int(round(height * scale_width / float(width))))
        width = scale_width
        chain.append("scale=%d:%d:flags=area" % (width, height))
    # A still image holds its only frame at PTS 0, and `-ss 0` seeks past it,
    # so the seek is omitted when there is nothing to seek to.
    args = []  # type: List[str]
    if time and time > 0:
        args += ["-ss", "%.3f" % time]
    args += [
        "-i", str(path),
        "-frames:v", "1",
        "-vf", ",".join(chain),
        "-f", "rawvideo",
        "-pix_fmt", "gray",
        "pipe:1",
    ]
    _, data, _ = ffmpeg(args, binary_stdout=True)
    if width is None:
        size = probe(path).display_size()
        if not size:
            raise FFmpegError(args, 1, "no video stream in %s" % path)
        width, height = size
    if len(data) < width * height:
        raise FFmpegError(
            args, 1, "short frame read at %.3fs: %d bytes" % (time, len(data))
        )
    return data[: width * height], width, height


def read_rgb_frame(
    path,
    time: float,
    crop: Optional[Tuple[int, int, int, int]] = None,
) -> Tuple[bytes, int, int]:
    """Return one frame (or a sub-rectangle of it) as raw rgb24 bytes."""
    chain = []  # type: List[str]
    width = height = None
    if crop:
        x, y, w, h = crop
        chain.append("crop=%d:%d:%d:%d" % (w, h, x, y))
        width, height = w, h
    args = []  # type: List[str]
    if time and time > 0:
        args += ["-ss", "%.3f" % time]
    args += ["-i", str(path), "-frames:v", "1"]
    if chain:
        args += ["-vf", ",".join(chain)]
    args += ["-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]
    _, data, _ = ffmpeg(args, binary_stdout=True)
    if width is None:
        size = probe(path).display_size()
        if not size:
            raise FFmpegError(args, 1, "no video stream in %s" % path)
        width, height = size
    expected = width * height * 3
    if len(data) < expected:
        raise FFmpegError(
            args, 1, "short frame read at %.3fs: %d bytes" % (time, len(data))
        )
    return data[:expected], width, height


def mean_rgb(data: bytes) -> Tuple[float, float, float]:
    """Average red/green/blue of an rgb24 buffer (pure stdlib)."""
    count = len(data) // 3
    if count == 0:
        return (0.0, 0.0, 0.0)
    red = sum(data[0::3]) / float(count)
    green = sum(data[1::3]) / float(count)
    blue = sum(data[2::3]) / float(count)
    return (round(red, 2), round(green, 2), round(blue, 2))


def hatch_stddev(data: bytes, width: int) -> float:
    """How far a gray8 buffer is from 45 degree stripes, as a deviation.

    Every pixel is compared with the mean of its own rising diagonal, along
    which a hatch, like a flat fill, never changes. Whatever shows through
    does not follow the stripes, and is what is left.
    """
    height = len(data) // width
    if width < 2 or height < 2:
        return 0.0
    residual = 0.0
    for diagonal in range(width + height - 1):
        first = max(0, diagonal - width + 1)
        last = min(height - 1, diagonal)
        line = data[diagonal + first * (width - 1):diagonal + last * (width - 1) + 1:width - 1]
        residual += sum(value * value for value in line) - sum(line) ** 2 / float(len(line))
    return (max(0.0, residual) / max(1, (width - 1) * (height - 1))) ** 0.5


def gray_stats(data: bytes) -> Dict[str, float]:
    """Mean / standard deviation / extremes of a gray8 buffer (pure stdlib)."""
    count = len(data)
    if count == 0:
        return {"mean": 0.0, "stddev": 0.0, "min": 0, "max": 0, "pixels": 0}
    histogram = [0] * 256
    for byte in bytearray(data):
        histogram[byte] += 1
    total = 0
    total_sq = 0
    low, high = 255, 0
    for value, times in enumerate(histogram):
        if not times:
            continue
        total += value * times
        total_sq += value * value * times
        low = min(low, value)
        high = max(high, value)
    mean = total / float(count)
    variance = max(0.0, total_sq / float(count) - mean * mean)
    return {
        "mean": round(mean, 3),
        "stddev": round(math.sqrt(variance), 3),
        "min": low,
        "max": high,
        "pixels": count,
    }


def content_bbox(data: bytes, width: int, height: int,
                 tolerance: int = 10) -> Optional[Dict[str, int]]:
    """Bounding box of everything that is not the frame's own flat background.

    The background level is the frame's modal grey, so this works on a dark
    preset and a light one without being told which. Returns ``None`` when the
    frame is uniform. Used by QA to measure how much of the picture the proof
    actually occupies, independently of what the renderer says it drew.
    """
    if width <= 0 or height <= 0 or len(data) < width * height:
        return None
    pixels = bytearray(data[: width * height])
    histogram = [0] * 256
    for value in pixels:
        histogram[value] += 1
    background = histogram.index(max(histogram))
    low = max(0, background - tolerance)
    high = min(255, background + tolerance)

    left, right, top, bottom = width, -1, height, -1
    for row in range(height):
        line = pixels[row * width:(row + 1) * width]
        first = last = -1
        for column, value in enumerate(line):
            if value < low or value > high:
                if first < 0:
                    first = column
                last = column
        if first < 0:
            continue
        top = min(top, row)
        bottom = row
        left = min(left, first)
        right = max(right, last)
    if bottom < 0:
        return None
    return {"x": left, "y": top, "w": right - left + 1, "h": bottom - top + 1,
            "background": background}


def decode_fully(path) -> Dict:
    """Decode every packet; report decoder errors and the real frame count."""
    code, _, stderr = ffmpeg(["-v", "info", "-i", str(path), "-f", "null", "-"],
                             check=False)
    frames = None
    for match in re.finditer(r"frame=\s*(\d+)", stderr):
        frames = int(match.group(1))
    errors = [
        line.strip()
        for line in stderr.splitlines()
        if re.search(
            r"(error|corrupt|invalid data|non-monotonous|missing picture|truncat)",
            line,
            re.I,
        )
    ]
    return {"returncode": code, "frames": frames, "errors": errors[:10]}


def measure_loudness(path) -> Dict:
    """Integrated loudness and true peak via EBU R128."""
    _, _, stderr = ffmpeg(
        ["-i", str(path), "-af", "ebur128=peak=true", "-f", "null", "-"], check=False
    )
    result = {"integrated_lufs": None, "true_peak_dbfs": None, "lra": None}
    tail = stderr[stderr.rfind("Summary") :] if "Summary" in stderr else stderr
    integrated = re.search(r"I:\s*(-?[\d.]+|-inf)\s*LUFS", tail)
    peak = re.search(r"Peak:\s*(-?[\d.]+|-inf)\s*dBFS", tail)
    lra = re.search(r"LRA:\s*(-?[\d.]+)\s*LU", tail)
    if integrated and integrated.group(1) != "-inf":
        result["integrated_lufs"] = float(integrated.group(1))
    if peak and peak.group(1) != "-inf":
        result["true_peak_dbfs"] = float(peak.group(1))
    if lra:
        result["lra"] = float(lra.group(1))
    return result


def has_faststart(path) -> Optional[bool]:
    """True when ``moov`` precedes ``mdat`` (ready for progressive playback)."""
    try:
        with open(str(path), "rb") as handle:
            head = handle.read(8 * 1024 * 1024)
    except OSError:
        return None
    moov = head.find(b"moov")
    mdat = head.find(b"mdat")
    if moov == -1:
        return None
    if mdat == -1:
        return True
    return moov < mdat
