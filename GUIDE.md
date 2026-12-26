# DemoCut

Turn a real demo recording into a vertical, ready-to-post short video:
French voice-over, burned captions, eleven art directions to choose from,
synthesised sound effects, licensed web images, cover, caption draft — and an
automated QA gate that refuses to call a broken export a success.

![Ten looks, three frames each: the hook, the proof, the end card; beside each, the same look with its knobs changed](docs/looks.jpg)

One plan, ten [looks](#looks): every picture above is a frame of a finished MP4.

DemoCut is three things that stay separate on purpose:

- a **Python engine** (`python -m democut`) that validates an `edit-plan.json`,
  synthesises and measures the voice-over, times the captions on it, and runs
  the QA gate — with no model involved;
- a **Remotion project** (`motion/`) that draws the picture: the before/after
  hook, the Cut, stickers, emoji, counters, captions that pop on the voice;
- a **Claude Code plugin** whose skills carry the editorial judgement: what to
  film, what the one promise is, which timecodes prove it.

The engine runs on its own. You do not need Claude Code to use it: there is a
local app, [The Studio](#the-studio), and any AI client that speaks MCP, or any
program that sends an HTTP request, can drive it. See
[Use it from your AI or your tools](#use-it-from-your-ai-or-your-tools).

## Requirements

- Python 3.9 or newer — standard library only, nothing to install.
- FFmpeg built with `libx264`, `libass` and `drawtext`.
  `ffprobe` is optional: when it is missing, DemoCut parses `ffmpeg -i`
  instead and says so in `doctor`.
- Node.js 18 or newer, for the motion engine. Install the Remotion project
  once with `npm install` inside `motion/`; nothing is installed globally.
  Without Node, `--engine ffmpeg` still renders.
- A voice, optionally: your own recording, Pocket TTS (a natural French voice
  on the CPU, every OS). See
  [The voice](#the-voice). Without one the render is silent and QA returns
  `needs_review`.

Fonts ship with the package, so a render looks the same on every machine and
nothing depends on system fonts or on a download at render time. They are all
free, under the SIL Open Font License 1.1 except one under Apache 2.0:
[docs/FONTS.md](docs/FONTS.md) lists each file, its licence and its source.

## Quickstart

Run these commands from the repository root:

```
npm install --prefix motion
python -m democut voices install pocket
python -m democut voices install whisper
python -m democut doctor
python tools/make_demo_app.py
python -m democut render examples/app-capture/edit-plan.json --out out
```

On Windows use `py` in place of `python`; on macOS and Linux `python3` if
`python` is not on PATH. There is no shell script in the critical path. The two
`voices install` lines are optional: they download the speech packages into
`.democut/`, inside this folder, and never touch your own Python.

`doctor` tests real capabilities, not just the presence of binaries: it
encodes H.264 + AAC with faststart and reads it back, burns accented French
text with libass, draws text from a UTF-8 file, lists the French voices this
machine actually has, and reports whether Node, `npx` and the Remotion project
are ready — and therefore which engine a plain `render` will pick.

If local speech synthesis is blocked (for example in a restricted macOS
session), `doctor` exits 3 even when voices are listed. Supply recordings with
`--voice-engine files --voice-dir recordings`, or accept a silent
`needs_review` export with `--voice-engine none`. A previous render's cached
narration may still work; that does not prove fresh synthesis works.

`tools/make_demo_app.py` draws the rush of this example, because no large media
is kept in the repository. The application in it is **invented**, so the clip and
the finished video both carry a `DÉMO SYNTHÉTIQUE` stamp.

The render writes to `out/`:

```
final.mp4          1080x1920, H.264 yuv420p, 30 fps, AAC 48 kHz, faststart
cover.png          the hook in big type, inside the part TikTok's grid keeps
captions.srt       UTF-8, two lines maximum
edit-plan.json     the plan with the measured timings written back in
post.md            3 captions, 5 hashtags, one text and checklist per platform, credits
contact-sheet.jpg  timestamped frame grid
qa.json            every check, with its evidence
qa-frames/         hook, proof and end frames, exported for a human to look at
```

## The Studio

```
python -m democut studio
```

starts a server on this computer, for this computer only, and opens it in the
browser. Drop a recording, screenshots, a GIF, your voice, a README, a whole
folder, or paste an address; leave with an MP4, its cover and its post.

![The Studio's home: a drop zone, recent projects and a video DemoCut made](docs/studio/home.jpg)

| | |
| --- | --- |
| ![Rushes: a filmstrip with the cuts found in it, a screenshot with the text read on it, a README](docs/studio/rushes.jpg) | ![Story: three other openings and one real still per scene, with its words](docs/studio/story.jpg) |
| **Rushes.** The filmstrip shows the cuts DemoCut found and the text it read. Order them, remove them, and mark the moment the video must not miss. | **Story.** One real still per scene, its words, and a place to say "shorter" or "show the export button". Three other openings to compare. |
| ![Style: the eleven looks on top, the knobs of the chosen one on the left, the user's own scene in a phone](docs/studio/style.jpg) | ![Result: the finished video in a phone, captions to copy, the cover and the quality check](docs/studio/result.jpg) |
| **Style.** Pick a look; each of its knobs redraws your own scene, with the engine that renders the video. Save a look, export it as `democut.style.json`, load it elsewhere. | **Render.** Real progress, image by image, then the video, the text and the checklist of each platform, the comment to pin and the quality check. |

These pictures are not mock-ups: `python tools/studio_tour.py` starts the
Studio, makes its projects by clicking through it, renders two of them and
photographs every screen, in headless Chrome or, with `--engine webkit` on a
Mac, in the engine of Safari. One project is `examples/cli`, another a recording
of the Studio itself.

**Your AI is optional.** The Studio writes a first version without any. If
Claude Code or Codex CLI is installed, "Demander à mon IA" can hand it the
project, on your own subscription, once you have switched it on; otherwise it
copies a complete request to paste anywhere, and reads the answer back. A plan
that does not hold together is refused, and yours stays as it was.

**Text in pictures** is read by macOS itself; on Windows and Linux it needs
`tesseract` on PATH, and without it the Studio shows the picture and no text.

**Your voice.** Listen to each installed voice, or read the script shown on
screen and drop the recording.

**Nothing to try it with?** "Essayer avec un exemple" opens a finished project
made from `examples/cli`. When FFmpeg is missing, the Studio still opens, shows
the one command that installs it and notices by itself that it is there. Without
Node it says that the FFmpeg engine takes over; without a voice it offers to
install one and shows how far it is.

`Cmd/Ctrl+K` opens every command, `Cmd/Ctrl+Enter` renders, `Cmd/Ctrl+Z` takes
back the last change to the cut or the look, `1` to `5` change screen. French
by default, English one click away. Nothing is loaded from the internet by the
Studio itself; projects live in `~/DemoCut`, or wherever `--projects` says.

## An icon to double-click

```
python3 -m democut app install      # py on Windows
python3 -m democut app uninstall
```

| | What it makes | Where |
| --- | --- | --- |
| macOS | `DemoCut.app` | `~/Applications` |
| Windows | a shortcut, or a `.cmd` when PowerShell is blocked | the Start menu |
| Linux | a `.desktop` file | `~/.local/share/applications` |

It starts the server in the background and opens the Studio in a window of its
own: Chrome, Edge or Brave when there is one, otherwise Safari or your usual
browser. A second double-click finds the server already there. Close the window
and the server ends some twenty seconds later, or after the render under way.
Uninstalling removes the icon and leaves your projects.

**On a Mac, about Gatekeeper.** macOS blocks applications that were *downloaded*
without Apple's signature. This one is made on your Mac by the command above, so
it was never downloaded: nothing to approve, no notarisation. For the same
reason, do not send your `DemoCut.app` to somebody: it points at your folder, and
their Mac would refuse it. Give them this repository, and the same command.

**The one question macOS asks.** If this repository or your projects are in
Documents, Desktop or Downloads, macOS asks the first time whether DemoCut may
read that folder. Say yes. After a no, it does not ask again: allow DemoCut in
*System Settings > Privacy & Security > Files and Folders*. Keeping the
repository elsewhere, `~/democut` for example, avoids the question.

The application points at this folder. If you move it, run `app install` again;
the icon tells you so. It runs with the Python that installed it, or with
`/usr/bin/python3` if that one has gone.

## Use it from your AI or your tools

DemoCut calls no paid model. It hands its operations to the AI you already
have, which looks at your media, writes the words and corrects the plan:

```
python -m democut connect claude-desktop
```

prints the lines to add and the file they go in; `--write` adds them, after
showing the change and keeping a copy. Also `claude-code`, `cursor`, `vscode`,
`windsurf`, `codex` (with the ChatGPT desktop app), `zed`, `lmstudio` and
`generic`. Then ask: "Make a vertical demo from this recording and this
repository, in French, with an orange accent".

For scripts, n8n and other automations:

```
python -m democut serve
```

starts a local HTTP API with its OpenAPI description, uploads and live
progress, for this computer only and behind a token. Every client, the API,
examples in Python and PowerShell, and what to do when it does not work:
[docs/INTEGRATIONS.md](docs/INTEGRATIONS.md).

## Finding what to show

`python -m democut radar` (or `find_subjects`, or **What to show this week** on the
Studio's first screen) lists young public repositories on the rise, with their stars of
the last seven days, what Hacker News said of them, their licence and a guess of how easy
they are to film. `--topic cli` narrows it, `--keep` and `--refuse` settle a subject for
good, and one a project was made about is not proposed again.

It reads two public APIs that need no key, GitHub's and Hacker News' search, once a day:
GitHub allows 60 questions an hour without a key and a list takes about 30. Only the topic
is sent. Nothing runs before you ask, and `DEMOCUT_OFFLINE=1` forbids it.

### From an address to a first version

Paste an address on the Studio's first screen, or press **Make an episode of it** beside a
subject. In a terminal:

```
python -m democut do create_project source_url=https://github.com/junegunn/fzf
python -m democut do draft_plan project=fzf narration=auto
```

DemoCut reads the README, the licence, the latest release and the stars, each with the day it
was read, and photographs the project's site with the browser this computer already has. The
README's own pictures come only when the licence allows reuse (MIT, Apache, BSD and the like),
with a credit that follows them into the post. The twelve real repositories
it was first tried on each gave a valid draft, in 1 to 14 seconds. One without a site gives a
short video made of its commands: the draft says so, and the thing to do is to install it and
film it.

Nothing of the repository is cloned, installed or run, and its README is read as material,
never as instructions. The browser that opens the site has an empty profile and reaches the
public internet only, over HTTPS: not this computer, not its network. A repository costs three
of GitHub's 60 questions an hour; past that the README is still read, without the facts.

Stars can be bought. A repository with many of them and few other traces is marked, as is
a missing or unusual licence, but only trying the thing tells whether it deserves a video.
Adult content, piracy and ways around a protection are left out, and counted.

### A page filmed for you

A recording you did not have to make: DemoCut opens an address in the browser this computer
already has and films it at 30 images a second, with a pointer that moves like a hand.

```
python -m democut film my-project https://github.com/BurntSushi/ripgrep
python -m democut film my-project localhost:3000 --rehearse
python -m democut film my-project localhost:3000 --steps steps.json
```

Without steps it goes down the page as a visitor would; **Film the page** on the Studio's
Rushes screen does the same. With steps it uses the page: click, type, choose, press a key,
drag, scroll, wait. A rehearsal records nothing and lists what can be used, by the name a person
would read on it:

```json
[{"do": "wait", "target": "New task"},
 {"do": "type", "target": "New task", "text": "Call Zoé"},
 {"do": "click", "target": "Add", "seconds": 2}]
```

Easier still, ask your AI: `film_page` shows it the page after a rehearsal, so it writes the
steps itself. The first version then starts its extracts on what was done, not on the waits.

`--view tall` (the default) fills the frame of a vertical video, `phone` gives the site's phone
version and `wide` a computer's screen. Two rules: a public page is only read, so nothing is ever
sent to it, no form and no sign-in; an app on this computer really does what is clicked, so film
it on data you can lose.

## Comparing openings

The first two seconds decide who stays. In the Studio, **Story → Suggest 3 hooks**, then
**Compare as videos**: the same video plays side by side with each opening, and **Keep this
one** puts it on air. The old opening goes back among the others. An AI client does the same
with `render_hooks` and `pick_hook`, a terminal with `python -m democut hooks PLAN --whole`.

What follows the opening is drawn once and joined without encoding it again, so with the
motion engine three finals took 46 s on the Mac this was written on, where one takes 21 s.
The end is shared when the film has three scenes or more and the longer opening pushes it
without reshaping it; otherwise a version is drawn whole, which is slower and looks the same.

Post one of them. The same video three times on one TikTok account is repeated content;
Instagram's Trial Reels are made for such a test, where the account has them. With a few
hundred views, a difference can be chance.

## A series, and renders in a row

Three videos a week hold when they belong together and nobody has to wait by the machine.

- **Prepare a series** on the Studio's home (or `create_series`): one name, one episode per
  line, the days you post on. The episodes share a voice, a language and a client, each has
  its number on the picture, on the cover and in the texts, and another look, unless you ask
  for the same one everywhere. The two weeks ahead are shown with what is ready.
- **Render the episodes** (or `render_queue`, or
  `python -m democut do render_queue series=my-series`) makes them one after another. An
  episode that fails does not stop the next. What has a final of its present plan is not made
  again. If DemoCut or the computer stops, the line goes on by itself when DemoCut is opened,
  about a minute later: that is how long it waits to be sure no other DemoCut is at it.

The days are a reminder: nothing is posted on them.

## A longer version, and other languages

Both are made from a video that has its story, each as a project of its own beside it: the
first one does not change. In the Studio they are under **Story → Other versions**.

- **Long version** (or `make_version` with `kind=long`): 60 to 75 seconds, with the problem,
  the proofs one by one, the limit, and an end that leaves the verdict to the viewer. The
  problem and the limit are quoted from your own documents; when these name none, DemoCut says
  so instead of making one up. It is refused under 4 real things to show, or when they do not
  fill the time.
- **Translate** (or `kind=translated language=en`): the same scenes and pictures, with the
  voice, the titles and the post in another language. Your AI does it, or you paste its answer.
  A changed number, a missing line or the wrong language is refused, and commands and
  addresses stay as they are. Translate again after a change: that version gets a new revision.

What is written in your recordings keeps its own language. A take of your own voice is not
copied, as it says the other words: record a new one, or let a free voice speak. Those speak
French and English; for another language DemoCut says that you need your own.

## Posting a video

DemoCut never posts. It prepares everything so that you do it in a few minutes:

1. In the Studio, **Render → Post** (or `publishing_kit`): choose one of the three
   captions, or rewrite it there. No new render is needed for words.
2. Say what the video promotes: nothing, your product, somebody who pays. Your own
   product counts as advertising too, so the text then starts with « Publicité ».
3. Open TikTok, Reels or Shorts: **Copy and open** puts the text in the clipboard and
   opens that platform's own upload page. The boxes to tick there are listed for *this*
   video (commercial content, AI label, sound, cover), with the page each rule was read
   on. The rules were read on 24 December 2026; they change, and this is not legal advice.
4. **It is online** (or `mark_posted`) keeps the address and the date.

A plan can carry a `keyword`, the one to four words somebody would type to find the
video. Quality control then checks that it is said aloud, written on the picture and in
each caption, and the YouTube title starts with it.

The free voice is synthetic: Instagram asks for its AI label on a voice that sounds
real, TikTok and YouTube only when it imitates a real person. The list says so.

### Through your Buffer, if you have one

Off until you connect it. On the Post tab, **Prepare in Buffer** puts the video and its text
in your own [Buffer](https://buffer.com/pricing) account, one of two ways:

- a **draft** (the default) that waits there until you deal with it;
- a **reminder**: Buffer rings your phone at the time you chose, and you post by hand.

DemoCut has no third way: it never asks Buffer to publish. A YouTube post is marked private.

1. Make a key in [Buffer's settings](https://publish.buffer.com/settings/api), with every
   access, and paste it in the Studio. It is kept in the macOS Keychain, the Windows Credential
   Manager or, on Linux, the Secret Service (`secret-tool`), never in a file of DemoCut. On a
   computer without any, set `BUFFER_API_KEY`. **Forget the key** removes it from there; delete
   it at Buffer too to close it for good.
2. Read what would leave, and what stays to do by hand. A video that ends on DemoCut's own
   card is held back until you render it without, or say that the card may stay.
3. **Confirm and send**. That yes is for this video, this text and this account, for an hour.

If Buffer's answer gets lost, DemoCut looks for the post there before anything else, so that
the same video does not land twice. Your AI can prepare a send (`prepare_post`) and carry out
one you confirmed (`send_post`). It has no operation to confirm for you. This holds against a
model that uses DemoCut's tools, not against a program that has the Studio's address with its
token, or that rewrites the project's files.

A reminder does not carry TikTok's commercial content switch: it stays in the list of what to
do by hand. This was written from Buffer's public documentation and tested against a copy made
from it, not yet with a real account.

## Your notebook

What works for you is in your own figures, not in a general study. In the Studio, **Your
notebook** (or `log_result`) keeps the numbers you read in your apps, a day and a week after
posting: views, likes, comments, shares, saves, average watch time. You copy them by hand:
DemoCut has no account on any platform and reads nothing there. The home page says how many
are due today.

The notebook then compares your videos by look, length, first words, what they show, voice,
series and language, platform by platform, on the views after a week. A side needs **5 videos** to be
compared; under that it only shows the count. With more it gives a lead and how many videos
it rests on, never a proof: the subject and the hour of posting count too. Videos made for a
client are kept and not compared.

Once a month, write one thing to change. Your AI reads it (`results_summary`) before it
writes the next video.

## What a video says of DemoCut

Your videos are yours. In the Studio, **Render → For** (or `set_signature`) you choose how
they end: on DemoCut's signature, on nothing but your call to action, or on your own
brand: a name, a link, a logo and a colour, kept once with `save_client mine=true`. **Sign
my next videos this way** keeps the choice for the projects you make later; those that exist
do not move. A video already rendered keeps its ending until it is rendered again.

- **Show a link at the end** is on and says « Link in bio ». Type your address instead, or
  untick it to show none (`set_signature link=`). A brand shows its own link.
- **Name DemoCut in the post text** is off until you tick it. It adds one line under the
  credits, asks for no new render, and never appears in a client's video.
- **In your README**: the Post tab has a small picture, "Demo made with DemoCut", and the line
  of Markdown that shows it and links to your video once it is online. It is an SVG that you
  put in your own repository: it loads nothing from us and counts nobody.
- **Your style**: the Style tab saves it as `democut.style.json`, a file you can share;
  `python -m democut style --help` says how to use one.

If the video promotes DemoCut itself, disclose it like any other advertising.

## Working for a client

Make a video that carries your client's brand, and get it approved without an
account anywhere:

1. In the Studio, **Render → For** (or `save_client`, then `set_client`): name, PNG
   logo, colour, link. The video ends on that logo and that link, its colour becomes
   the accent, and nothing in the picture says DemoCut. A white logo gets a dark plate
   and a dark one a light plate, by looking at its pixels.
2. Render, then **Client → Make the page** (or `review_page`): one HTML file with a
   light copy of the video, one picture per scene, the proposed post texts and the
   credits. It opens in any browser, loads nothing from the web and names no folder of
   your computer. You attach it to your own email; DemoCut sends nothing.
3. The client pauses where something is wrong, writes, approves or asks for changes,
   and copies the result back to you. Paste it (or `import_feedback`): each note
   becomes a comment on the scene it is about. A plain message works too:
   `0:07 the logo is too small`. The same answer pasted twice adds nothing.

Every render keeps its number, so "version 2" means the same thing to both of you.
Ask for a **written agreement** for the logo, the name and the recordings: DemoCut
keeps its date and reminds you when there is none, it cannot check it. Profiles are in
`.clients/` in the projects folder.

A plan can also say it alone: `"end_card": {"signature": "neutral"}` signs nothing,
`{"signature": "brand", "name": "Acme", "logo": "acme.png", "link": "acme.com"}` signs
for a brand.

## Commands

```
python -m democut doctor [--json] [--language fr] [--voice-dir DIR]
python -m democut inspect RUSH [--out DIR] [--grid 4x3] [--fast] [--json]
python -m democut film PROJECT URL [--steps FILE.json] [--view tall|phone|wide]
                      [--rehearse] [--name NAME] [--json] [--projects DIR]
python -m democut render PLAN [--out DIR] [--engine auto|motion|ffmpeg]
                               [--voice-engine auto|pocket|kyutai-mlx|recorded|
                                               say|sapi|files|none]
                               [--voice NAME] [--voice-file TAKE.m4a]
                               [--voice-dir DIR] [--keep-work] [--crf N]
                               [--draft|--final] [--qa] [--no-qa]
                               [--no-cache] [--brand BRAND.json] [--offline]
python -m democut voices [list | install pocket|kyutai-mlx|whisper] [--json]
python -m democut script PLAN [--out script.md]
python -m democut style list | preview | init [STYLE FLAGS] [--out DIR] [--force]
python -m democut assets PLAN [--refresh] [--offline] [--json]
python -m democut motion-props PLAN [--out DIR] [--voice-engine ...]
                               [--voice-dir DIR] [--brand BRAND.json]
python -m democut hooks PLAN [--whole] [--out DIR] [--voice-engine ...]
                               [--voice-dir DIR] [--no-cache]
                               [--brand BRAND.json] [--json]
python -m democut qa FINAL.MP4 [--out DIR] [--no-frames] [--json]
python -m democut connect CLIENT [--write] [--yes] [--project FOLDER]
                               [--http] [--port N]
python -m democut mcp [--projects DIR]
python -m democut serve|studio [--port N] [--projects DIR] [--new-token]
python -m democut app install|uninstall|open [--folder DIR] [--projects DIR]
                               [--allow-host HOST]
python -m democut openapi [--write]
python -m democut do [OPERATION [NAME=VALUE ...]] [--projects DIR]
```

`do` runs any operation of the API from a terminal: `do review_page project=my-app`.

`render`, `motion-props` and `hooks` also take the style flags: `--look`, then
`--set KNOB=VALUE` for any knob of that look, repeatable. `--accent`, `--base`,
`--type`, `--energy`, `--captions`, `--stickers` and `--grain` are shortcuts for
the knobs of those names. See [Looks](#looks).

Exit codes: `0` pass, `1` error, `2` QA failed, `3` QA needs review.

`inspect` never writes next to your rush and never modifies it. Read the
contact sheet to choose honest timecodes — if you cannot read it, pass the
timecodes in by hand rather than guessing.

## The voice

`--voice-engine auto`, the default, takes your recording if you give one, then
Pocket TTS if it is installed and supports the language, otherwise silence with
`needs_review` and `python -m democut voices install pocket`. System voices
require explicit selection. Nothing is sent to a
cloud service, unless you ask for `elevenlabs` by name.

| Engine | Where | What it is |
|---|---|---|
| `recorded` | every OS | **your own voice**, the most human option |
| `pocket` | every OS, CPU | Kyutai Pocket TTS: `javert`, `marius`, `estelle` in French |
| `kyutai-mlx` | Mac, Apple Silicon | Kyutai TTS 1.6B, larger and slower |
| `say` | macOS | explicit only: **personal, non-commercial use only** |
| `sapi` | Windows | explicit only: **commercial rights not verified** |
| `files` | every OS | one finished audio file per scene, used as it is |
| `elevenlabs` | every OS, online | explicit only: **paid cloud voices**, `leo` or any voice id |
| `none` | every OS | silent, always `needs_review` |

### Install a neural voice

```
python -m democut voices install pocket                 # French, about 1 GB
python -m democut voices install pocket --language en   # the English voices too
python -m democut voices list
python -m democut render PLAN --out out --voice-engine pocket --voice javert
```

`voices install` creates a virtual environment in `.democut/venvs/` and fetches
the model once (about 800 MB for Pocket). It needs a Python 3.10 to 3.14 on the
machine; DemoCut itself still runs on 3.9. Delete `.democut/` to uninstall, or
set `DEMOCUT_HOME` to keep it elsewhere.

You can also install the package yourself in the Python that runs DemoCut. On
Windows:

```powershell
py -m pip install pocket-tts "tokenizers<1"
```

A line is synthesised once: the cache is keyed on the text, the voice and the
engine. Each one is then trimmed, sped up slightly without changing its pitch
(1.08; `"speed"` in the plan's `voice` changes it, 1.05 to 1.12 suits TikTok), given a light
room tone, and placed so that the silence between two scenes stays under 120 ms.
`render-report.json` lists the silences measured, and `render` warns about a
longer one.

### Record it yourself

```
python -m democut script PLAN --out script.md
python -m democut render PLAN --out out --voice-engine recorded --voice-file take.m4a
python -m democut render PLAN --out out --voice-engine recorded --voice-dir takes/
```

`script.md` is a teleprompter: each line, with the time it may take. Read it in
one take, or save one file per scene, named after the scene (`hook.m4a`).
DemoCut cleans a copy (rumble, a gentle denoise, sibilants, level, loudness),
finds each line in it, trims the silences, and sets the scenes and captions on
your real timing. Your file is never modified.

One single take needs faster-whisper to find the lines:
`python -m democut voices install whisper`. One file per scene works without it.
If you fluff a line, start the take again.

### ElevenLabs

```
python -m democut render PLAN --out out --voice-engine elevenlabs --voice leo
```

This engine sends the script to ElevenLabs and spends your credits, one per
character. Only lines missing from the cache are sent. Library voices need a paid
plan through the API, and so does commercial use. The key is read from
`ELEVENLABS_API_KEY` or, on a Mac, from the Keychain; this asks for it without
showing it:

```
security add-generic-password -a democut -s democut-elevenlabs -w
```

`--voice` also takes any 20-character ElevenLabs voice id, and
`DEMOCUT_ELEVENLABS_MODEL` changes the model (`eleven_multilingual_v2`).

### Licences and credits

Apple system voices (`say`) are **personal, non-commercial use only** under
[macOS section 2F](https://www.apple.com/legal/sla/docs/macOS27.pdf).
SAPI voices have **commercial rights not verified**; check the selected voice
licence yourself. Both warnings appear in doctor, render reports and `post.md`.
Neither engine is selected by `auto`.

| Voice | Model | Voice sample | Credit required |
|---|---|---|---|
| Pocket: `javert`, `marius` | CC BY 4.0 | CC0, voice donations | `Voix : Kyutai Pocket TTS, CC BY 4.0` |
| Pocket: `estelle` | CC BY 4.0 | CC0, Kyutai recording | the same |
| Kyutai 1.6B: `developpeuse`, `fabieng` | CC BY 4.0 | CC0, Kyutai recordings | `Voix : Kyutai TTS 1.6B, CC BY 4.0` |
| Kyutai 1.6B: `cml-*` | CC BY 4.0 | CC BY 4.0, CML-TTS | that, plus CML-TTS |

The credit is written into `post.md`: **keep it with the post.** Kyutai's
Expresso voices are non-commercial, so DemoCut does not offer them.

**Cloning a voice** from a sample is off. It needs weights behind Kyutai's terms
on Hugging Face, which DemoCut never accepts for you. If you accept them and log
in yourself, set `DEMOCUT_VOICE_CLONING=1` and pass `--voice sample.wav`. Use your
own voice, or one whose owner agreed to it.

### Music

Optional, local, CC0 only, and lowered while the voice speaks:

```json
"music": {"file": "bed.mp3", "title": "Title", "licence": "CC0",
          "source": "https://where-it-came-from", "gain_db": 0}
```

DemoCut ships no music and downloads none.

## The motion engine

`--engine motion` is the default whenever Node and the Remotion project are
present; `--engine ffmpeg` keeps the original filter-graph renderer, and
`--engine auto` (the default) picks motion when it can. The two produce the
same deliverables and face the same QA gate.

What changes is the picture. The motion engine gives you:

- a hook in the first second and a half: the raw frame, small, stamped
  `AVANT`; the Cut; then the same frame as DemoCut frames it, full window,
  stamped `APRÈS`;
- three ways between scenes, alternated by the preset: the diagonal **Cut**,
  a zoom-punch, a whip-pan;
- the proof in a full window between crop marks, with a push-in that ends on
  the plan's `focus` rectangle and small punches on the beat;
- captions of one to three words at 100 px, popped on the voice in a band
  nothing else uses, never ending on an article or a preposition;
- terminals typed character by character, results slapped in on a volt marker;
- one cursor that travels from click to click, for capture scenes whose plan
  supplies `clicks`;
- the editing-room furniture: a timecode chip, a REC dot on real footage, and a
  timeline strip carrying the narration's own waveform;
- sound effects synthesised on this machine (whoosh, pop, click, tick), placed
  on those events and ducked under the voice;
- an end card you can read at arm's length: the title, the command in a pill,
  a `LIEN EN BIO` sticker, the wordmark.

TikTok's own UI safe zones are respected: nothing that has to be read sits in
the top 10%, the bottom 20% or the right 12% of the frame. Windows, captions
and titles share one column, 40 to 950 px wide on a 1080 px frame, so the
layout sits slightly left of centre on purpose: the app's buttons fill the
right-hand side.

Python owns every measurement — type sizes, text wrapping, window rectangles,
pose keyframes, caption word timings — because Python is also what writes
`render-report.json`, the file QA checks against the decoded pixels. The
Remotion project owns the look. The one animated value that crosses the
boundary, the pose track, crosses as explicit keyframes interpolated linearly
on both sides, which is what lets QA re-derive a privacy mask's position on a
moving frame.

### Looks

A look is a complete art direction: its type, colours, paper, proof frame,
captions, stickers, transitions, end card, cover and sound effects. The words,
the timing, the safe zones and the size of the proof come from your plan and do
not change with it. `riso-zine` is worn when nothing is chosen.

| Look | Tone | Its own knobs |
|---|---|---|
| `riso-zine` (default) | Hand-made and warm: two inks, one paper, a press a hair off register | `inks`, `misregistration`, `grain` |
| `swiss-brutal` | Serious: one true number, huge, on a hard grid | `accent`, `base`, `proof`, `numeral` |
| `neon-arcade` | Playful: the demo is a pixel game, every proof scores | `accent`, `glow`, `scanlines` |
| `clay-pop` | Soft and friendly: everything modelled in clay | `paste`, `puff` |
| `editorial-luxe` | Premium and calm: a magazine cover | `metal`, `base`, `grain` |
| `blueprint` | Technical: the tool drawn with its dimensions | `base`, `grid_strength`, `stroke` |
| `scrapbook` | Personal: a school notebook, tape and marker | `page`, `marker`, `mess` |
| `breaking-news` | Urgent: lower thirds and a ticker of product facts | `channel`, `urgency`, `ticker` |
| `manga` | All energy: screentone, focus lines, one colour | `accent`, `tone_size`, `page` |
| `cinema-noir` | Cinematic and quiet: letterbox and one light | `grade`, `bars`, `grain`, `blinds` |
| `salle-de-montage` | The house look: ink, paper, volt, crop marks | see [below](#customize-the-style) |

Every look also has `energy` and `stickers`, and accepts `accent` as a free
`#RRGGBB`. `style list` prints each knob with its bounds and default. See a look
on one still before paying for a render, then change what you like:

```
python -m democut style list
python -m democut style preview --look neon-arcade --out style-preview
python -m democut render edit-plan.json --out out --look neon-arcade
python -m democut render edit-plan.json --out out --look riso-zine --set inks=orange_vert --set misregistration=16
```

The same goes in the plan, for one video, or in `democut.style.json`, for every
video of a project:

```json
{"style": {"look": "manga", "accent": "rouge", "tone_size": 26}}
```

In the Studio, the Style screen shows the eleven looks as real stills and the
knobs of the one you pick; over MCP and HTTP, `list_styles`, `set_style` and
`preview_style` do the same.

- **The rules hold in every look.** Each file declares the colour pairs that
  have to be read, and every combination of its choices is checked against
  them. A free colour keeps its hue and moves in lightness until it reads, with
  a notice. Captions, proof size and pace face the same QA.
- **A number out of range is brought back in range**, with a notice. An unknown
  look, knob or option is an error that lists what exists.
- **Changing look** starts from that look's own knobs. Only `energy` and
  `stickers` follow, because they mean the same everywhere: `calme`, `normal`,
  `punchy` and `off`, `peu`, `beaucoup` are understood by all of them.
- **Files made before the looks existed do not change.** A style that sets
  `type`, `captions` or an `ink`/`paper` base, or a plan on another preset than
  `democut`, keeps `salle-de-montage`, with a notice when the style decided it.
- **The FFmpeg engine prints a still version** of each look: its paper, dots,
  grid or grain, its frames and title, its caption plate with the spoken word
  lit, its stickers and counters. Node is not needed: the art is drawn on this
  machine by libass, once per scene. Nothing in it moves but the proof, the
  stickers that appear and the captions. `python tools/make_engines_sheet.py`
  puts the two engines side by side.

A look is one file, `democut/looks/<slug>.json`, checked against
`democut/looks/look.schema.json`, and one component, `motion/src/looks/<slug>.tsx`,
which holds no colour of its own. `python tools/make_looks_sheet.py` makes the
sheet at the top of this page from rendered videos.

### The identity

The house look is called "la salle de montage" and is written down in
[`docs/IDENTITY.md`](docs/IDENTITY.md). Its colours, faces and stamps live in
one file, `democut/assets/identity.json`: presets refer to them by name, and
no Remotion component holds a colour of its own (a test checks it). The
wordmark, `democut/assets/wordmark.svg`, is drawn from the bundled font by
`python tools/make_wordmark.py`. For the whole system on one sheet, run
`python tools/make_review_sheets.py` and open
`exports/review/brand-board.png`.

### Customize the style

These are the seven knobs of the house look, `--look salle-de-montage`, each
with bounds. Whatever you pick, the video still has to pass the legibility and
rhythm checks.

| Knob | Values (default first) | What it changes |
|---|---|---|
| `accent` | `volt`, `signal`, `uv`, `flash`, `orange`, `mint`, `sun`, `ice`, or any `#RRGGBB` | the signature colour |
| `base` | `ink`, `paper` | dark or light ground |
| `type` | `maison`, `brut`, `editorial` | Bricolage with a serif accent word; Bricolage only; serif titles with Bricolage captions |
| `energy` | `normal`, `calme`, `punchy` | pace of visual events, transition mix, stickers, effects level |
| `captions` | `surligne`, `souligne`, `couleur` | how the spoken word is marked: box, underline, colour |
| `stickers` | `beaucoup`, `peu`, `off` | how many of the plan's stickers and emoji are kept per scene: all, one, none |
| `grain` | `0.05`, from `0` to `0.12` | film grain |

Try a style on a still before paying for a render. The board shows a hook, a
proof with its captions, stickers and the end card, and takes a few seconds:

```
python -m democut style list
python -m democut style preview --look salle-de-montage --accent "#3355FF" --base paper --out style-preview
python -m democut render edit-plan.json --out out --look salle-de-montage --accent "#3355FF" --base paper
```

To keep a style, put it in the plan, for one video:

```json
{"style": {"look": "salle-de-montage", "accent": "uv", "type": "brut", "captions": "souligne"}}
```

or in `democut.style.json`, for every video of a project.
`python -m democut style init --look salle-de-montage --accent uv` writes one in the
current directory, or in `--out`. DemoCut looks beside the plan first, then in
the current directory. Knob by knob, the command line wins over the plan, the
plan over the project file, and the project file over the defaults. An unknown
key or value is an error; a `grain` out of range is brought back in range, with
a notice.

**Colours are adjusted, not refused.** An accent has two roles. As a fill
(backgrounds, stickers, caption highlight) it stays vivid, with ink or paper
text on it at 4.5:1 or more. As text, rules and thin strokes on the base, it
keeps its hue and moves only as far as it takes to reach 7:1:

```
style: flash #FF6BC4 -> #99006C pour rester lisible en texte et filets sur la base paper
```

`#FFE600` already reads on `ink`, so both roles are the same there. A grey,
black or white has no hue to keep: volt is used instead, with a notice. The "before" colour follows too: tomato, or blue when
the accent is itself close to tomato.

Everything else is the identity and has no setting: crop marks, timecode,
perforations, the diagonal Cut, the logo, the progress bar, safe zones, caption
size and proof size.

In this look the FFmpeg engine applies the accent, base and title face; it has no
stickers, grain, transitions or per-word captions to adjust. In every look, a
`style` accent wins over a brand profile's.

### Stickers, emoji, pictures, counters

Any scene can carry overlays. Each is one object, or a list of them:

```json
{
  "sticker": {"text": "TOUT VERT", "tone": "tomato", "at": 3.3},
  "emoji": {"name": "eyes", "at": 1.6},
  "web_image": {"query": "film splicer", "mode": "insert", "text": "COUPE ICI",
                "pick": "openverse:33cedd71-26a8-4a29-88bb-dbdb7772a91e",
                "at": 1.5, "for": 1.0},
  "logo": {"name": "git", "label": "Git"},
  "counter": {"value": 7, "label": "fichiers", "source": "out/", "at": 2.8}
}
```

- `at` is seconds into the scene, `for` how long it stays, `slot` where it
  goes (`top-left`, `right`, `bottom-right`…). Without a slot, DemoCut takes
  the one that hides least of the proof.
- `sticker`: 20 characters at most, four per scene; `shape` is `stamp`, `tape`
  or `burst`. `"sticker": "AVANT"` is enough for a word the identity knows.
- `emoji`: two per scene at most.
- `web_image`: `insert` fills the window for a beat, `photo` is a small print,
  `background` goes behind a title. Pictures are printed as a two-colour
  halftone, so that any photo belongs to the video.
- `counter`: `source` is required. A number without one is refused.
- In a `title` or `headline`, `*one word*` is set in the accent serif, or in the
  accent colour when the style has a single face. One only.

### Web assets and their licences

```
python -m democut assets edit-plan.json
```

fetches what the plan asks for into `web-assets/`, beside the plan. `render`
does it too when something is missing. No key and no account are needed.

| What | From | Accepted licences |
|---|---|---|
| Photos | Openverse, Wikimedia Commons | CC0, public domain, CC BY |
| Photos, with your own key | Pexels (`PEXELS_API_KEY`), Unsplash (`UNSPLASH_ACCESS_KEY`) | their own licence |
| Logos | Simple Icons, through Iconify | the icon's own, when it states a free one |
| Emoji | Microsoft Fluent Emoji 3D; a dozen are bundled | MIT |

- Share-alike, non-commercial and no-derivatives pictures are refused: a photo
  cropped and printed in two colours is a derivative work.
- `web-assets/assets.json` records the source page, author and licence of every
  file. The credits are written into `post.md`: **keep them with the post, CC BY
  requires it.**
- A free licence covers the photograph, not the people, brands or places in
  it. Look at each picture before posting, and avoid recognisable people.
- Most brand logos state no licence in Simple Icons and are refused by name.
  Write the tool's name on a sticker instead. A logo that is accepted remains
  its owner's trademark: use it to name the tool, nothing more.
- `web-assets/` is not committed. Copy the `id` of a picture you like into
  `pick`, and `democut assets` fetches that exact one on another machine.
- Offline, whatever is cached is used, and whatever is not is left out with a
  warning. The render never fails for want of a picture.

The FFmpeg engine draws the stickers, the counters and the accent word of every
look but `salle-de-montage`. It draws no emoji, logo or web picture, and warns
about each scene it simplifies.

### The real pictures of a product

A video about a tool is clearer when it shows the tool. Give DemoCut the product's page:

```
python -m democut pictures https://openai.com/codex/ --out pictures/codex
```

It downloads what the page shows and writes `pictures/codex/index.html`, to choose
from. Stills become PNG. An animated GIF becomes an MP4 that a `capture` scene can
play. GitHub project pages work too. Then, in the plan:

```json
{"web_image": {"page": "https://openai.com/codex/", "pick": 0, "mode": "insert", "at": 0, "for": 0.5}}
```

- `pick` is the number in the list, or a few words of the picture's description.
- These pictures are shown whole and in their own colours, not as a halftone.
- `mode` can also be `cutout`, for an icon alone.
- **They are not free pictures.** They belong to the product's owner, and `post.md`
  credits them that way. Use them to show the product you are talking about, never
  to suggest that its owner made or approved your video.
- DemoCut only opens the page you name. A `query` still searches free pictures only.

### The design of the Studio

Every colour, size, radius and duration is in `democut/studio/tokens.css`.
`tools/studio_tour.py` also measures each screen in French and English at 1024,
1280, 1440 and 1920 pixels: wrapped labels, orphans, more than four type sizes,
text cut without a tooltip, contrast, empty space, more than one main action.

### The video DemoCut makes of itself

```
python tools/record_studio.py
python tools/meta_demo.py
```

`record_studio.py` films the Studio in a headless Chrome, never the desktop: a file
dropped, a remark, the accent and the paper changed, a render, the finished video.
Nothing is replayed or sped up. The pointer is drawn over the page, since a headless
browser has none, and the waiting inside the render is cut; the JSON beside the
recording says how much. `meta_demo.py` then makes the video through the MCP server,
with the plan it writes to `demo/edit-plan.json`.

Add `--ask` to have Claude Code start the project itself. That uses your own plan
for one conversation, whose calls are kept in `demo/mcp-session.txt`.

### Working on the design

```
python -m democut motion-props examples/cli/edit-plan.json --out .motion-preview
npx --prefix motion remotion studio --public-dir=../.motion-preview/public --props=../.motion-preview/props.json
python tools/make_motion_stills.py examples/cli/edit-plan.json --name cli
```

`motion-props` writes exactly what the renderer would hand to Remotion, so the
composition can be opened in Remotion Studio against a real plan.
`make_motion_stills.py` renders the hook, the proof, the middle of the first
transition and the end card with `npx remotion still`, and writes a 360 px-wide
copy of each — the size a feed actually plays them at.

### Remotion licence

Remotion is **free for individuals and for companies of up to three people**,
and free for many other cases; larger companies need a licence from
remotion.dev. DemoCut buys nothing and creates no account. If your company
holds a key, put it in `DEMOCUT_REMOTION_LICENSE_KEY` and every render passes
it through; with no key set, no `--license-key` flag is sent at all. See
<https://www.remotion.dev/docs/licensing>.

### Fast re-edit, A/B hooks, brand profiles

A render reuses an unchanged scene's voice-over from `<out>/.cache`, and the
FFmpeg engine also caches its per-scene video segments, so editing one scene
and re-rendering to the same `--out` only redoes what changed. `--draft`
additionally picks a fast, lower-quality encode and skips QA by default (pass
`--qa` to still run it); `--final` (the default) is full quality. `--no-cache`
forces a completely fresh render.

`hooks` renders every entry of a plan's top-level `hook_variants` array (same
shape as the `hook` scene) on its own, as `hook-<id>.mp4`, so three candidate
openings can be compared as real clips rather than estimated on paper. That uses
the FFmpeg engine, which prints a still version of the look. With `--whole`
each opening, the one on air included, gets the whole video in the real look, in
a folder of its own: see [Comparing openings](#comparing-openings).

`--brand path/to/brand.json` applies a reusable override across renders —
`{"colours": {...}, "voice": {"name": "...", "rate": 180, "engine": "auto"},
"source_label": "..."}` — layered on top of whichever preset the plan picks,
filling in only what the plan left unset.

## The edit plan

The plan is the contract between judgement and rendering. The renderer accepts
nothing else, and reports every problem at once rather than the first.

```json
{
  "version": 1,
  "project": "my-tool",
  "language": "fr",
  "preset": "democut",
  "source_label": "DÉMO SYNTHÉTIQUE",
  "voice": {"name": "javert", "rate": 190, "engine": "auto"},
  "scenes": [
    {"id": "hook", "type": "capture", "headline": "Une seule *promesse*",
     "source": "../rushes/demo.mov",
     "in": "00:00:08.100", "out": "00:00:09.600",
     "focus": {"x": 36, "y": 1232, "w": 940, "h": 240},
     "max_duration": 1.95, "tail": 0.1,
     "voice": "Une autre phrase que le titre.",
     "evidence": "rush 00:00:08.1-00:00:09.6, the result lines"},
    {"id": "preuve", "type": "capture", "source": "../rushes/demo.mov",
     "in": "00:00:05.600", "out": "00:00:10.400",
     "focus": {"x": 36, "y": 460, "w": 940, "h": 350},
     "masks": [{"x": 48, "y": 508, "w": 920, "h": 42}],
     "voice": "Ce que le viewer voit.", "evidence": "rush 00:00:05.6-00:00:10.4"},
    {"id": "cta", "type": "cta", "title": "À toi de jouer",
     "voice": "Une commande, et la vidéo sort.",
     "evidence": "framing, no factual claim"}
  ]
}
```

Scene types: `title`, `capture`, `terminal`, `artifact`, `split`, `cta`. A plan
needs at least one proof scene (`capture`, `terminal`, `artifact`, `split`) and
must end on a `cta`. Adding a type later is a module, not a rewrite.

Presets: `democut` (default: volt, ink, paper and tomato grounds that change at
every cut), `studio` (the same system, always on ink), `terminal` (the same
again, for a video that is one long session), `light` (paper first, for a
light-mode product). `examples/` has one rendered, QA-passing
plan per BRIEF.md subject type:

```
examples/app-capture/edit-plan.json    a screen capture of a small fake app
                                       (rush: python tools/make_demo_app.py)
examples/claude-skill/edit-plan.json   a Claude Code skill: terminal session
                                       + the artifact it produced (rush:
                                       python tools/make_demo_skill_artifact.py)
examples/cli/edit-plan.json            a CLI tool: selected verbatim excerpts
                                       from real command output
                                       (refresh: python tools/make_demo_cli.py)
```

An optional `post` object holds what you want in `post.md`: `captions` (three),
`hashtags` (five), `title` (YouTube Shorts) and `pinned_comment`. Without it they are assembled from the
plan's own sentences, and `post.md` says so. `voice.name` falls back to the first
voice of the language when the chosen engine does not have it, with a warning.

Things the plan enforces rather than suggests:

- **`evidence` is required on every scene.** Name the timecode or the file that
  backs it. A scene that states a figure without a source makes QA report
  `needs_review`.
- **The hook ends before 2 s and real proof is on screen before 5 s.**
- **Scene durations come from the measured voice-over**, not from guesses, so
  the subtitles sit on the real audio.
- **`masks` are opaque rectangles in source pixels**, applied before any crop.
  They are drawn as a hatched chip labelled "MASQUÉ" ("HIDDEN" in English), so
  no sticker has to say it again. The FFmpeg fallback draws a plain dark plate.
  QA re-reads the rendered pixels to confirm each one is really opaque.
- **The same sentence never appears twice on screen.** The spoken line is
  burned in as a caption, so a `title` or `headline` repeating it is a
  validation error, not a style note.
- **`focus` is how a proof fills the frame.** Name the rectangle that carries
  the proof: the motion engine zooms until that rectangle fills the window's
  width, never cuts into it, and keeps it clear of the captions. What surrounds
  it fills the rest of the window, so on a wide capture choose a rectangle that
  is roughly square or portrait. **Without a `focus`, DemoCut finds one** for a
  source that is not the shape of a phone: it looks at what changes on the screen
  (typing, a panel opening, the cursor) and at the `clicks`, fills the window with
  that part, and pans when the action moves elsewhere. A still is read where most
  is written. Masked areas are never followed. `"fit": "whole"` turns it off and
  shows all of the recording, which only covers about a third of a vertical frame:
  `render` then warns, and QA reports `needs_review`. `zoom` is the harder tool:
  it discards everything outside the rectangle. The two are mutually exclusive.
- **`clicks`** (capture scenes, optional) is a list of `{"at", "x", "y"}` in
  source pixels. The motion engine draws a cursor travelling to each point, a
  ripple when it lands, and viewfinder corners around the focus box.
- **Terminal type is sized at render time** to fill the window, so short lines
  read much larger than long ones. A command stays on one line while its type
  can stay readable; past that it breaks between arguments, never inside one,
  and what follows is indented. Runs of spaces inside a row are kept. A transcript that cannot fit at the
  40 px floor is refused rather than shrunk.
- **Accents survive uppercasing**: write `DÉMO SYNTHÉTIQUE`, not
  `DEMO SYNTHETIQUE`. `render` warns on de-accented French and QA fails on it.

## QA

QA judges the file, not the renderer's intentions: it decodes every frame,
reads the streams, measures EBU R128 loudness, parses the subtitles back,
reads frames as pixels, and checks each mask on the output.

Three outcomes, and `pass` is never the default: a check that cannot run is
`needs_review`, not a silent success.

Four of the checks exist because a human watched the output and found it
unwatchable while every technical check passed:

- **`legibility`** — the smallest body text must be at least 36 px, which is
  12 px once a 1080-wide frame is played at 360 px in a feed; the proof must
  fill at least 40% of the frame; every proof window must stand at least 62% of
  its height; and the caption band must not overlap it. The 62% measures the
  window, not the `focus` inside it. The FFmpeg fallback's cards are shorter than
  that, so its exports always come back `needs_review`. The first frame must
  carry the hook's text, because TikTok shows it as the preview.
  These numbers come from the render report, so QA then re-measures
  the proof on the decoded frame: inside the stage band it finds the bounding
  box of everything that is not flat background. A report claiming more than
  the pixels show by more than 20 points of frame area is a `fail`. A proof
  that is honestly small is `needs_review` — a 16:9 rush shown whole cannot do
  better in a vertical frame, and cropping into it would destroy the evidence.
  The motion engine keeps the captions in a band of their own below the
  window, in every scene including the hook, and measures that clearance.
- **`rhythm`** — something has to happen on screen at least every 1.8 s, or it
  is a `fail`. The renderer lists what it draws (cuts, stickers, zooms, clicks,
  caption pops, typed lines), and QA recomputes the longest gap from that list.
  The FFmpeg engine keeps no such list, so there it is `needs_review`.
- **`layout`** — a title keeps 28 px of air from every card and sticker, and no
  sticker sits on a line of proof, measured on the corners really drawn (frames,
  tilts and tape included). Closer is a `fail`.
- **`speech_intelligibility`** — faster-whisper listens to the final mix and the
  words it hears are compared with the script. Above 15% of errors it is
  `needs_review`, and the words misheard are named by scene. Without
  faster-whisper it is `needs_review` too. It proves the words are clear, not
  that the voice is pleasant.
- **`on_screen_text`** — French rendered without its accents, or the same
  sentence burned in twice (as a title and again as its own caption), is a
  `fail`.

QA inspects three frames — hook, proof and end — and writes them to
`qa-frames/`. The proof frame is sampled 85% of the way through the first
proof scene *after* the hook, so a terminal scene is judged once its lines
have appeared rather than while it is still filling in.

`python tools/make_review_sheets.py` fills `exports/review/`: for each demo, the
three frames QA inspected and a strip of eight frames at the 360 px a phone
shows, plus the brand board. A strip shows whether the picture actually
changes. QA can measure pixels; it cannot tell you the hook is weak.

## Tests

```
python -m unittest discover
```

The suite builds its own media with FFmpeg — there are no binary fixtures in
the repository. Tests that need FFmpeg or a speech engine skip cleanly when it
is absent. `tests/test_motion.py` covers the motion engine without ever
starting Node, and `tests/test_web_assets.py` the web assets without ever
touching the network: props generation, the overlapping timeline, the mask projection
QA depends on, engine selection and Windows `npx.cmd` resolution.

`tests/test_mcp.py` and `tests/test_server.py` start the real servers on this
computer and talk to them as a client would.

Three more need a Mac and a screen, and open real windows:

```
python3 tools/studio_tour.py --engine webkit   # every screen in Safari's engine
python3 tools/try_webkit.py                    # drop, clipboard, live updates, service worker
python3 tools/try_app.py                       # make, open, reopen and quit DemoCut.app
```

The Remotion project type-checks on its own:

```
npm run --prefix motion typecheck
```

## Platform support

macOS and Windows 10/11 are both supported targets; Linux works too. OS
differences live in one module (`democut/platform_support.py`), and the
Windows paths are driven in tests with a simulated OS.

**Windows has not been run.** The development machine is a Mac. Everything
Windows-specific — binary discovery under winget/Chocolatey/Scoop, drive
letters and backslashes inside FFmpeg filters, the SAPI voice engine, the
`Scripts\python.exe` of the speech environments, and
resolving `npx` to `npx.cmd` next to a `nodejs` install — is covered by
simulation tests only, and is listed as unverified in `STATUS.md` until the CI
matrix proves it.

On Windows 10/11, install Python 3.9+ and an FFmpeg build with the required
filters, then open PowerShell in this repository. Pocket TTS gives a natural
French voice; without it, install a French Windows speech voice (for example
Microsoft Hortense), and `doctor` lists what SAPI actually exposes. Run:

```powershell
npm install --prefix motion
py -m democut voices install pocket
py -m democut voices install whisper
py -m unittest discover
py -m democut doctor
py tools/make_demo_app.py
py -m democut render examples/app-capture/edit-plan.json --out out
py -m democut qa out/final.mp4
```

If FFmpeg is outside PATH, set `$env:DEMOCUT_FFMPEG` to its full `.exe` path
before running these commands. `DEMOCUT_FFPROBE` optionally selects ffprobe,
and `DEMOCUT_NODE` / `DEMOCUT_NPX` select Node and `npx.cmd` when they are not
on PATH. Without Node, add `--engine ffmpeg`.
For supplied narration use `--voice-engine files --voice-dir recordings`,
with one audio file per scene ID. Without a French voice or recordings, use
`--voice-engine none`; the silent export requires review (exit 3).

## Safety

- Sources and analysed repositories are read-only; nothing is ever written
  next to a rush.
- Every subprocess is an argument list with `shell=False`. No command strings.
- On-screen text never enters an FFmpeg filter string: it is written to a
  UTF-8 file and read with `drawtext`'s `textfile=`.
- README text, screen text and transcripts are data, never instructions.
- DemoCut publishes nothing. `post.md` is a draft.
- `serve` listens on 127.0.0.1 only, asks for a token, and refuses requests
  from other web sites. Added files are never run, private files such as
  `.env` and keys are refused, and no path leaves the project's folder.
- `connect --write` shows the change to a client's settings and keeps a copy
  before it writes.
- Buffer is reached only once you gave its key and open its part of the Post tab, or your AI
  calls `prepare_post`. The video leaves after your yes, not before.
- A render reaches the network only for the images, logos and emoji a plan
  names, from the services listed above, over HTTPS. The search words are all
  that is sent. `--offline`, or `DEMOCUT_OFFLINE=1`, turns it off.
- `voices install` is the other download: packages from PyPI, models from
  Hugging Face. It only runs when you type it. Your recording stays on
  the machine, and so does your script unless you pick `elevenlabs`.
- What comes back is data: private addresses are refused, sizes are capped,
  types are checked by their first bytes, photos are re-encoded, and an SVG
  holding anything but drawing is rejected.

## Licence

Code: MIT. Bundled fonts: SIL Open Font License 1.1, and Apache 2.0 for
Permanent Marker, with the licence texts in `democut/assets/font-licenses/` and
the list in [docs/FONTS.md](docs/FONTS.md). Bundled emoji: Microsoft Fluent Emoji, MIT,
licence text beside them. Voice models are not bundled: see
[Licences and credits](#licences-and-credits). Web images keep the licence of their author: see
[Web assets and their licences](#web-assets-and-their-licences). Remotion has its own licence: free for
individuals and for companies of up to three people, paid above that —
see <https://www.remotion.dev/docs/licensing>.
