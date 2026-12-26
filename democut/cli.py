"""``python -m democut`` -- the engine's command line.

    doctor    what this machine can actually do
    inspect   describe a rush and build a timestamped contact sheet
    render    turn a validated edit-plan.json into a postable folder
    hooks     render each plan.hook_variants entry for A/B comparison
    qa        judge an export that already exists
    style     list, preview or save the few things a look may change
    mcp       serve DemoCut to an AI client, which starts this itself
    serve     the local API, MCP over HTTP and the Studio, for this computer only
    studio    the same, and open the Studio in the browser
    connect   plug DemoCut into Claude, Cursor, VS Code, Codex and others
    openapi   the description of the local API
    do        any operation of that API from a terminal, without a server

The same commands run on macOS, Windows and Linux. There is no shell script
anywhere in the critical path.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from democut import EXPORT, __version__, assets, looks, node, presets
from democut import brand as brand_module
from democut import ffmpeg
from democut import inspect as inspect_module
from democut import platform_support as plat
from democut import qa as qa_module
from democut import style as style_module
from democut import voice as voice_module
from democut.plan import DEFAULT_VOICE, EditPlan, PlanError
from democut.project import ProjectError, slug

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_QA_FAIL = 2
EXIT_QA_REVIEW = 3


# --------------------------------------------------------------------------
# doctor
# --------------------------------------------------------------------------

def _probe_capability(name: str, func) -> Dict:
    """Run one capability probe and record what actually happened."""
    try:
        detail = func()
        return {"name": name, "ok": True, "detail": detail}
    except Exception as exc:  # the point of doctor is to survive failures
        return {"name": name, "ok": False, "detail": str(exc)[:400]}


def collect_doctor(language: str = "fr", voice_dir=None) -> Dict:
    report = {
        "democut": __version__,
        "platform": plat.describe(),
        "export_target": EXPORT,
        "presets": presets.available(),
        "fonts": assets.describe(),
        "checks": [],
        "voice": {},
    }  # type: Dict

    report["motion"] = node.describe()

    binary = ffmpeg.find_ffmpeg()
    probe_binary = ffmpeg.find_ffprobe()
    report["ffmpeg"] = {
        "ffmpeg": binary,
        "ffprobe": probe_binary,
        "ffprobe_fallback": "parse `ffmpeg -i` output" if not probe_binary else None,
        "searched": plat.candidate_paths("ffmpeg"),
    }
    if not binary:
        from democut import first_run
        report["checks"].append(
            {"name": "ffmpeg", "ok": False,
             "detail": "not found on PATH nor in the usual install directories. Install it: "
                       + first_run.install_command("ffmpeg")}
        )
        return report

    code, version_out, _ = ffmpeg.run([binary, "-version"], check=False, timeout=60)
    report["ffmpeg"]["version"] = (
        version_out.splitlines()[0] if code == 0 and version_out else "unknown"
    )
    report["ffmpeg"]["capabilities"] = ffmpeg.capabilities()

    with tempfile.TemporaryDirectory(prefix="democut-doctor-") as tmp:
        work = Path(tmp)
        fonts_rel = assets.stage_fonts(work)

        def encode_h264():
            out = work / "probe.mp4"
            ffmpeg.ffmpeg(
                ["-f", "lavfi", "-i", "testsrc2=size=320x568:rate=30:duration=1",
                 "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
                 "-c:v", "libx264", "-pix_fmt", "yuv420p",
                 "-c:a", "aac", "-ar", "48000",
                 "-movflags", "+faststart", str(out)]
            )
            info = ffmpeg.probe(out)
            video, audio = info.video, info.audio
            if not video or video.codec != "h264" or video.pix_fmt != "yuv420p":
                raise RuntimeError("H.264 yuv420p encode did not come back correctly")
            if not audio or audio.codec != "aac" or audio.sample_rate != 48000:
                raise RuntimeError("AAC 48 kHz encode did not come back correctly")
            if ffmpeg.has_faststart(out) is not True:
                raise RuntimeError("faststart did not move the moov atom")
            return "H.264 yuv420p + AAC 48 kHz + faststart, read back with %s" % (
                info.probed_with
            )

        def probe_fallback():
            out = work / "probe-fallback.mp4"
            if not out.is_file():
                ffmpeg.ffmpeg(
                    ["-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25:duration=2",
                     "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out)]
                )
            parsed = ffmpeg._parse_ffmpeg_identify(
                str(out), ffmpeg.ffmpeg(["-i", str(out)], check=False)[2]
            )
            size = parsed.display_size()
            if size != (640, 360) or not parsed.duration:
                raise RuntimeError("could not read size/duration from `ffmpeg -i`")
            return ("`ffmpeg -i` parsing reads %dx%d, %.2fs -- used because "
                    "ffprobe is absent" % (size[0], size[1], parsed.duration)
                    if not probe_binary else
                    "`ffmpeg -i` parsing works as a backup to ffprobe")

        def burn_subtitles():
            from democut import captions

            cues = [captions.Cue(0.0, 1.0, ["Ça marche : à l'écran", "deuxième ligne"])]
            style = dict(presets.load("studio")["caption"])
            captions.write_ass(cues, work / "probe.ass", style, 1080, 1920)
            out = work / "probe-ass.png"
            ffmpeg.ffmpeg(
                ["-f", "lavfi", "-i", "color=c=black:s=1080x1920:d=1",
                 "-vf", "ass=filename=probe.ass:fontsdir=%s" % fonts_rel,
                 "-frames:v", "1", "-update", "1", out.name],
                cwd=work,
            )
            data, _, _ = ffmpeg.read_gray_frame(out, 0)
            stats = ffmpeg.gray_stats(data)
            if stats["max"] < 128:
                raise RuntimeError("libass drew nothing on the test frame")
            return "libass burned accented French text with the bundled fonts"

        def draw_text():
            text_file = work / "probe.txt"
            plat.write_text(text_file, "Démo — à l'écran : 100 % lisible")
            out = work / "probe-text.png"
            ffmpeg.ffmpeg(
                ["-f", "lavfi", "-i", "color=c=black:s=640x200:d=1",
                 "-vf",
                 "drawtext=fontfile=%s/%s:textfile=probe.txt:expansion=none:"
                 "fontcolor=white:fontsize=40:x=10:y=70"
                 % (fonts_rel, assets.FONT_ROLES["sans_bold"]),
                 "-frames:v", "1", "-update", "1", out.name],
                cwd=work,
            )
            data, _, _ = ffmpeg.read_gray_frame(out, 0)
            if ffmpeg.gray_stats(data)["max"] < 128:
                raise RuntimeError("drawtext drew nothing")
            return "drawtext renders accents from a UTF-8 text file"

        report["checks"].append(_probe_capability("encode_h264_aac", encode_h264))
        report["checks"].append(_probe_capability("probe_without_ffprobe", probe_fallback))
        report["checks"].append(_probe_capability("burn_subtitles_libass", burn_subtitles))
        report["checks"].append(_probe_capability("drawtext_accents", draw_text))

    motion = report["motion"]
    report["checks"].append(
        {"name": "motion_engine", "ok": bool(motion["available"]),
         "detail": ("Remotion %s prerequisites present via %s; browser launch unverified" % (motion["remotion"], motion["npx"]))
                   if motion["available"]
                   else "%s -- `--engine ffmpeg` still works" % motion["reason"]}
    )

    missing_fonts = assets.missing_fonts()
    report["checks"].append(
        {"name": "bundled_fonts", "ok": not missing_fonts,
         "detail": "all present" if not missing_fonts
                   else "missing: %s" % ", ".join(missing_fonts)}
    )

    # Voices: report what each engine really offers for the language.
    engines = voice_module.available_engines(voice_dir)
    for entry in engines:
        engine = voice_module.build_engine(entry["engine"], voice_dir)
        entry["voices"] = engine.list_voices(language) if entry["available"] else []
    report["voice"] = {
        "language": language,
        "selected_engine": voice_module.build_engine("auto", voice_dir, language=language).name,
        "engines": engines,
    }
    engine = voice_module.build_engine("auto", voice_dir, language=language)
    selection = voice_module.select_voice(engine, DEFAULT_VOICE, language)
    speakable = False
    detail = selection.note or "no %s voice available" % language
    if selection.voice or (engine.name in voice_module.PER_SCENE and engine.list_voices(language)):
        try:
            with tempfile.TemporaryDirectory(prefix="democut-speech-probe-") as tmp:
                work = Path(tmp)
                target = work / "voice.wav"
                if engine.name in voice_module.PER_SCENE:
                    # Provided recordings are data: normalise one, without TTS.
                    chosen = engine.list_voices(language)[0]["name"]
                else:
                    chosen = selection.voice
                engine.synthesize("Bonjour, voici une démonstration.", target,
                                  chosen, 180, work)
                duration = voice_module.wav_duration(target)
                if duration <= 0.05:
                    raise voice_module.VoiceUnavailable("engine produced no audible audio")
                levels = ffmpeg.measure_loudness(target)
                if (levels["integrated_lufs"] is None
                        or levels["integrated_lufs"] <= qa_module.SILENCE_FLOOR_LUFS):
                    raise voice_module.VoiceUnavailable("engine produced silence")
                speakable = True
                detail = "%s produced %.2fs of audible audio" % (engine.name, duration)
        except (voice_module.VoiceUnavailable, ffmpeg.FFmpegError, OSError, ValueError) as exc:
            detail = "voice synthesis failed: %s" % exc
    report["checks"].append(
        {"name": "voice_%s" % language, "ok": speakable,
         "detail": detail if speakable else detail +
         "; renders may be silent: needs_review (supply --voice-dir recordings)"}
    )
    return report


def format_doctor(report: Dict) -> str:
    lines = ["DemoCut %s" % report["democut"]]
    platform_info = report["platform"]
    lines.append("platform   : %s, Python %s" % (platform_info["os"],
                                                 platform_info["python"]))
    ffmpeg_info = report.get("ffmpeg", {})
    lines.append("ffmpeg     : %s" % (ffmpeg_info.get("ffmpeg") or "NOT FOUND"))
    if ffmpeg_info.get("version"):
        lines.append("             %s" % ffmpeg_info["version"])
    lines.append(
        "ffprobe    : %s" % (ffmpeg_info.get("ffprobe")
                             or "absent -- falling back to parsing `ffmpeg -i`")
    )
    caps = ffmpeg_info.get("capabilities") or {}
    if caps:
        missing = sorted(name for name, present in caps.items() if not present)
        lines.append("filters    : %s" % ("all required present" if not missing
                                          else "MISSING " + ", ".join(missing)))
    lines.append("fonts      : %s" % ", ".join(
        "%s (%s)" % (font["file"], "ok" if font["present"] else "MISSING")
        for font in report["fonts"]["fonts"]
    ))
    lines.append("presets    : %s" % ", ".join(report["presets"]))
    motion = report.get("motion") or {}
    if motion:
        lines.append(
            "motion     : %s" % ("Remotion %s, Node %s, npx %s"
                                 % (motion.get("remotion"), motion.get("node_version"),
                                    motion.get("npx"))
                                 if motion.get("available")
                                 else "unavailable -- %s" % motion.get("reason"))
        )
        lines.append("             engine chosen by default -> %s"
                     % ("motion" if motion.get("available") else "ffmpeg"))
    for check in report["checks"]:
        lines.append("  [%s] %-24s %s" % ("ok  " if check["ok"] else "FAIL",
                                          check["name"], check["detail"]))
    voice = report.get("voice") or {}
    if voice:
        lines.append("voice (%s) : engine chosen -> %s"
                     % (voice["language"], voice["selected_engine"]))
        for entry in voice["engines"]:
            if entry.get("rights_warning"):
                lines.append("  %s: %s" % (entry["engine"], entry["rights_warning"]))
            if entry["available"]:
                names = ", ".join(item["name"] for item in entry["voices"][:6])
                lines.append("  %-10s available: %s"
                             % (entry["engine"], names or "(no matching voice)"))
            else:
                lines.append("  %-10s unavailable: %s" % (entry["engine"],
                                                         entry["reason"]))
    return "\n".join(lines)


def cmd_doctor(args) -> int:
    report = collect_doctor(args.language, args.voice_dir)
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(format_doctor(report))
    critical = not report.get("ffmpeg", {}).get("ffmpeg")
    failed = [check for check in report["checks"]
              if not check["ok"] and not check["name"].startswith("voice_")
              and check["name"] != "motion_engine"]
    if critical or failed:
        return EXIT_ERROR
    if any(not check["ok"] for check in report["checks"]):
        return EXIT_QA_REVIEW
    return EXIT_OK


# --------------------------------------------------------------------------
# inspect
# --------------------------------------------------------------------------

def cmd_inspect(args) -> int:
    columns, rows = (int(part) for part in args.grid.lower().split("x", 1))
    report = inspect_module.inspect_source(
        args.source, out_dir=args.out, columns=columns, rows=rows,
        exact_duration=not args.fast,
    )
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(inspect_module.format_report(report))
    return EXIT_OK


# --------------------------------------------------------------------------
# render
# --------------------------------------------------------------------------

def resolve_engine(requested: str) -> str:
    """``auto`` means the motion engine when Node and Remotion are there."""
    if requested in ("motion", "ffmpeg"):
        return requested
    return "motion" if node.available() else "ffmpeg"


def cmd_render(args) -> int:
    from democut import motion as motion_module
    from democut import render as render_module

    try:
        plan = EditPlan.load(args.plan)
    except PlanError as exc:
        print("edit plan rejected:", file=sys.stderr)
        for problem in exc.problems:
            print("  - %s" % problem, file=sys.stderr)
        return EXIT_ERROR

    brand = None
    if args.brand:
        try:
            brand = brand_module.load(args.brand)
        except brand_module.BrandError as exc:
            print("brand profile rejected: %s" % exc, file=sys.stderr)
            return EXIT_ERROR

    _apply_voice_options(plan, args)
    _apply_style_options(plan, args, brand)
    warnings = plan.editorial_warnings()
    for warning in warnings:
        print("editorial warning: %s" % warning, file=sys.stderr)

    mode = args.mode
    crf = args.crf if args.crf is not None else (30 if mode == "draft" else 20)
    encode_preset = "ultrafast" if mode == "draft" else "medium"
    skip_qa = args.no_qa or (mode == "draft" and not args.qa)

    out_dir = Path(args.out) if args.out else Path(args.plan).resolve().parent / "out"
    engine = resolve_engine(args.engine)
    if engine == "motion":
        try:
            result = motion_module.render(
                plan,
                out_dir,
                voice_engine=args.voice_engine,
                voice_dir=args.voice_dir,
                keep_work=args.keep_work,
                crf=crf if args.crf is not None else (26 if mode == "draft" else 18),
                draft=mode == "draft",
                use_cache=not args.no_cache,
                brand=brand,
                allow_network=not args.offline,
            )
        except (motion_module.MotionError, motion_module.stage.StageError,
                node.NodeUnavailable) as exc:
            print("motion engine: %s" % exc, file=sys.stderr)
            return EXIT_ERROR
    else:
        result = render_module.render(
            plan,
            out_dir,
            voice_engine=args.voice_engine,
            voice_dir=args.voice_dir,
            keep_work=args.keep_work,
            crf=crf,
            encode_preset=encode_preset,
            use_cache=not args.no_cache,
            brand=brand,
        )
    for warning in result.warnings:
        print("render warning: %s" % warning, file=sys.stderr)
    cache_info = result.report.get("cache", {})
    print("rendered %s (%.2fs, %s engine, %s mode, cache: %d reused / %d rendered)"
         % (result.final, plan.total_duration, engine, mode,
            cache_info.get("hits", 0), cache_info.get("misses", 0)))

    if skip_qa:
        return EXIT_OK
    report = qa_module.run(result.final, out_dir)
    print(report.format())
    if report.status == qa_module.FAIL:
        return EXIT_QA_FAIL
    if report.status == qa_module.REVIEW:
        return EXIT_QA_REVIEW
    return EXIT_OK


# --------------------------------------------------------------------------
# hooks
# --------------------------------------------------------------------------

def _whole_versions(args, plan: EditPlan, brand, out_dir: Path) -> List[Dict[str, Any]]:
    """The whole video once per opening, everything after the opening drawn once."""
    from democut import motion as motion_module
    from democut import openings

    if not plan.hook_variants:
        raise ProjectError("this plan has no hook_variants to render")
    made = []
    for hook in openings.names(plan.raw):
        version = EditPlan(openings.opened_by(plan.raw, hook), plan.base_dir, plan.path)
        _apply_voice_options(version, args)
        _apply_style_options(version, args, brand)
        folder = out_dir / hook
        result = motion_module.render(
            version, folder, voice_engine=args.voice_engine, voice_dir=args.voice_dir, crf=18,
            use_cache=not args.no_cache, brand=brand, share_end=True,
            cache_dir=out_dir / ".cache")
        opening = version.scenes[0]
        made.append({"id": hook, "title": opening.title or opening.headline or opening.voice,
                     "path": str(result.final), "duration": round(version.total_duration, 3),
                     "warnings": list(result.warnings)})
    return made


def cmd_hooks(args) -> int:
    from democut import motion as motion_module
    from democut import render as render_module

    try:
        plan = EditPlan.load(args.plan)
    except PlanError as exc:
        print("edit plan rejected:", file=sys.stderr)
        for problem in exc.problems:
            print("  - %s" % problem, file=sys.stderr)
        return EXIT_ERROR

    brand = None
    if args.brand:
        try:
            brand = brand_module.load(args.brand)
        except brand_module.BrandError as exc:
            print("brand profile rejected: %s" % exc, file=sys.stderr)
            return EXIT_ERROR

    _apply_voice_options(plan, args)
    _apply_style_options(plan, args, brand)
    out_dir = Path(args.out) if args.out else Path(args.plan).resolve().parent / "hooks"
    try:
        results = _whole_versions(args, plan, brand, out_dir) if args.whole else \
            render_module.render_hook_variants(
                plan, out_dir, voice_engine=args.voice_engine, voice_dir=args.voice_dir,
                use_cache=not args.no_cache, brand=brand,
            )
    except (render_module.RenderError, motion_module.MotionError,
            motion_module.stage.StageError, node.NodeUnavailable, ProjectError) as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_ERROR

    if args.json:
        print(json.dumps(results, indent=2, ensure_ascii=False))
    else:
        for item in results:
            print("%s  %.2fs  %s" % (Path(item["path"]).relative_to(out_dir.resolve()),
                                     item["duration"], item["title"]))
            for warning in item["warnings"]:
                print("  warning (%s): %s" % (item["id"], warning), file=sys.stderr)
    return EXIT_OK


# --------------------------------------------------------------------------
# motion-props
# --------------------------------------------------------------------------

def cmd_motion_props(args) -> int:
    from democut import motion as motion_module

    try:
        plan = EditPlan.load(args.plan)
    except PlanError as exc:
        print("edit plan rejected:", file=sys.stderr)
        for problem in exc.problems:
            print("  - %s" % problem, file=sys.stderr)
        return EXIT_ERROR
    brand = None
    if args.brand:
        try:
            brand = brand_module.load(args.brand)
        except brand_module.BrandError as exc:
            print("brand profile rejected: %s" % exc, file=sys.stderr)
            return EXIT_ERROR
    _apply_voice_options(plan, args)
    _apply_style_options(plan, args, brand)
    try:
        written = motion_module.write_props(
            plan, args.out, voice_engine=args.voice_engine,
            voice_dir=args.voice_dir, brand=brand,
        )
    except (motion_module.MotionError, motion_module.stage.StageError) as exc:
        print("motion engine: %s" % exc, file=sys.stderr)
        return EXIT_ERROR
    print("props  -> %s" % written["props"])
    print("public -> %s" % written["public"])
    print("preview: cd motion && npx remotion studio --public-dir=%s --props=%s"
          % (written["public"], written["props"]))
    return EXIT_OK


# --------------------------------------------------------------------------
# voices, script
# --------------------------------------------------------------------------

def cmd_voices(args) -> int:
    """List the voices with their licences, or install an engine in its own venv."""
    from democut import neural, venvs

    if args.action == "install":
        if not args.name:
            print("which one? " + ", ".join(sorted(venvs.SPECS)), file=sys.stderr)
            return EXIT_ERROR
        venvs.install(args.name)
        if not args.no_weights:
            with tempfile.TemporaryDirectory(prefix="democut-install-") as tmp:
                if args.name == "whisper":
                    from democut import speech
                    print("fetching the whisper %s model" % speech.model_name())
                    venvs.run_worker("whisper", {"model": speech.model_name(), "files": [],
                                                 "language": args.language}, tmp,
                                     timeout=7200, online=True)
                else:
                    print("fetching the model and its %s voices" % args.language)
                    print("ready: " + ", ".join(neural.warm_up(args.name, tmp, args.language)))
        print("%s installed" % args.name)
        return EXIT_OK

    listing = []
    for entry in voice_module.available_engines():
        engine = voice_module.build_engine(entry["engine"])
        if entry["available"]:
            voices = engine.list_voices(args.language)
        else:                           # what an installation would bring
            voices = [voice for voice in neural.CATALOGUE.get(entry["engine"], [])
                      if voice["locale"].startswith(args.language)]
        listing.append(dict(entry, voices=voices, credit=neural.CREDITS.get(entry["engine"])))
    if args.json:
        print(json.dumps({"engines": listing, "packages": venvs.describe()},
                         indent=2, ensure_ascii=False))
        return EXIT_OK
    for entry in listing:
        if entry["engine"] in voice_module.PER_SCENE:
            continue
        print("%s%s" % (entry["engine"], "" if entry["available"] else
                        " -- " + str(entry["reason"])))
        if entry["credit"] and entry["available"]:
            print("  credit required: Voix : %s" % entry["credit"])
        for voice in entry["voices"]:
            print("  %-16s %s  %s" % (voice["name"], voice["locale"], " -- ".join(
                voice[key] for key in ("licence", "origin") if voice.get(key))))
    print("recorded")
    print("  your own voice: python -m democut script <plan>, then --voice-file take.m4a")
    print("packages")
    for package in venvs.describe():
        print("  %-11s %s" % (package["name"],
                              "installed" if package["installed"] else package["reason"]))
    return EXIT_OK


def cmd_script(args) -> int:
    """The text to read aloud, scene by scene, with how long each may take."""
    from democut import recorded

    plan = EditPlan.load(args.plan)
    target = Path(args.out) if args.out else Path(args.plan).resolve().parent / "script.md"
    plat.write_text(target, recorded.teleprompter(plan))
    print("script -> %s" % target)
    return EXIT_OK


# --------------------------------------------------------------------------
# assets
# --------------------------------------------------------------------------

def cmd_pictures(args) -> int:
    """What a product shows of itself on its own page, to choose from."""
    from democut import web_assets
    folder = Path(args.out or "pictures")
    try:
        found = web_assets.collect(args.page, folder)
    except web_assets.AssetError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return EXIT_ERROR
    if args.json:
        print(json.dumps({"page": args.page, "folder": str(folder), "pictures": found}, indent=2,
                         ensure_ascii=False))
        return EXIT_OK
    for item in found:
        print("pick %-3d %-7s %4d x %-4d %s" % (item["number"], item["file"], item["width"],
                                                item["height"], item["title"][:70]))
    print("\nLook at them: %s" % (folder / "index.html"))
    print('Use one: "web_image": {"page": "%s", "pick": %d}' % (args.page, found[0]["number"]))
    print("They belong to %s. Use them to show that product, and keep the credit in post.md."
          % found[0]["author"])
    return EXIT_OK


def cmd_assets(args) -> int:
    """Fetch what the plan's overlays ask for, and say under which licence."""
    from democut import web_assets

    plan = EditPlan.load(args.plan)
    wanted = web_assets.requests_of(plan)
    library = web_assets.Library.for_plan(plan, allow_network=not args.offline)
    records = library.ensure(plan, refresh=args.refresh)
    if args.json:
        print(json.dumps({"requested": len(wanted), "assets": records,
                          "warnings": library.warnings}, indent=2, ensure_ascii=False))
    else:
        for line in web_assets.credits(records):
            print("  " + line)
        print("%d of %d asset(s) ready in %s" % (len(records), len(wanted), library.root))
    for warning in library.warnings:
        print("asset warning: %s" % warning, file=sys.stderr)
    return EXIT_OK if len(records) == len(wanted) else EXIT_ERROR


