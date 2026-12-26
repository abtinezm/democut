---
name: democut-post
description: Draft the caption, title, hashtags and call to action that go with a rendered short video. Writes a file for a human to copy; it never posts anything anywhere. Use after rendering, when the video needs its text.
argument-hint: "[output directory containing final.mp4]"
allowed-tools:
  - Read
  - Glob
  - Write
---

# democut-post

The text that ships with the video. **Nothing is published.** This skill has
no network access and no posting tool: it writes `post.md` for a human to read,
edit and copy.

## Rules

- Never post, upload, schedule or call an API. If asked to publish, say that
  DemoCut does not and hand over the file.
- Claim only what the video shows. The caption cannot promise more than the 25
  seconds deliver.
- No invented metric, no fake scarcity, no engagement bait.
- Naming DemoCut is the user's choice (`credit` of `set_signature`): never add it yourself.
- No emoji in anything that could be read aloud or burned in. A couple in the
  caption body is a user choice, not a default.

## Workflow

1. **Read what was actually rendered**: `out/edit-plan.json` for the scenes and
   their `evidence`, `out/captions.srt` for the spoken lines, `out/qa.json` for
   the status and the real duration. If QA is not `pass`, say so at the top of
   the file: the text is a draft for a video that is not finished.

2. **Edit `out/post.md`.** The renderer already wrote three captions, five
   hashtags, a pinned comment, the credits, and a text and checklist per platform. Keep the **Credits** section word
   for word: the voice and picture licences require it. Put what should survive
   the next render in the plan's `post` object. The finished file holds:

```markdown
# <working title>

QA: pass — 22.9 s — 1080x1920

## Captions (pick one)
Three variants with different angles. In each:
First line = the hook, it is what shows before "more".
Two or three short lines after it. One concrete detail from the video.
Last line = the call to action, the same one the video ends on.

## Title (for platforms that have one)
Under 60 characters.

## Hashtags
Five, specific before generic. Only tags that describe what is
actually in the video.

## Alt text / accessibility
One sentence describing what is on screen, for people who watch muted or with
a screen reader.

## Pinned comment
One question or the command, so the caption stays readable.

## Credits
As the renderer wrote them.

## Claims used, and their source
- "..." -> demo 00:00:08 / out/qa.json
```

3. **Check the caption against the video.** Every noun in it should map to
   something a viewer sees. Delete the rest.

## Finish checks

- [ ] Nothing was posted, and the user knows where the file is
- [ ] The first line works as a standalone hook
- [ ] The CTA matches the one in the video
- [ ] Every claim is traceable to the plan, the captions or the QA report
- [ ] QA status stated if it is not `pass`
- [ ] Credits untouched
- [ ] Alt text present
