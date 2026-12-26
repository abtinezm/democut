# Use DemoCut from your AI or your tools

DemoCut has no model inside and never calls a paid API by itself. It gives its
operations to the AI you already use, and to any program that can send an HTTP
request. There are two doors to the same operations:

| Door | Command | For |
|---|---|---|
| MCP over stdio | `python -m democut mcp` | AI clients on this computer. The client starts it for you |
| Local HTTP server | `python -m democut serve` | MCP over HTTP at `/mcp`, scripts, n8n and other automations at `/api`, the Studio page |

Commands run from the repository root. On Windows write `py` in place of
`python`; on macOS and Linux `python3` if `python` is not on PATH.

- [Connect an AI client](#connect-an-ai-client)
- [What to ask, and what happens](#what-to-ask-and-what-happens)
- [The HTTP API](#the-http-api)
- [n8n, Make, Zapier](#n8n-make-zapier)
- [Projects and environment variables](#projects-and-environment-variables)
- [What is protected, and how](#what-is-protected-and-how)
- [When it does not work](#when-it-does-not-work)
- [What was checked, and what was not](#what-was-checked-and-what-was-not)

## Connect an AI client

```
python -m democut connect CLIENT
python -m democut connect CLIENT --write
```

`CLIENT` is `claude-desktop`, `claude-code`, `cursor`, `vscode`, `windsurf`,
`codex`, `zed`, `lmstudio` or `generic`.

The first form prints the exact lines for this computer and the file they go
in. It changes nothing. The second shows the difference, asks, keeps a copy
named `<file>.democut-backup-<date>` next to the file, then writes. Your other
servers, settings and comments stay as they were, and a file DemoCut cannot
read with certainty is left alone.

| Option | Effect |
|---|---|
| `--project FOLDER` | For that folder only: `claude-code`, `cursor`, `vscode`, `codex` |
| `--http` | Use the address of a running `serve`, with its token, rather than starting a server. Not for `claude-desktop` |
| `--port N` | With `--http`, when `serve` is not on 4777 |
| `--yes` | Do not ask before writing |

The examples below show the form to expect. Copy what `connect` prints, not
these: `command` must be the full path of your Python, and `PYTHONPATH` the
folder of this repository. On Windows, a path inside JSON has its backslashes
doubled (`C:\\Users\\me\\democut`).

### Claude Desktop

| System | File |
|---|---|
| macOS | `~/Library/Application Support/Claude/claude_desktop_config.json` |
| Windows | `%APPDATA%\Claude\claude_desktop_config.json` |
| Windows, Store/MSIX build | `%LOCALAPPDATA%\Packages\Claude_pzs8sxrjxfjjc\LocalCache\Roaming\Claude\claude_desktop_config.json` |
| Linux | `~/.config/Claude/claude_desktop_config.json` |

```json
{
  "mcpServers": {
    "democut": {
      "command": "C:\\Python313\\python.exe",
      "args": ["-m", "democut", "mcp"],
      "env": { "PYTHONPATH": "C:\\Users\\me\\democut" }
    }
  }
}
```

Quit Claude Desktop completely (tray or menu bar, not just the window), then
open it again. On Windows, `connect` looks for the Store folders first, because
that build ignores the usual file. In doubt, use Settings > Developer > Edit
Config, which opens the file your build really reads.

Reference: [Connect to local MCP servers](https://modelcontextprotocol.io/docs/develop/connect-local-servers).
The Store folders come from
[user](https://github.com/anthropics/claude-code/issues/26073)
[reports](https://github.com/anthropics/claude-code/issues/25579), not from
official documentation.

### Claude Code

File: `~/.claude.json` (Windows `%USERPROFILE%\.claude.json`), or `.mcp.json`
in one project with `--project`. Same `mcpServers` form as above.

Claude Code can also add it itself, on one line:

```
claude mcp add --scope user democut --env PYTHONPATH=/path/to/democut -- /path/to/python -m democut mcp
claude mcp add --transport http democut http://127.0.0.1:4777/mcp --header "Authorization: Bearer TOKEN"
```

Start a new session; `/mcp` shows the connection.
Reference: [Claude Code, MCP](https://code.claude.com/docs/en/mcp).

### Cursor

File: `~/.cursor/mcp.json` (Windows `%USERPROFILE%\.cursor\mcp.json`), or
`.cursor/mcp.json` in one project. Same `mcpServers` form. Over HTTP:

```json
{
  "mcpServers": {
    "democut": {
      "url": "http://127.0.0.1:4777/mcp",
      "headers": { "Authorization": "Bearer TOKEN" }
    }
  }
}
```

Reference: [Cursor, MCP](https://cursor.com/docs/context/mcp).

### VS Code (GitHub Copilot)

| System | File |
|---|---|
| macOS | `~/Library/Application Support/Code/User/mcp.json` |
| Windows | `%APPDATA%\Code\User\mcp.json` |
| Linux | `~/.config/Code/User/mcp.json` |
| One workspace | `.vscode/mcp.json` |

The key is `servers`, not `mcpServers`, and each entry says its `type`:

```json
{
  "servers": {
    "democut": {
      "type": "stdio",
      "command": "/path/to/python",
      "args": ["-m", "democut", "mcp"],
      "env": { "PYTHONPATH": "/path/to/democut" }
    }
  }
}
```

`MCP: Open User Configuration` opens the file of the profile in use, which is
another one if you made your own profile. Then `MCP: List Servers`, start
democut, and use the chat in Agent mode.
Reference: [VS Code, MCP configuration](https://code.visualstudio.com/docs/copilot/reference/mcp-configuration).

### Windsurf (now Devin Desktop)

| Version | macOS, Linux | Windows |
|---|---|---|
| Windsurf | `~/.codeium/windsurf/mcp_config.json` | `%USERPROFILE%\.codeium\windsurf\mcp_config.json` |
| Devin Desktop | `~/.config/devin/mcp_config.json` | `%APPDATA%\devin\mcp_config.json` (assumed) |

Same `mcpServers` form; over HTTP the address is `serverUrl`. `connect` writes
to each version it finds. The Windows place of the newer file is a deduction,
not something the documentation states: if the server does not appear, open the
file from the application's own MCP settings and paste the lines there.
Reference: [Cascade, MCP](https://docs.devin.ai/desktop/cascade/mcp).

### Codex CLI, ChatGPT desktop app, Codex IDE extension

The three share `~/.codex/config.toml` (Windows
`%USERPROFILE%\.codex\config.toml`). `.codex/config.toml` in a project works
once Codex trusts that project.

```toml
[mcp_servers.democut]
command = "/path/to/python"
args = ["-m", "democut", "mcp"]
startup_timeout_sec = 30
tool_timeout_sec = 300

[mcp_servers.democut.env]
PYTHONPATH = "/path/to/democut"
```

The two timeouts are longer than Codex's defaults (10 and 60 seconds): a first
start and a contact sheet can need them.

`codex exec` has nobody to ask, so it refuses every tool that changes something ("interactive
approval is unavailable in exec mode"). To let a script use DemoCut, say so in the same file:

```
[mcp_servers.democut]
default_tools_approval_mode = "approve"
```

Tried with codex-cli 0.180.0-alpha.5.1: `python tools/codex_trial.py --out FOLDER FILES` has Codex
make a whole project, with a settings folder of its own.

Reference: [Codex, MCP](https://learn.chatgpt.com/docs/extend/mcp?surface=cli).

### ChatGPT on the web

ChatGPT's developer mode only accepts servers it can reach over public HTTPS,
so a program on your computer needs a tunnel. Prefer the desktop app above,
which needs none.

If you do want it, `serve` must be told the tunnel's name, and as ChatGPT's
form takes OAuth or nothing, the token goes in the address:

```
python -m democut serve --allow-host my-tunnel.example.com
https://my-tunnel.example.com/mcp?token=TOKEN
```

> **This puts DemoCut on the internet.** Anyone who has that address can read
> your projects, add files from this computer to them and start renders. An
> address travels further than a header: logs, history, screenshots. Close the
> tunnel when you are done, then run `serve --new-token` so the old address is
> worth nothing.

Reference: [Custom MCP servers in ChatGPT](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt).

### Zed

File: `~/.config/zed/settings.json` (Windows `%APPDATA%\Zed\settings.json`).
The key is `context_servers`; comments in the file are kept.

```json
{
  "context_servers": {
    "democut": {
      "command": "/path/to/python",
      "args": ["-m", "democut", "mcp"],
      "env": { "PYTHONPATH": "/path/to/democut" }
    }
  }
}
```

Reference: [Zed, MCP](https://zed.dev/docs/ai/mcp).

### LM Studio

File: `~/.lmstudio/mcp.json` (Windows `%USERPROFILE%\.lmstudio\mcp.json`), or
Program > Install > Edit mcp.json. Same `mcpServers` form. Load a model that
can call tools; one that also reads images will choose better scenes.
Reference: [LM Studio, MCP](https://lmstudio.ai/docs/app/mcp).

### Any other client

`python -m democut connect generic` prints the usual `mcpServers` form. What a
client needs to know, whatever it calls it:

- stdio: run `python -m democut mcp` with `PYTHONPATH` set to this folder;
- Streamable HTTP: `http://127.0.0.1:4777/mcp`, with
  `Authorization: Bearer TOKEN`, while `serve` runs.

Protocol versions: 2026-07-28, 2025-11-25, 2025-06-18 and 2025-03-26.

## What to ask, and what happens

> Make a vertical demo video from C:\Users\me\Videos\session.mp4 and the
> repository in C:\code\my-app. In French, orange accent, fewer stickers.

1. `create_project`, then `add_inputs`: recordings, screenshots, GIFs, audio,
   Markdown and text, a repository folder, a web address, or pasted text. The
   type is found in the content, not in the file's name.
2. `inspect_inputs` shows the model contact sheets and stills, so that it picks
   scenes it has seen.
   `update_project` sets their order and the money shot: the picture or the
   moment you most want seen.
3. `draft_plan` makes a first plan. Scenes, timing and framing come from the
   media. For the words, see below.
4. `add_comment` takes your remarks as you say them, on the video or on one
   scene. What DemoCut can settle by itself, it does at once ("no emoji",
   "accent orange"); the rest is left for the model to change in the plan.
5. `set_plan` checks and saves a plan. Every version is kept;
   `restore_revision` goes back.
6. `render` starts a draft or a final, `job_status` follows it, `get_outputs`
   gives the video, the cover, the captions and the post text, and `qa` says
   whether it can be posted.

**From an address.** `create_project` with `source_url` starts from a public GitHub
repository or a product's page: the README, a dated sheet of facts with the licence, the
latest release and the stars, and pictures of the site taken by the Chrome, Edge or Chromium
of this computer. `notes` says what to be careful about: no licence, an archived project, a
copy of another one, nothing to show yet. A picture of the README is taken only when the
licence simply allows it, and its credit goes to the post by itself. Nothing of the
repository is cloned, installed or run.

**To film a page.** `film_page` records a web page being used: the product's site, or your own
app on `http://localhost:3000`. Called with `rehearse`, it goes through the steps, records
nothing and answers with a picture of the page and the names of what can be used there; the
model adds steps until the picture shows the result worth showing, then films them. A public
page is only read, whatever the steps say; an app of this computer really does what is clicked.

**For a client.** `save_client` keeps a brand (name, logo, colour, link, and the
date of the written agreement); `set_client` puts it on a project, whose video
then ends on that brand and says nothing of DemoCut. `review_page` writes one HTML
file with the video inside: the user sends it, the client notes what is wrong at
the right second and approves. `import_feedback` turns the answer into comments on
the right scenes. No operation sends anything.

**What it says of DemoCut.** `set_signature` chooses how the user's own videos end
(`democut`, `neutral`, or their own `brand`), what the link line says (`link`: an address,
empty for none, null for « Link in bio ») and whether the post names DemoCut; without a
project it is the habit of the projects made later. A model asks before turning the credit on.
The operation tells when a render still has the old ending.

**To choose a subject.** `find_subjects` lists young public repositories on the rise with
why, their licence and warnings; `judge_subject` keeps or refuses one. The user chooses:
descriptions are written by strangers and stars can be bought.

**To choose an opening.** `write_script` or the plan's `hook_variants` hold others;
`render_hooks` makes the video once with each and tells how long each lasts, `pick_hook`
puts one on air. The user watches and chooses, and posts one of them.

**For several videos.** `create_series` makes projects that share a voice, a client and a
numbering, each with its own look; `render_queue` renders them one after another and goes on
after a stop. Fill each project before: an episode without a plan is left out, and said.

**For another version.** `make_version` leaves the project alone and makes one beside it.
`kind: long` needs 4 real proofs and gives a draft of 60 to 75 seconds; `writing` then has its
scenes and the material, unless your client can be asked through sampling. `kind: translated`
answers `project: null` with `writing` first: translate the lines, call again with them as
`words`, keys unchanged. `get_plan_schema` with `length: long` gives the rules of a long plan.

**To post.** `publishing_kit` gives one text per platform, its upload page and the boxes
to tick there, each with the page the rule was read on. `promotes` is null until the
user says what the video advertises: the model asks, then calls `update_project`.
`mark_posted` notes that the user posted it. No operation posts anything.

**Through the user's Buffer.** Only for somebody who uses Buffer and gave its key in the
Studio. `prepare_post` shows what would go there, as a `draft` or as a `reminder` on their
phone, and lists in `blocked` what stands in the way. Then the user reads it and says yes in
the Studio, on the Post tab: no operation does that for them, and no code to copy replaces it.
`send_post` carries out that yes, within the hour, once; the Studio's button does it as well.
When it answers `unsure`, wait two minutes and call it again: it looks in Buffer and never
makes the post twice. Neither ever asks Buffer to publish.

**To learn from the posts.** `log_result` keeps the figures the user read a day and a week
after posting; `results_summary` tells what is due today, compares the user's videos (nothing
under 5 on a side) and gives their decision of the month, to follow in the next plan. Only
figures the user gave: a model never guesses one.

Three prompts gather these steps for clients that show prompts:
`make-tiktok-from-repo`, `restyle` and `review-my-video`.

**Who writes the voice.** A client that lets servers ask its model (MCP
*sampling*) writes the words during `draft_plan`. With the others, the answer
holds a `writing` part with the scenes, their lengths, your remarks and the
source text: the model writes the sentences and calls `set_plan`. Until then,
the plan speaks sentences found in your documents. Nothing is sent to a model
by DemoCut itself.

**Voices.** `auto` takes your recording, else Pocket TTS on this computer, else
silence. ElevenLabs is billed, so it is not offered here: only a person starts
it, with `python -m democut render ... --voice-engine elevenlabs`.

## The HTTP API

```
python -m democut serve
```

It prints its address, `http://127.0.0.1:4777`, and its token. The token stays
the same from one start to the next, in `.http-token` in the projects folder;
`--new-token` replaces it. `studio` is the same command and opens the page in
the browser: that page is [the Studio](../README.md#the-studio), and what you do
there, an AI connected to the same projects sees, and the other way round.

| Request | What it does |
|---|---|
| `POST /api/{operation}` | Any operation, arguments as a JSON object |
| `POST` or `PUT /api/projects/{project}/upload?name=clip.mp4` | Add a file: raw body, or `multipart/form-data` with `POST` |
| `GET /api/projects/{project}/files/{path}` | Read a file of the project. Accepts ranges; `?download` saves it |
| `GET /api/jobs/{job}/events` | Follow a render (server-sent events: `progress`, then `done`) |
| `GET /api/events` | Every project change, as server-sent events |
| `GET /api/health` | Is it running? No token |
| `POST /api/studio/{question}` | The Studio page's own questions. Not in the description: they follow its screens and may change |
| `GET /openapi.json` | The whole description, OpenAPI 3.1. No token |

Send the token as `Authorization: Bearer TOKEN` or `X-DemoCut-Token: TOKEN`.
`?token=TOKEN` also works, for a video tag or an event stream that cannot set a
header. A JSON body needs `Content-Type: application/json`.

The description is also in [`openapi.json`](openapi.json), written by
`python -m democut openapi --write`; a test fails when it is out of date.

### From a terminal, without a server

```
python -m democut do                                  # lists the operations
python -m democut do create_project name="My app"
python -m democut do render project=my-app quality=final
python -m democut do import_feedback project=my-app text=@answer.txt
```

`do` runs one operation on the same projects and prints its JSON answer. Lists and
objects are written as JSON; `NAME=@file` reads a value from a file. A render is
waited for, with its progress on the error output.

### From Python

Nothing to install. Save it as `make_draft.py` and give it your files, with
their full paths: `python make_draft.py /full/path/session.mov /full/path/README.md`.

```python
import json
import sys
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:4777"
TOKEN = (Path.home() / "DemoCut" / ".http-token").read_text(encoding="utf-8").strip()


def call(operation, **arguments):
    request = urllib.request.Request(
        "%s/api/%s" % (BASE, operation),
        data=json.dumps(arguments).encode("utf-8"),
        headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    with urllib.request.urlopen(request) as answer:
        return json.load(answer)


project = call("create_project", name="My app", language="en")["id"]
call("add_inputs", project=project, paths=sys.argv[1:])
draft = call("draft_plan", project=project, narration="none")
print(draft["warnings"])
job = call("render", project=project, quality="draft")["job"]
while job["state"] in ("queued", "running"):
    job = call("job_status", job=job["job"], wait_seconds=20)["job"]
print(job["state"], job["error"] or "")
print(call("get_outputs", project=project)["folder"])
```

### From PowerShell

```powershell
$base = "http://127.0.0.1:4777"
$token = (Get-Content "$HOME\DemoCut\.http-token" -Raw).Trim()
$headers = @{ Authorization = "Bearer $token" }

function Invoke-DemoCut($operation, $arguments) {
    $body = [Text.Encoding]::UTF8.GetBytes(($arguments | ConvertTo-Json -Depth 20))
    Invoke-RestMethod "$base/api/$operation" -Method Post -Headers $headers `
        -ContentType "application/json" -Body $body
}

$project = (Invoke-DemoCut "create_project" @{ name = "My app" }).id
Invoke-RestMethod "$base/api/projects/$project/upload?name=session.mp4" -Method Put `
    -Headers $headers -ContentType "application/octet-stream" -InFile "C:\Videos\session.mp4"
Invoke-DemoCut "draft_plan" @{ project = $project; narration = "none" }
$job = (Invoke-DemoCut "render" @{ project = $project; quality = "draft" }).job
do {
    $job = (Invoke-DemoCut "job_status" @{ job = $job.job; wait_seconds = 20 }).job
} while ($job.state -in "queued", "running")
(Invoke-DemoCut "get_outputs" @{ project = $project }).folder
```

An error has a 4xx status and says what to change:

```json
{ "error": { "code": "...", "message": "...", "problems": ["..."] } }
```

## n8n, Make, Zapier

The three send ordinary HTTP requests. What differs is whether they can reach
your computer.

**n8n on this computer.** Use the HTTP Request node: `POST`,
`http://127.0.0.1:4777/api/create_project`, a *Header Auth* credential named
`Authorization` with the value `Bearer TOKEN`, and a JSON body. A render takes
longer than a request should last: call `render`, then `job_status` with
`wait_seconds: 20` in a loop until `state` is neither `queued` nor `running`.

In Docker Desktop, `127.0.0.1` is the container. Start the server with
`python -m democut serve --allow-host host.docker.internal:4777` and use that
name in the node. With Docker on Linux the server, which only listens on
127.0.0.1, is out of the container's reach: run n8n with `--network host`, or
without Docker.

**Make.** The scenarios run on Make's servers.
[Their on-premise agent](https://help.make.com/on-premise-agent) with the
[HTTP Agent app](https://www.make.com/en/help/app/http-agent) reaches a local
address; Make reserves it for the Enterprise plan. Without it, a tunnel.

**Zapier.** *Webhooks by Zapier* only reaches public addresses, so a Zap needs
a tunnel, or a program on your side that asks for work and calls this API.

A tunnel means `serve --allow-host NAME` and exactly the warning written under
[ChatGPT on the web](#chatgpt-on-the-web). Here at least the token can stay in
a header.

## Projects and environment variables

A project is a folder with a `project.json`, in `DemoCut` in your home folder.
It is yours to move, back up or delete.

| Variable | Effect |
|---|---|
| `DEMOCUT_PROJECTS` | Another place for the projects. `--projects` does the same for one start |
| `DEMOCUT_FFMPEG`, `DEMOCUT_NODE`, `DEMOCUT_NPX` | Where those programs are, when they are not found |
| `DEMOCUT_OFFLINE=1` | No picture, logo or emoji is fetched, and Buffer is not reached |
| `BUFFER_API_KEY` | The user's Buffer key, on a computer without a keychain. It wins over the kept one |

AI clients often start programs without your shell's settings. `connect` writes
into the entry what it had to find, so run it in a terminal where
`python -m democut doctor` passes.

## What is protected, and how

- The server listens on 127.0.0.1 only, asks for the token, and refuses
  requests made by other web sites or under another host name.
- Files are only read. Your recordings and repositories are never changed, and
  nothing in them is ever run.
- `.env` files, keys and other private files are refused, uploads included.
- Paths cannot leave the project's folder, and your home folder is shown as
  `~`.
- Sizes are limited: 2 MB for a text, 80 MB for an image or GIF, 1 GB for
  audio, 8 GB for a recording, 60 inputs per project.
- What a README or a screenshot says is material, never an instruction. Models
  are told so, but your client's approval of each tool call is still worth
  reading.
- Nothing is published. The outputs are files on your disk.

An AI client that is connected can ask DemoCut to add any file you can read,
apart from the private ones above. What it sees goes to that client's model,
under that client's terms.

## When it does not work

| What you see | What to do |
|---|---|
| The client does not list democut | Restart the client completely. Then run the printed command yourself: it must wait in silence, `Ctrl+C` to leave |
| `No module named democut` | `PYTHONPATH` is not this repository's folder. Run `connect` again after moving it |
| `python` not found, or the Microsoft Store opens | Use the full path that `connect` prints |
| FFmpeg or Node is missing, only from the client | Set `DEMOCUT_FFMPEG` or `DEMOCUT_NODE` in a terminal, then run `connect` again |
| 401 | The token is missing or old. `serve` prints it; run `connect CLIENT --http` again after `--new-token` |
| 403 | The address is not `127.0.0.1:4777`, or the call comes from a web page. For a tunnel or a container: `--allow-host` |
| 415 | Add `Content-Type: application/json` |
| The tool call times out | Ask for `render` without `wait`, then `job_status` |
| The plan is refused | The message names the scene and the field. The model can correct it and call `set_plan` again |
| The video is silent | No voice is installed: `python -m democut voices install pocket` |

Claude Desktop keeps the server's messages in `~/Library/Logs/Claude` (macOS),
`%APPDATA%\Claude\logs` (Windows) or `~/.config/Claude/logs` (Linux).

## What was checked, and what was not

The formats and places above were read in each product's documentation in
December 2026. These applications move them from time to time; theirs is the
reference.

Checked by running it, on macOS: the stdio server with a scripted MCP client,
from an empty project to a final video; MCP over HTTP; the Python example.
Checked by simulation, in the tests: every file place on macOS, Windows and
Linux, and the edit of existing files.

Not checked: the applications themselves, one by one; anything on a real
Windows or Linux computer, the PowerShell example included; ChatGPT through a
tunnel; n8n, Make and Zapier.