# --------------------------------------------------------------------------
# qa
# --------------------------------------------------------------------------

def cmd_qa(args) -> int:
    report = qa_module.run(args.target, args.out, export_frames=not args.no_frames)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(report.format())
    if report.status == qa_module.FAIL:
        return EXIT_QA_FAIL
    if report.status == qa_module.REVIEW:
        return EXIT_QA_REVIEW
    return EXIT_OK


# --------------------------------------------------------------------------

def _voice_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--voice-engine", default="auto", choices=voice_module.ENGINES,
                        help="auto = your recording if given, Pocket TTS if installed, "
                             "else silence (needs_review)")
    parser.add_argument("--voice", default=None,
                        help="voice name, see `voices list` (overrides the plan)")
    parser.add_argument("--voice-file", default=None,
                        help="your own recording of the whole script, in one take")
    parser.add_argument("--voice-dir", default=None,
                        help="your own recordings, one file per scene id")


def _apply_voice_options(plan: EditPlan, args) -> None:
    if args.voice:
        plan.voice_name = args.voice
        plan.explicit["voice_name"] = True
    if args.voice_file:
        if args.voice_engine not in ("auto", "recorded"):
            raise RuntimeError("--voice-file goes with --voice-engine recorded, not %s"
                               % args.voice_engine)
        args.voice_engine = "recorded"
        plan.voice_file = str(Path(args.voice_file).expanduser().resolve())
    elif args.voice_dir:
        plan.voice_file = None      # the command line wins over the plan's take
    if getattr(args, "offline", False):
        from democut import web_assets
        os.environ[web_assets.OFFLINE_ENV] = "1"    # a cloud voice must see it too


