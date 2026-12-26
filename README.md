![DemoCut — Your code, in motion. Three vertical cuts of the same terminal session.](docs/democut.png)

# DemoCut

**Turn screen recordings and terminal output into vertical product demos.** Pick the moments worth showing, frame the action for a phone and render a captioned MP4 on your own machine.

[Watch the demos](https://abtinezm.github.io/democut/) · [Quickstart](#quickstart) · [Studio](#the-studio) · [All 11 looks](GUIDE.md#looks) · [MCP & HTTP](docs/INTEGRATIONS.md) · [Full guide](GUIDE.md)

## Quickstart

Download the repository via **Code → Download ZIP** or clone it. Open a terminal in the project folder. You need Python 3.9+ and FFmpeg with `libx264`, `libass` and `drawtext`. On Windows, replace `python3` with `py`.

Try the [English example](examples/cli/edit-plan.en.json) without Node, an AI account or a voice download:

```sh
python3 -m democut render examples/cli/edit-plan.en.json --engine ffmpeg --voice-engine none --offline --out out
```

Open **`out/final.mp4`**. Expect `needs_review` (exit code `3`): this sample deliberately skips narration and uses the simpler FFmpeg renderer. Check `out/qa.json` for the individual results. No MP4? Run `python3 -m democut doctor` and check the [requirements](GUIDE.md#requirements).

## The Studio

For the motion styles shown above, install the optional renderer with Node.js 18+ and npm. Then open the local editor:

```sh
npm ci --prefix motion
python3 -m democut studio
```

Select **EN** if needed, then **Try with an example**. For your own project, drop in a recording, choose the moment to zoom in on and compare the opening cuts. Record your own narration or [choose a voice](GUIDE.md#the-voice).

![DemoCut Studio: import a recording or start with a built-in example](docs/studio/home.jpg)

## One edit plan, different cuts

A small [JSON file](GUIDE.md#the-edit-plan) holds the shots, captions and timings. Keep it in Git. Change the look without recording the whole walkthrough again.

```sh
python3 -m democut render examples/cli/edit-plan.en.json --engine motion --look riso-zine --offline --voice-engine none --draft --out out/riso
```

Replace `riso-zine` with `swiss-brutal` or `neon-arcade` to compare. Drafts skip the full quality check. Remove `--draft` for a final render and review the report before sharing.

| Inside a final export | What to check |
| --- | --- |
| `final.mp4` · `cover.png` | A 1080 × 1920 video and a cover for the feed |
| `captions.srt` · `post.md` | Subtitle timings, draft copy and credits |
| `contact-sheet.jpg` · `qa.json` | Key frames and [checks](GUIDE.md#qa) for framing, captions and audio |

## Build it into your workflow

- **AI clients:** connect [Claude Code, Cursor or another MCP client](docs/INTEGRATIONS.md#connect-an-ai-client). The renderer also works without a model.
- **Scripts:** start the [local HTTP API](docs/INTEGRATIONS.md#the-http-api) and inspect the [OpenAPI schema](docs/openapi.json).
- **Privacy:** local files stay on your machine for the offline example. Online sources, hosted speech and publishing integrations are separate choices. [Read the safety notes](GUIDE.md#safety).

## License

DemoCut code is [MIT](LICENSE). [Fonts](docs/FONTS.md), [emoji](democut/assets/emoji/LICENSE.txt), [voices](GUIDE.md#licences-and-credits) and [Remotion](https://www.remotion.dev/license) have their own terms.

The previews include cropped and recolored photographs found via Openverse: [Zenith Z-19 Terminal](https://www.flickr.com/photos/15587432@N02/3281139507) by ajmexico and [Typewriter Keys](https://www.flickr.com/photos/26756905@N07/2748289822) by hill.josh, both under [CC BY 2.0](https://creativecommons.org/licenses/by/2.0/). The narration in the web previews is AI-generated with ElevenLabs (voice: Liam). See [third-party notices](THIRD_PARTY_NOTICES.md).

Built by **Abtin Mahi**.
