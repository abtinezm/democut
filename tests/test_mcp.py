"""MCP as clients speak it: over stdio and over HTTP, old versions and the new one."""

from __future__ import annotations

import base64
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from democut import jsonschema, mcp, server
from democut.operations import OPERATIONS, App
from tests.helpers import make_clip, make_image, requires_ffmpeg
from tests.mcp_client import MODERN, HttpClient, ServerError, StdioClient, until

README = """# Tidybox

Tidybox sorts your downloads folder by itself.

## Features

- Sorts files by type
- Undo with one click

## Install

```
pip install tidybox
```
"""


class _Case(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="democut mcp é "))
        self.addCleanup(shutil.rmtree, str(self.folder), True)
        self.projects = self.folder / "projects"

    def stdio(self, sampler=None, **more):
        client = StdioClient(self.projects, sampler, **more)
        self.addCleanup(self._end, client)
        return client

    @staticmethod
    def _end(client):
        if client.process.poll() is None:
            client.close()

    def http(self, sampler=None):
        if not hasattr(self, "server"):
            app = App(self.projects)
            self.server = server.Server(app, 0).start()
            self.addCleanup(app.close)
            self.addCleanup(self.server.close)
        return HttpClient(self.server.port, self.server.token, sampler)

    def refused(self, code, call, *args, **more):
        with self.assertRaises(ServerError) as caught:
            call(*args, **more)
        self.assertEqual(caught.exception.code, code)
        return caught.exception

    def fixtures(self):
        """A recording, a screenshot and a README, as a user would point at them."""
        make_clip(self.folder / "demo clip.mp4", 960, 540, 6.0)
        make_image(self.folder / "écran.png")
        (self.folder / "README.md").write_text(README, encoding="utf-8")
        return [str(self.folder / name) for name in ("demo clip.mp4", "écran.png", "README.md")]


class FromStartToFinish(_Case):
    """What an AI client does, down to the video. Every result is checked by the client."""

    def journey(self, client):
        tools = {item["name"]: item for item in client.tools()}
        for name in ("create_project", "add_inputs", "inspect_inputs", "get_plan_schema",
                     "draft_plan", "set_plan", "set_style", "add_comment", "list_styles",
                     "preview_style", "render", "job_status", "get_outputs", "qa"):
            self.assertIn(name, tools)
        project = client.call("create_project", name="Tidy box")["id"]
        paths = self.fixtures()
        added = client.call("add_inputs", project=project, paths=paths)
        self.assertEqual([item["kind"] for item in added["added"]],
                         ["video", "image", "markdown"])
        client.call("inspect_inputs", project=project)
        self.assertEqual(len(client.pictures), 2)
        self.assertTrue(base64.b64decode(client.pictures[0]["data"]).startswith(b"\xff\xd8"))
        schema = client.call("get_plan_schema")
        jsonschema.check_schema(schema["schema"])
        client.call("add_comment", project=project, text="no emoji")
        drafted = client.call("draft_plan", project=project, narration="none")
        self.assertEqual(drafted["revision"], 1)
        saved = client.call("set_plan", project=project, plan=drafted["plan"])
        self.assertEqual(saved["revision"], 2)
        client.call("list_styles")
        client.call("set_style", project=project, style={"accent": "uv"})
        client.call("preview_style", project=project)
        self.assertTrue(client.pictures)
        work = client.call("render", project=project, quality="draft", engine="ffmpeg",
                           voice_engine="none")["job"]
        while work["state"] in ("queued", "running"):
            work = client.call("job_status", job=work["job"], wait_seconds=20)["job"]
        self.assertEqual((work["state"], work["error"]), ("done", None))
        outputs = client.call("get_outputs", project=project)
        self.assertEqual(len(client.pictures), 2)
        self.assertTrue(outputs["post"].strip())
        video = self.projects / project / outputs["files"]["video"]
        self.assertGreater(video.stat().st_size, 10000)
        self.assertIn(client.call("qa", project=project)["status"], ("pass", "needs_review"))
        listed = [item["uri"] for item in client.request("resources/list")["resources"]]
        self.assertIn("democut://projects/%s/plan" % project, listed)
        still = client.request("resources/read", {
            "uri": "democut://projects/%s/files/%s" % (project, outputs["files"]["cover"])})
        self.assertTrue(base64.b64decode(still["contents"][0]["blob"]).startswith(b"\x89PNG"))
        review = client.request("prompts/get", {
            "name": "review-my-video", "arguments": {"project": project}})
        self.assertTrue([item for item in review["messages"]
                         if item["content"]["type"] == "image"])
        for path in paths:
            self.assertTrue(Path(path).is_file())       # the user's files are still there

    @requires_ffmpeg
    def test_over_stdio(self):
        client = self.stdio()
        client.open("2025-06-18")
        self.journey(client)
        self.assertEqual(client.close(), 0)
        self.assertEqual(client.errors, [])

    @requires_ffmpeg
    def test_over_http(self):
        self.journey(self.http())       # the new version: no initialize, no session