def _style_options(parser: argparse.ArgumentParser) -> None:
    """Values are checked by ``style.parse``, like the plan's and the file's."""
    group = parser.add_argument_group(
        "style", "within the bounds of the look, see `style list`; overrides the plan's "
                 "`style`, which overrides " + style_module.PROJECT_FILE)
    group.add_argument("--look", default=None,
                       help=" | ".join(looks.available()) + "; %s when nothing says otherwise"
                       % looks.DEFAULT)
    group.add_argument("--set", action="append", default=[], metavar="KNOB=VALUE",
                       dest="style_set", help="any knob of the look; repeatable")
    group.add_argument("--accent", default=None, help="a name of the look, or #RRGGBB")
    for knob, values in style_module.CHOICES.items():
        amount = " (any look), or a number" if knob in looks.PORTABLE else " (house look)"
        group.add_argument("--" + knob, default=None, help=" | ".join(values) + amount)
    group.add_argument("--grain", default=None, help="a number")


def _asked_style(args, notices: List[str]) -> Dict:
    problems = []  # type: List[str]
    given = [(knob, getattr(args, knob)) for knob in ("look",) + tuple(style_module.KNOBS)
             if getattr(args, knob) is not None]
    for pair in args.style_set:
        knob, equals, value = pair.partition("=")
        if not equals:
            problems.append("--set: expected KNOB=VALUE, not %r" % pair)
            continue
        given.append((knob.strip(), value.strip()))
    asked = {}  # type: Dict[str, Any]
    for knob, value in given:
        try:    # 334455 is a colour, not a number
            asked[knob] = value if knob == "accent" else float(value)
        except ValueError:
            asked[knob] = value
    found = style_module.parse(asked, problems, notices, "command line")
    if problems:
        raise style_module.StyleError(problems)
    return found


