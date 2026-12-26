# DemoCut visual identity: "Salle de montage" (editing room)

Owner brief: the videos are flat. They must be dynamic, playful and interesting, use real images
from the web, and carry a distinctive identity of their own. Every DemoCut export must be
recognisable within one second, the way you recognise a Fireship video or a Raycast launch clip.

## Concept
DemoCut is a cutting room. The identity borrows the language of film and video editing:
crop marks, cuts, timecodes, a timeline, and stamps on tape. It does not use generic "tech
gradient" styling. The tone is fast, cheeky and confident: a friend showing you a hack, not a
corporate demo.

References to study (look them up, then extract principles; never copy assets):
- Fireship (YouTube): pacing, with a cut or visual event every 0.7-1.5 s, meme inserts and
  bold captions.
- Raycast / Linear launch videos: spring motion, precise UI zooms, restraint in colour.
- Arc browser / The Browser Company: playful stickers, hand-placed rotation, warmth.
- Editorial/print design: crop marks, registration marks, paper and ink contrast.
- MrBeast-style captions: huge, punchy word pops, 1-3 words at a time.

## Palette (one signature, two supports)
- Ink `#0D0D0F`: main background.
- Paper `#F3EFE6`: light surfaces, light preset background, sticker paper.
- Volt `#C8FF2E`: THE DemoCut colour. Highlights, the active caption word, the playhead, cut lines.
- Tomato `#FF4D2E`: secondary, used sparingly for "before"/problem states and the REC dot.
- Greys: `#1A1A1F`, `#2A2A31`, `#8A8A93`.
Never use purple-blue AI gradients, neon glows or rainbow effects.

## Type (all OFL, bundled in the repo)
- Display: **Bricolage Grotesque** (ExtraBold/Black) for hooks, titles and captions.
- Accent: **Instrument Serif Italic**, one word per title at most, for a human, editorial touch.
- Mono: **JetBrains Mono** for terminals, commands and timecodes.
Captions are Bricolage Black, 90-100 px at 1080 wide, 1-3 words per chunk. The active word sits
on a Volt highlight block that is slightly rotated (-2 deg).

## Signature elements (use them on every video)
1. **Crop marks**: four corner brackets that frame the proof and snap in with a spring.
2. **The Cut transition**: a diagonal Volt slash wipes across and splits the frame, and the next
   scene arrives from the cut. This is the house transition; mix in zoom-punch and whip-pan.
3. **Timeline progress bar**: a thin strip at the bottom with tick marks and a Volt playhead,
   showing the scene markers.
4. **Timecode chip**: `00:03:12` in mono, top-left, small, with a REC dot on the "raw" footage.
5. **Stamps and stickers**: labels such as "AVANT", "APRÈS", "CUT", "GRATUIT" and "1 COMMANDE",
   printed on paper sticker shapes with a slight rotation, a drop shadow and a pop-in with
   overshoot.
6. **Emoji stickers**: Microsoft Fluent Emoji 3D (MIT), 1-2 per scene maximum, used as reactions
   (🔥 🤯 ✅ ⚡), with wobble animations.

## Motion rules
- Something visual happens every 0.7-1.5 s: zoom punch, sticker pop, caption pop, cut or
  counter. No frame stays static.
- Springs everywhere (stiff, low damping for pops; softer for camera moves). Use speed ramps on
  scrolls. Add a subtle camera shake on "impact" moments (2-4 px, 6 frames).
- Hook (0-1.5 s): pattern interrupt. Freeze-frame the raw rush, stamp it AVANT in Tomato, Cut
  transition, then APRÈS fills the screen. Add a big number or claim where it is relevant.
- End card: bold title, the command in a large mono pill, a "Lien en bio" sticker and the
  DemoCut wordmark, looping subtly.

## Sound (local, no paid service)
Synthesise a small SFX kit locally (FFmpeg/WebAudio): whoosh for cuts, pop for stickers, click
for UI clicks and a tick for counters. Mix it under the voice at -18 to -22 LUFS and duck it
under the narration.

## Real images from the web (licensed only)
The video should pull real visual context from the web, legally:
- Openverse API (CC0/CC-BY, no key) and Wikimedia Commons for photos and illustrations.
- Iconify / Simple Icons for tool and brand logos (respect each brand's trademark guidelines;
  use logos only to name a tool).
- Fluent Emoji (MIT) for reactions.
- Pexels/Unsplash only if the user sets their own free API key in an env var (optional).
Every fetched asset is cached locally, with its source URL, author and licence written to
`assets.json`. Credits go into post.md automatically. Never scrape Google Images or use assets
without a clear licence. If you are offline, the render falls back gracefully to no web assets.

## Wordmark
"DemoCut" set in Bricolage Black, with the "C" sliced diagonally by a Volt cut line, and a tiny
crop mark top-left. Build it as SVG/React in the repo (no raster AI logo).
The line never touches a letter: the ground shows on both sides of it, and the line keeps at least
3:1 with that ground whatever the accent (`style.cut_line`, tested on every accent and both grounds).
In the other looks a video about DemoCut signs in the look's own title face, with the same slice through
its C. Each tone names the colour of that line (`cut`) and `looks.check` refuses one under 3.3:1;
`tools/logo_contrast.py` measures it in the rendered pixels.

## What a user may change
This page describes the house look, `salle-de-montage`. Ten others, each with its own knobs, are
in `democut/looks/` and in the README under "Looks"; `riso-zine` is the default since phase 23.

The house look has seven bounded knobs, in `democut/style.py`: accent, base, type
pairing, energy, caption style, sticker count and grain. An accent stays vivid as a fill, with ink or paper on it at 4.5:1; as
text or a thin stroke it is moved in OKLCH until it reads at 7:1 on its base, keeping its hue. A
neutral accent gives way to volt. "Before" takes a blue partner when the accent comes too close to
tomato. All the signature elements above stay as they are, whatever the style.