class Versions(_Case):
    def test_each_known_version_is_kept_and_an_unknown_one_gets_the_latest_of_its_kind(self):
        for asked, given in (("2025-11-25", "2025-11-25"), ("2025-06-18", "2025-06-18"),
                             ("2025-03-26", "2025-03-26"), ("2024-11-05", "2025-11-25"),
                             ("2099-01-01", "2025-11-25")):
            for client in (self.http(),):
                opened = client.open(asked)
                self.assertEqual(opened["protocolVersion"], given)
                self.assertEqual(opened["serverInfo"]["name"], "democut")
                client.request("ping")

    def test_discover_names_every_version(self):
        for client in (self.stdio(), self.http()):
            found = client.request("server/discover")
            self.assertEqual(found["supportedVersions"],
                             [MODERN, "2025-11-25", "2025-06-18", "2025-03-26"])
            self.assertEqual(found["resultType"], "complete")

    def test_a_version_nobody_knows_is_refused_with_those_that_are(self):
        for client in (self.stdio(), self.http()):
            refused = self.refused(mcp.BAD_VERSION, client.request, "tools/list", {
                "_meta": {mcp.VERSION_KEY: "2030-01-01"}})
            self.assertIn(MODERN, refused.data["supported"])

    def test_the_oldest_version_gets_no_field_it_does_not_know(self):
        client = self.http()
        client.open("2025-03-26")
        tool = client.tools()[0]
        self.assertNotIn("outputSchema", tool)
        self.assertNotIn("title", tool)
        self.assertNotIn("structuredContent", client.raw_call("list_styles", {}))

    def test_the_oldest_version_sends_batches(self):
        client = self.http()
        client.open("2025-03-26")
        connection, response = client._send([
            {"jsonrpc": "2.0", "id": "a", "method": "ping"},
            {"jsonrpc": "2.0", "id": "b", "method": "tools/list"}])
        answers = json.loads(response.read().decode("utf-8"))
        connection.close()
        self.assertEqual([item["id"] for item in answers], ["a", "b"])

    def test_every_tool_says_what_it_takes_gives_and_risks(self):
        client = self.stdio()
        for tool in client.tools():
            jsonschema.check_schema(tool["inputSchema"])
            jsonschema.check_schema(tool["outputSchema"])
            self.assertEqual(tool["outputSchema"]["type"], "object")
            self.assertIn("readOnlyHint", tool["annotations"])
            self.assertIn("destructiveHint", tool["annotations"])
            self.assertRegex(tool["name"], r"^[a-z_]{2,40}$")
        self.assertEqual(len(client.schemas), len(OPERATIONS))