def _project_style(directories, notices: List[str]) -> Dict:
    path = style_module.project_file(directories)
    return style_module.load_project(path, notices) if path else {}


def _print_notices(notices: List[str]) -> None:
    for notice in notices:
        print("style: %s" % notice, file=sys.stderr)


def _apply_style_options(plan: EditPlan, args, brand: Optional[Dict]) -> None:
    from democut import render as render_module

    notices = list(plan.style_notices)
    plan.style = style_module.merge(
        _asked_style(args, notices), plan.style,
        _project_style([plan.base_dir, Path.cwd()], notices))
    plan.style_notices = notices
    _print_notices(render_module.preset_for(plan, brand)[1])


def cmd_style(args) -> int:
    """Show the knobs, try them on a still, or save them for this project."""
    if args.action == "list":
        print(style_module.format_list(colour=sys.stdout.isatty() and not plat.is_windows()))
        return EXIT_OK

    notices = []  # type: List[str]
    asked = _asked_style(args, notices)
    if args.action == "init":
        _print_notices(notices)
        print("wrote %s" % style_module.write_project(
            args.out or Path.cwd(), asked, force=args.force))
        return EXIT_OK

    from democut import style_board

    chosen = style_module.merge(asked, _project_style([Path.cwd()], notices))
    try:
        board, adjusted = style_board.render(chosen, args.out or "style-preview")
    except node.NodeUnavailable as exc:
        print("the preview board is drawn by the motion engine: %s" % exc, file=sys.stderr)
        return EXIT_ERROR
    _print_notices(notices + adjusted)
    print("preview -> %s" % board)
    return EXIT_OK


