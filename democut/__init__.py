"""DemoCut: turn a real product demo into a vertical, ready-to-post short video.

The package is a plain CLI engine: it takes a validated ``edit-plan.json`` and
renders it with FFmpeg. No network access, no paid API, no Claude required.
"""

__version__ = "0.1.0"

# Export spec for P0 (see BRIEF.md). The renderer and the QA gate both read it
# from here so they can never drift apart.
EXPORT = {
    "width": 1080,
    "height": 1920,
    "fps": 30,
    "video_codec": "h264",
    "pix_fmt": "yuv420p",
    "audio_codec": "aac",
    "audio_rate": 48000,
    "min_duration": 20.0,
    "max_duration": 35.0,
}