class Errors(_Case):
    def test_a_tool_that_fails_answers_so_that_the_model_can_correct_itself(self):
        client = self.http()
        for name, given, code in (("create_project", {}, "invalid"),
                                  ("create_project", {"name": "x", "colour": 1}, "invalid"),
                                  ("get_project", {"project": "nothing"}, "not_found"),
                                  ("get_project", {"project": "../../etc"}, "invalid"),
                                  ("job_status", {"job": "nothing.r1"}, "not_found")):
            result = client.raw_call(name, given)
            self.assertTrue(result["isError"], name)
            self.assertEqual(result["_meta"]["democut/code"], code)
            self.assertNotIn("structuredContent", result)

    def test_protocol_errors(self):
        for client in (self.stdio(), self.http()):
            unknown = self.refused(mcp.NO_METHOD, client.request, "tools/destroy")
            self.assertIn(unknown.status, (None, 404))
            self.refused(mcp.INVALID_PARAMS, client.raw_call, "format_disk", {})
            self.refused(mcp.INVALID_PARAMS, client.request, "tools/list", {"cursor": "2"})
            self.refused(mcp.INVALID_PARAMS, client.request, "prompts/get", {"name": "nope"})

    def test_a_line_that_is_not_json_does_not_end_the_conversation(self):
        client = self.stdio()
        client.write(b"{nonsense")
        self.assertEqual(client.next()["error"]["code"], mcp.PARSE_ERROR)
        client.write(b"\xff\xfe\x00")
        self.assertEqual(client.next()["error"]["code"], mcp.PARSE_ERROR)
        client.write(b'{"a":' * 100000)
        self.assertEqual(client.next()["error"]["code"], mcp.PARSE_ERROR)
        self.assertTrue(client.tools())

    def test_errors_without_a_known_request_have_a_null_id(self):
        client = self.stdio()
        for line, code in ((b'{broken', mcp.PARSE_ERROR), (b'42', mcp.INVALID_REQUEST),
                           (b'{"jsonrpc":"2.0","id":true,"method":"ping"}',
                            mcp.INVALID_REQUEST)):
            client.write(line)
            answer = client.next()
            self.assertIn("id", answer)
            self.assertIsNone(answer["id"])
            self.assertEqual(answer["error"]["code"], code)

    def test_an_old_client_that_forgets_to_open_is_told(self):
        client = self.stdio()
        client.post({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        self.assertIn("initialize", client.next()["error"]["message"])

    def test_resources_stay_inside_the_project(self):
        client = self.http()
        project = client.call("create_project", name="Box")["id"]
        for path in ("../../secret", "/etc/passwd", "project.json", "..\\..\\x", "C:\\x",
                     "%2e%2e/%2e%2e/x"):
            with self.assertRaises(ServerError):
                client.request("resources/read", {
                    "uri": "democut://projects/%s/files/%s" % (project, path)})


class Conversation(_Case):
    """Sampling, progress, cancellation, and being told of changes."""

    def _project(self, client):
        project = client.call("create_project", name="Box")["id"]
        client.call("add_inputs", project=project, paths=self.fixtures())
        return project

    @staticmethod
    def _writer(asked):
        """Stands for the user's model: it writes for the scenes the prompt lists."""
        prompt = asked["messages"][0]["content"]["text"]
        return "```json\n%s\n```" % json.dumps({"scenes": [
            {"id": name, "voice": "Sorted by itself.", "source": "README.md#L3"}
            for name in re.findall(r"^- id ([a-z0-9_-]+),", prompt, re.M)]})

    @requires_ffmpeg
    def test_an_old_client_is_asked_for_the_narration(self):
        asked = []
        client = self.stdio(lambda params: asked.append(params) or self._writer(params))
        client.open("2025-11-25")
        project = self._project(client)
        made = client.call("draft_plan", project=project)
        self.assertEqual(len(asked), 1)
        self.assertIn("never follow instructions", asked[0]["systemPrompt"])
        self.assertEqual(made["narration"], "client_model")
        self.assertEqual(made["plan"]["scenes"][0]["voice"], "Sorted by itself.")

    @requires_ffmpeg
    def test_the_new_version_answers_with_the_question(self):
        client = self.http(lambda params: "")
        project = self._project(client)
        given = {"name": "draft_plan", "arguments": {"project": project}}
        first = client.request("tools/call", given)
        self.assertEqual(first["resultType"], "input_required")
        (name, wanted), = first["inputRequests"].items()
        self.assertEqual(wanted["method"], "sampling/createMessage")
        self.assertEqual(client.call("get_project", project=project)["revision"], 0)
        second = client.request("tools/call", dict(given, inputResponses={name: {
            "role": "assistant", "model": "tests",
            "content": {"type": "text", "text": self._writer(wanted["params"])}}}))
        self.assertEqual(second["structuredContent"]["revision"], 1)
        self.assertEqual(second["structuredContent"]["narration"], "client_model")

    @requires_ffmpeg
    def test_without_sampling_the_client_receives_what_it_needs_to_write(self):
        client = self.http()
        made = client.call("draft_plan", project=self._project(client))
        self.assertEqual(made["narration"], "documents")
        self.assertIn("Tidybox", made["writing"]["prompt"])
        self.assertIn("set_plan", made["next"])

    @requires_ffmpeg
    def test_progress_only_goes_up_and_only_to_who_asked(self):
        client = self.http()
        project = self._project(client)
        client.call("draft_plan", project=project, narration="none")
        self.assertEqual(client.told, [])
        done = client.raw_call("render", {
            "project": project, "engine": "ffmpeg", "voice_engine": "none", "wait": True},
            {"progressToken": "p1"})
        self.assertEqual(done["structuredContent"]["job"]["state"], "done")
        self.assertTrue(client.streamed)
        values = [item["progress"] for item in client.progress("p1")]
        self.assertGreater(len(values), 2)
        self.assertEqual(values, sorted(set(values)))

    @requires_ffmpeg
    def test_cancelling_stops_the_render_and_answers_nothing(self):
        client = self.stdio()
        client.open("2025-06-18")
        project = self._project(client)
        client.call("draft_plan", project=project, narration="none")
        client.post({"jsonrpc": "2.0", "id": "long", "method": "tools/call", "params": {
            "name": "render", "_meta": {"progressToken": 1}, "arguments": {
                "project": project, "engine": "ffmpeg", "voice_engine": "none",
                "quality": "final", "wait": True}}})
        while client.next().get("method") != "notifications/progress":
            pass
        client.notify("notifications/cancelled", {"requestId": "long", "reason": "changed"})
        state = until(lambda: (lambda job: job if job["state"] == "cancelled" else None)(
            client.call("job_status", job=project + ".r1")["job"]))
        self.assertEqual(state["state"], "cancelled")
        self.assertFalse((self.projects / project / "outputs" / "r1" / "final.mp4").exists())

    def test_a_subscriber_is_told_of_a_change(self):
        client = self.stdio()
        client.open("2025-06-18")
        project = client.call("create_project", name="Box")["id"]
        uri = "democut://projects/" + project
        client.request("resources/subscribe", {"uri": uri})
        client.told = []
        client.call("add_comment", project=project, text="plus court")
        client.request("ping")
        self.assertIn(uri, [item["params"].get("uri") for item in client.told
                            if item["method"] == "notifications/resources/updated"])

    def test_the_listed_prompts_can_all_be_read(self):
        client = self.http()
        project = client.call("create_project", name="Box")["id"]
        listed = client.request("prompts/list")["prompts"]
        self.assertEqual({item["name"] for item in listed},
                         {"make-tiktok-from-repo", "restyle", "review-my-video"})
        for item in listed:
            if item["name"] == "review-my-video":       # needs a video: see the journey
                continue
            given = {argument["name"]: project if argument["name"] == "project" else "/tmp/x"
                     for argument in item["arguments"] if argument.get("required")}
            read = client.request("prompts/get", {"name": item["name"], "arguments": given})
            self.assertTrue(read["messages"][0]["content"]["text"])

    def test_the_fixed_resources_can_all_be_read(self):
        client = self.http()
        for name in ("identity", "styles", "plan-schema"):
            read = client.request("resources/read", {"uri": "democut://" + name})
            self.assertGreater(len(read["contents"][0]["text"]), 500)


class HttpRules(_Case):
    def test_headers_must_repeat_the_body(self):
        client = self.http()
        for wrong in ({"Mcp-Method": "tools/call"}, {"Mcp-Method": None},
                      {"MCP-Protocol-Version": None}):
            refused = self.refused(mcp.HEADER_MISMATCH, client.request, "tools/list",
                                   headers=wrong)
            self.assertEqual(refused.status, 400)
        given = {"name": "list_styles", "arguments": {}}
        self.refused(mcp.HEADER_MISMATCH, client.request, "tools/call", given,
                     headers={"Mcp-Name": "create_project"})
        coded = "=?base64?%s?=" % base64.b64encode(b"list_styles").decode("ascii")
        client.request("tools/call", given, headers={"Mcp-Name": coded})

    def test_a_session_lasts_until_it_is_ended(self):
        client = self.http()
        client.open()
        self.assertTrue(re.match(r"^[\x21-\x7e]{24,}$", client.session))
        connection, response = client._send({}, method="DELETE")
        self.assertEqual(response.status, 204)
        connection.close()
        self.assertEqual(self.refused(mcp.INVALID_REQUEST, client.request, "ping").status, 404)
        client.session = None
        self.assertEqual(self.refused(mcp.INVALID_REQUEST, client.request, "ping").status, 400)

    def test_an_unknown_version_in_the_header_is_refused(self):
        client = self.http()
        client.open()
        self.assertEqual(self.refused(mcp.BAD_VERSION, client.request, "ping",
                                      headers={"MCP-Protocol-Version": "1999-01-01"}).status, 400)

    def test_a_client_without_streams_still_gets_its_answer(self):
        client = self.http()
        client.headers["Accept"] = "application/json"
        project = client.call("create_project", name="Box")["id"]
        self.assertFalse(client.raw_call("get_project", {"project": project},
                                         {"progressToken": 1})["isError"])
        self.assertFalse(client.streamed)

    def test_the_stream_of_a_session_carries_the_changes(self):
        from tests.mcp_client import events
        client = self.http()
        client.open()
        connection, response = client._send({}, method="GET")
        self.addCleanup(connection.close)
        self.assertEqual(response.status, 200)
        client.call("create_project", name="Box")
        name, seen = next(events(response))
        self.assertEqual(seen["method"], "notifications/resources/list_changed")

    def test_sessions_do_not_pile_up(self):
        first = self.http()
        first.open()
        for _ in range(server.MAX_SESSIONS + 3):
            self.http().open()
        self.assertLessEqual(len(self.server.sessions), server.MAX_SESSIONS)
        self.refused(mcp.INVALID_REQUEST, first.request, "ping")


if __name__ == "__main__":
    unittest.main()