# --------------------------------------------------------------------------
# mcp, serve, studio, connect, openapi
# --------------------------------------------------------------------------

def cmd_mcp(args) -> int:
    from democut import mcp
    return mcp.serve_stdio(args.projects) or EXIT_OK


def cmd_serve(args) -> int:
    import webbrowser

    from democut import server
    return server.serve(args.projects, args.port, args.allow_host, args.new_token,
                        ready=webbrowser.open if args.open else None)


def cmd_app(args) -> int:
    """An icon to double-click. See :mod:`democut.desktop`."""
    from democut import desktop
    from democut.project import Store

    if args.action == "open":
        return desktop.open_app(args.projects)
    if args.action == "serve":
        return desktop.serve(args.projects, args.port)
    if args.action == "uninstall":
        removed = desktop.uninstall(args.folder)
        for path in removed:
            print("removed %s" % path)
        if not removed:
            print("there is no DemoCut application to remove")
        print("Your projects stay where they are.")
        return EXIT_OK
    made = desktop.install(args.folder, args.python, args.projects)
    print("made %s" % made)
    if made.suffix == ".app" and not desktop.signed(made):
        print("macOS could not sign it: it works, but macOS may ask again at each start whether "
              "it may read your folders. `xcode-select --install` brings the tool; then run this "
              "command again.")
    print("Double-click it, or search for DemoCut. It opens this folder: %s" % desktop.CODE)
    if desktop.guarded(desktop.CODE) or desktop.guarded(Store(args.projects).root):
        print("The first time, macOS asks whether it may read that folder: say yes. After a no, "
              "allow DemoCut in System Settings, Privacy & Security, Files and Folders.")
    return EXIT_OK


def cmd_connect(args) -> int:
    from democut import connect
    from democut.project import Store

    def agreed() -> bool:
        # A script that passes --write has nobody to answer.
        if args.yes or not sys.stdin.isatty():
            return True
        return input("Write this? [y/N] ").strip().lower() in ("y", "yes")

    token = None
    if args.http:
        from democut.server import saved_token
        token = saved_token(Store().root)
    return connect.run(args.client, args.write, args.project, token,
                       "http://127.0.0.1:%d/mcp" % args.port, agreed=agreed)


def cmd_openapi(args) -> int:
    from democut import openapi
    text = openapi.shipped_text()
    if args.write:
        plat.write_text(openapi.SHIPPED, text)
        print("wrote %s" % openapi.SHIPPED)
    else:
        sys.stdout.write(text)
    return EXIT_OK


def _given(schema: Dict, pairs: List[str]) -> Dict[str, Any]:
    """``key=value`` words as the arguments of an operation, typed by its schema."""
    given = {}          # type: Dict[str, Any]
    for pair in pairs:
        key, mark, value = pair.partition("=")
        if not mark:
            raise ProjectError("%r: expected NAME=VALUE" % pair)
        wanted = schema["properties"].get(key, {})
        kinds = wanted.get("type", ())
        kinds = [kinds] if isinstance(kinds, str) else kinds
        if value.startswith("@") and value != "@":
            try:
                value = Path(value[1:]).expanduser().read_text(encoding="utf-8-sig")
            except (OSError, UnicodeDecodeError) as error:
                raise ProjectError("%s: %s cannot be read: %s" % (
                    key, value[1:], getattr(error, "strerror", None) or "it is not a UTF-8 text"))
        if "string" not in kinds or (value == "null" and "null" in kinds):
            try:
                value = json.loads(value)
            except ValueError:
                # One path or one word where a list is wanted.
                value = [value] if "array" in kinds else value
        given[key] = value
    return given


def cmd_do(args) -> int:
    """One operation of the API, on the same projects, without a server."""
    from democut import jobs, operations

    if not args.operation:
        for name, item in sorted(operations.OPERATIONS.items()):
            print("%-20s %s" % (name, item.title))
        return EXIT_OK
    chosen = operations.OPERATIONS.get(args.operation)
    if chosen is None:
        raise ProjectError("no operation %r: `do` alone lists them" % args.operation)
    app = operations.App(args.projects)
    try:
        data = operations.run(app, chosen.name, _given(chosen.input, args.given)).data
        failed = False
        for job in app.jobs.active():       # they would end with this process
            seen = app.jobs.status(job)
            while seen["state"] in jobs.ACTIVE:
                print("%s %3d%% %s" % (job, 100 * seen["progress"], seen["message"]),
                      file=sys.stderr)
                seen = app.jobs.wait(job, 5)
            failed = failed or seen["state"] != jobs.DONE
            if "queue" in data:
                data["queue"] = app.queue.view()
            else:
                data = dict(data, job=seen)
    finally:
        app.close()
    print(json.dumps(data, indent=2, ensure_ascii=False))
    return EXIT_ERROR if failed else EXIT_OK


def cmd_radar(args) -> int:
    """What is worth a video this week, and what was kept."""
    from democut import operations

    app = operations.App(args.projects)
    try:
        for name, decision in [(name, "keep") for name in args.keep] + [
                (name, "refuse") for name in args.refuse]:
            data = operations.run(app, "judge_subject", {"repo": name, "decision": decision}).data
            print("%s: %s" % (name, decision))
        if args.keep or args.refuse:
            return EXIT_OK
        data = operations.run(app, "find_subjects", {
            "topic": args.topic, "count": args.count, "again": args.refresh}).data
    finally:
        app.close()
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return EXIT_OK
    for title, subjects in (("Kept", data["kept"]), ("Rising", data["subjects"])):
        if subjects:
            print(title)
        for item in subjects:
            why = ["%s stars" % item["stars"]]
            if item["week"] is not None:
                why.append("+%d this week" % item["week"])
            if item["hn"]:
                why.append("%(points)d points on Hacker News" % item["hn"])
            why += ["%s to film (%s)" % (item["film"]["ease"], item["film"]["place"]),
                    item["licence"] or "licence to check"]
            print("  %s\n    %s\n    %s" % (item["url"], item["about"], ", ".join(why)))
            for warning in item["warnings"]:
                print("    ! " + warning.replace("_", " "))
    for note in data["notes"]:
        print("Note: " + note)
    return EXIT_OK


def cmd_film(args) -> int:
    """A recording of a page being used, without anybody filming."""
    from democut import operations

    given = {"project": slug(args.project, "project"), "url": args.url, "view": args.view, "rehearse": args.rehearse}
    if args.steps:
        source = Path(args.steps)
        try:
            given["steps"] = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ProjectError("%s: not a list of steps in JSON: %s" % (source, exc))
    if args.name:
        given["name"] = args.name
    app = operations.App(args.projects)
    try:
        if not any(item.id == given["project"] for item in app.store.list()):
            given["project"] = operations.run(app, "create_project",
                                              {"name": args.project}).data["id"]
        data = operations.run(app, "film_page", given).data
        folder = app.store.open(data["project"]).folder
    finally:
        app.close()
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return EXIT_OK
    print("%s\n  %s" % (data["title"] or data["address"], data["address"]))
    if data["input"]:
        print("  recording: %s (%.1f s)" % (folder / data["input"]["file"],
                                            data["input"]["media"]["duration"]))
    print("  picture:   %s" % (folder / data["pictures"][0]["file"]))
    for item in data["gestures"]:
        print("  %6.2f  %s %s" % (item["at"], item["do"], item["what"]))
    if args.rehearse:
        print("What can be used there:")
        for item in data["things"]:
            print("  %-10s %s%s" % (item["kind"][:10], item["target"],
                                    "" if item["in_view"] else "  (further down)"))
    for note in data["notes"]:
        print("Note: " + note)
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m democut",
        description="DemoCut: a real demo recording into a postable vertical video.",
    )
    parser.add_argument("--version", action="version", version="democut " + __version__)
    subparsers = parser.add_subparsers(dest="command")

    doctor = subparsers.add_parser(
        "doctor", help="check what this machine can really do")
    doctor.add_argument("--json", action="store_true")
    doctor.add_argument("--language", default="fr", help="voice language to look for")
    doctor.add_argument("--voice-dir", default=None,
                        help="directory of pre-recorded narration to check")
    doctor.set_defaults(func=cmd_doctor)

    inspect_parser = subparsers.add_parser(
        "inspect", help="describe a rush and build a timestamped contact sheet")
    inspect_parser.add_argument("source")
    inspect_parser.add_argument("--out", default=None,
                                help="directory for contact-sheet.jpg and inspect.json")
    inspect_parser.add_argument("--grid", default="4x3", help="contact sheet grid, WxH")
    inspect_parser.add_argument("--fast", action="store_true",
                                help="trust the container duration, do not decode")
    inspect_parser.add_argument("--json", action="store_true")
    inspect_parser.set_defaults(func=cmd_inspect)

    render_parser = subparsers.add_parser(
        "render", help="render a validated edit-plan.json")
    render_parser.add_argument("plan")
    render_parser.add_argument("--out", default=None, help="output directory")
    render_parser.add_argument("--engine", default="auto",
                               choices=["auto", "motion", "ffmpeg"],
                               help="motion = Remotion (default when Node is "
                                    "present), ffmpeg = the filter renderer")
    _voice_options(render_parser)
    _style_options(render_parser)
    render_parser.add_argument("--keep-work", action="store_true",
                               help="keep the intermediate .work directory")
    render_parser.add_argument("--crf", type=int, default=None,
                               help="override the final encode's CRF (default: 20 "
                                    "final, 30 draft)")
    mode_group = render_parser.add_mutually_exclusive_group()
    mode_group.add_argument("--draft", dest="mode", action="store_const", const="draft",
                            help="fast iteration: lower quality, skips QA unless --qa")
    mode_group.add_argument("--final", dest="mode", action="store_const", const="final",
                            help="full quality, QA runs unless --no-qa (default)")
    render_parser.set_defaults(mode="final")
    render_parser.add_argument("--qa", action="store_true",
                               help="run QA even in --draft mode")
    render_parser.add_argument("--no-qa", action="store_true",
                               help="skip the QA pass after rendering")
    render_parser.add_argument("--no-cache", action="store_true",
                               help="ignore and do not write the per-scene segment/voice cache")
    render_parser.add_argument("--brand", default=None,
                               help="path to a brand-profile JSON (colours/voice/"
                                    "source_label overrides)")
    render_parser.add_argument("--offline", action="store_true",
                               help="use cached web assets only, never the network")
    render_parser.set_defaults(func=cmd_render)

    hooks_parser = subparsers.add_parser(
        "hooks", help="render each plan.hook_variants entry for A/B comparison")
    hooks_parser.add_argument("plan")
    hooks_parser.add_argument("--out", default=None, help="output directory")
    hooks_parser.add_argument("--whole", action="store_true",
                              help="the whole video once per opening, the one on air included, "
                                   "with the motion engine; what follows the opening is drawn "
                                   "once. Without it, each variant alone, with FFmpeg")
    _voice_options(hooks_parser)
    _style_options(hooks_parser)
    hooks_parser.add_argument("--no-cache", action="store_true",
                              help="ignore and do not write the per-scene segment/voice cache")
    hooks_parser.add_argument("--brand", default=None,
                              help="path to a brand-profile JSON")
    hooks_parser.add_argument("--json", action="store_true")
    hooks_parser.set_defaults(func=cmd_hooks)

    props_parser = subparsers.add_parser(
        "motion-props",
        help="write the Remotion props and public directory without rendering")
    props_parser.add_argument("plan")
    props_parser.add_argument("--out", default=".motion-preview",
                              help="directory for props.json and public/")
    _voice_options(props_parser)
    _style_options(props_parser)
    props_parser.add_argument("--brand", default=None)
    props_parser.set_defaults(func=cmd_motion_props)

    voices_parser = subparsers.add_parser(
        "voices", help="list voices and licences, or install a speech engine")
    voices_parser.add_argument("action", choices=["list", "install"], nargs="?",
                               default="list")
    voices_parser.add_argument("name", nargs="?", default=None,
                               help="pocket, kyutai-mlx or whisper")
    voices_parser.add_argument("--language", default="fr")
    voices_parser.add_argument("--no-weights", action="store_true",
                               help="install the package, do not fetch its model yet")
    voices_parser.add_argument("--json", action="store_true")
    voices_parser.set_defaults(func=cmd_voices)

    style_parser = subparsers.add_parser(
        "style", help="the look: list the choices, preview one, or save it")
    style_parser.add_argument("action", choices=["list", "preview", "init"], nargs="?",
                              default="list")
    _style_options(style_parser)
    style_parser.add_argument("--out", default=None,
                              help="preview: directory for style-board.png (default "
                                   "style-preview); init: directory of the project")
    style_parser.add_argument("--force", action="store_true",
                              help="init: replace an existing " + style_module.PROJECT_FILE)
    style_parser.set_defaults(func=cmd_style)

    script_parser = subparsers.add_parser(
        "script", help="write script.md, the narration to read when recording yourself")
    script_parser.add_argument("plan")
    script_parser.add_argument("--out", default=None, help="default: beside the plan")
    script_parser.set_defaults(func=cmd_script)

    pictures_parser = subparsers.add_parser(
        "pictures", help="list a product's own pictures from its page, to show the real thing")
    pictures_parser.add_argument("page", help="for example https://openai.com/codex/")
    pictures_parser.add_argument("--out", help="folder (default: pictures)")
    pictures_parser.add_argument("--json", action="store_true")
    pictures_parser.set_defaults(func=cmd_pictures)

    assets_parser = subparsers.add_parser(
        "assets", help="fetch the licensed images, logos and emoji a plan asks for")
    assets_parser.add_argument("plan")
    assets_parser.add_argument("--refresh", action="store_true",
                               help="fetch again what is already cached")
    assets_parser.add_argument("--offline", action="store_true",
                               help="report what is cached, never touch the network")
    assets_parser.add_argument("--json", action="store_true")
    assets_parser.set_defaults(func=cmd_assets)

    qa_parser = subparsers.add_parser("qa", help="judge an export")
    qa_parser.add_argument("target", help="path to final.mp4")
    qa_parser.add_argument("--out", default=None,
                           help="deliverables directory (defaults to the video's)")
    qa_parser.add_argument("--no-frames", action="store_true",
                           help="do not export the inspected frames as PNG")
    qa_parser.add_argument("--json", action="store_true")
    qa_parser.set_defaults(func=cmd_qa)

    mcp_parser = subparsers.add_parser(
        "mcp", help="serve DemoCut to an AI client over stdio (the client starts it)")
    mcp_parser.add_argument("--projects", default=None, help="folder of the projects")
    mcp_parser.set_defaults(func=cmd_mcp)

    for name, opens, text in (
            ("serve", False, "local API, MCP over HTTP and Studio, for this computer only"),
            ("studio", True, "the same as serve, and open the Studio in the browser")):
        serve_parser = subparsers.add_parser(name, help=text)
        serve_parser.add_argument("--port", type=int, default=4777, help="0 picks a free one")
        serve_parser.add_argument("--projects", default=None, help="folder of the projects")
        serve_parser.add_argument("--new-token", action="store_true",
                                  help="forget the saved token and make another")
        serve_parser.add_argument("--allow-host", action="append", default=[], metavar="HOST",
                                  help="also answer to this name: the address of a tunnel")
        serve_parser.set_defaults(func=cmd_serve, open=opens)

    app_parser = subparsers.add_parser(
        "app", help="DemoCut as an application: an icon to double-click, no terminal")
    app_parser.add_argument("action", choices=("install", "uninstall", "open", "serve"),
                            help="install or remove the icon; open is what it does")
    app_parser.add_argument("--folder", default=None,
                            help="where to put it (default: the usual place of this system)")
    app_parser.add_argument("--python", default=None, help="the Python it starts with")
    app_parser.add_argument("--projects", default=None, help="folder of the projects")
    app_parser.add_argument("--port", type=int, default=None, help="with serve")
    app_parser.set_defaults(func=cmd_app)

    connect_parser = subparsers.add_parser(
        "connect", help="the lines that plug DemoCut into an AI client")
    connect_parser.add_argument("client", choices=(
        "claude-desktop", "claude-code", "cursor", "vscode", "windsurf", "codex", "zed",
        "lmstudio", "generic"))
    connect_parser.add_argument("--write", action="store_true",
                                help="show the change, back the file up, then write it")
    connect_parser.add_argument("--yes", action="store_true", help="do not ask before writing")
    connect_parser.add_argument("--project", default=None, metavar="FOLDER",
                                help="for this folder only, when the client can")
    connect_parser.add_argument("--http", action="store_true",
                                help="use the address of `serve` instead of starting a server")
    connect_parser.add_argument("--port", type=int, default=4777, help="with --http")
    connect_parser.set_defaults(func=cmd_connect)

    film_parser = subparsers.add_parser(
        "film", help="film a page being used: a site, or your app on localhost")
    film_parser.add_argument("project", help="project id, created when missing")
    film_parser.add_argument("url")
    film_parser.add_argument("--steps", default=None, metavar="FILE",
                             help="a JSON list: [{\"do\": \"click\", \"target\": \"Export\"}]; "
                                  "down the page without it")
    film_parser.add_argument("--view", choices=("tall", "phone", "wide"), default="tall")
    film_parser.add_argument("--rehearse", action="store_true",
                             help="try it without recording, and list what can be used there")
    film_parser.add_argument("--name", default=None, help="what to call the recording")
    film_parser.add_argument("--json", action="store_true")
    film_parser.add_argument("--projects", default=None, help="folder of the projects")
    film_parser.set_defaults(func=cmd_film)

    radar_parser = subparsers.add_parser(
        "radar", help="find what to show: young public repositories on the rise")
    radar_parser.add_argument("--topic", default="", help="words to look for: cli, rust")
    radar_parser.add_argument("--count", type=int, default=10)
    radar_parser.add_argument("--refresh", action="store_true",
                              help="ask again instead of using the list of the day")
    radar_parser.add_argument("--keep", action="append", default=[], metavar="OWNER/NAME")
    radar_parser.add_argument("--refuse", action="append", default=[], metavar="OWNER/NAME")
    radar_parser.add_argument("--json", action="store_true")
    radar_parser.add_argument("--projects", default=None, help="folder of the projects")
    radar_parser.set_defaults(func=cmd_radar)

    openapi_parser = subparsers.add_parser(
        "openapi", help="print the OpenAPI description of the local API")
    openapi_parser.add_argument("--write", action="store_true",
                                help="write it to docs/openapi.json")
    openapi_parser.set_defaults(func=cmd_openapi)

    do_parser = subparsers.add_parser(
        "do", help="run one operation of the API: do review_page project=my-app")
    do_parser.add_argument("operation", nargs="?", default=None,
                           help="its name; without one, all are listed")
    do_parser.add_argument("given", nargs="*", metavar="NAME=VALUE",
                           help="its arguments; NAME=@file reads the value from a file")
    do_parser.add_argument("--projects", default=None, help="folder of the projects")
    do_parser.set_defaults(func=cmd_do)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])
    if not getattr(args, "func", None):
        parser.print_help()
        return EXIT_ERROR
    try:
        return args.func(args)
    except (PlanError, ProjectError, style_module.StyleError) as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_ERROR
    except ffmpeg.FFmpegError as exc:
        print("ffmpeg: %s" % exc, file=sys.stderr)
        return EXIT_ERROR
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
