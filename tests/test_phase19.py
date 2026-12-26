"""Independent protocol and contract checks that do not need a listening socket."""

import json
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from democut import connect, jsonschema, mcp, node, openapi, server, studio_api
from tests.mcp_client import ServerError, StdioClient


class ProtocolReview(unittest.TestCase):
    def setUp(self):
        self.room = Path(tempfile.mkdtemp(prefix="democut-review-"))
        self.addCleanup(shutil.rmtree, str(self.room), True)

    def client(self):
        client = StdioClient(self.room)
        self.addCleanup(client.close)
        return client

    def test_negotiation_tools_resources_and_prompts_over_stdio(self):
        for version in mcp.LEGACY + ("2099-01-01",):
            client = self.client()
            opened = client.open(version)
            self.assertEqual(opened["protocolVersion"],
                             version if version in mcp.LEGACY else mcp.LEGACY[0])
            tools = client.tools()
            self.assertGreaterEqual(len(tools), 21)
            for tool in tools:
                jsonschema.check_schema(tool["inputSchema"])
                if version != mcp.OLDEST:
                    jsonschema.check_schema(tool["outputSchema"])
            client.request("resources/templates/list")
            for name in ("identity", "styles", "plan-schema"):
                data = client.request("resources/read", {"uri": "democut://" + name})
                self.assertTrue(data["contents"][0]["text"])
            project = client.raw_call("create_project", {"name": "Review"})
            self.assertFalse(project["isError"])
            data = json.loads(project["content"][0]["text"])
            if version != mcp.OLDEST:
                self.assertEqual(data, project["structuredContent"])
                self.assertEqual(jsonschema.problems(data, client.schemas["create_project"]), [])
            for prompt in client.request("prompts/list")["prompts"]:
                if prompt["name"] == "review-my-video":
                    continue  # Requires a render; covered by the existing journey.
                arguments = {item["name"]: data["id"] if item["name"] == "project"
                             else str(self.room) for item in prompt.get("arguments", [])
                             if item.get("required")}
                self.assertTrue(client.request("prompts/get", {
                    "name": prompt["name"], "arguments": arguments})["messages"])

    def test_malformed_client_response_does_not_close_stdio(self):
        client = self.client()
        client.open()
        client.post({"jsonrpc": "2.0", "id": [], "result": {}})
        answer = client.next(patience=5)
        self.assertEqual(answer["error"]["code"], mcp.INVALID_REQUEST)
        self.assertEqual(client.request("ping"), {})

    def test_stateless_stdio_discovery_and_structured_content(self):
        client = self.client()
        discovered = client.request("server/discover")
        self.assertIn(mcp.MODERN[0], discovered["supportedVersions"])
        self.assertEqual(discovered["resultType"], "complete")
        tools = client.tools()
        made = client.call("create_project", name="Stateless review")
        self.assertTrue(made["id"])
        self.assertTrue(all("outputSchema" in tool for tool in tools))

    def test_initialize_requires_capabilities_and_client_information(self):
        client = self.client()
        valid = {"protocolVersion": mcp.LEGACY[0], "capabilities": {},
                 "clientInfo": {"name": "review", "version": "1"}}
        for field in valid:
            given = dict(valid)
            del given[field]
            with self.assertRaises(ServerError) as caught:
                client.request("initialize", given)
            self.assertEqual(caught.exception.code, mcp.INVALID_PARAMS)
        self.assertEqual(client.open()["serverInfo"]["name"], "democut")

    def test_progress_tokens_are_monotonic_and_cancellation_suppresses_them(self):
        sent, stop = [], threading.Event()
        request = mcp.Request(1, {"_meta": {"progressToken": "review"}}, mcp.LEGACY[0],
                              {}, "info", sent.append, stop, mcp.Peer())
        for share in (0, 0.1, 0.05, 0.5, 1):
            request._told_at = 0
            request.progress(share, "review")
        values = [item["params"]["progress"] for item in sent]
        self.assertEqual(values, [0, 10, 50, 100])
        self.assertTrue(all(item["params"]["progressToken"] == "review" for item in sent))
        stop.set()
        request.progress(1, "cancelled")
        self.assertEqual(len(sent), 4)


class ContractReview(unittest.TestCase):
    def test_studio_routes_and_http_methods_are_in_openapi(self):
        paths = openapi.document()["paths"]
        ids = []
        for name, route in studio_api.ROUTES.items():
            described = paths["/api/studio/" + name]["post"]
            self.assertEqual(described["requestBody"]["content"]["application/json"]["schema"],
                             openapi._named(route.input))
        self.assertIn("put", paths["/api/projects/{project}/upload"])
        self.assertIn("head", paths["/api/projects/{project}/files/{file}"])
        for methods in paths.values():
            ids.extend(method["operationId"] for method in methods.values())
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(openapi.SHIPPED.read_text(encoding="utf-8"), openapi.shipped_text())

    def test_windows_commands_survive_config_serialization(self):
        command = r"C:\Users\Élodie\Demo Cut\python.exe"
        environment = {"PYTHONPATH": r"C:\Users\Élodie\Demo Cut"}
        with mock.patch.object(connect.sys, "executable", command), mock.patch.object(
                connect, "_environment", return_value=environment):
            for client in connect.CLIENTS.values():
                added = connect.entry(client)
                self.assertEqual(added["command"], command)
                text = connect.snippet(client, added)
                if client.section != "mcp_servers":
                    self.assertEqual(json.loads(text)[client.section]["democut"], added)
                else:
                    self.assertIn(json.dumps(command, ensure_ascii=False), text)
                    self.assertIn(json.dumps(environment["PYTHONPATH"], ensure_ascii=False), text)


class StudioReview(unittest.TestCase):
    def test_skip_link_focus_without_router_navigation(self):
        program = node.find_node()
        if not program:
            self.skipTest("Node is optional; needed for the DOM simulation")
        script = Path(__file__).with_name("studio_accessibility.mjs")
        done = subprocess.run([program, str(script)], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, shell=False, timeout=15)
        self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace"))

    def test_offline_shell_has_every_module_and_no_external_dependency(self):
        worker = (server.STATIC / "sw.js").read_text(encoding="utf-8")
        shell = re.findall(r"'(/[^']*)'", worker.split("const SHELL", 1)[1].split("];")[0])
        for script in server.STATIC.glob("*.js"):
            if script.name != "sw.js":
                self.assertIn("/" + script.name, shell)
        for path in shell:
            root = server.ASSETS if path.startswith("/fonts/") or path == "/wordmark.svg" else server.STATIC
            self.assertTrue((root / (path.lstrip("/") or "index.html")).is_file(), path)
        for path in server.STATIC.iterdir():
            if path.suffix in (".js", ".css", ".html", ".webmanifest"):
                text = path.read_text(encoding="utf-8")
                self.assertEqual(re.findall(
                    r'''(?:src|href|url|import|from|fetch)\W{1,3}(https?://[^"') ]+)''', text), [])


class HttpHandlerSimulation(unittest.TestCase):
    """Exercise real handlers with memory streams; this does not prove socket behavior."""

    def setUp(self):
        from types import SimpleNamespace
        from democut.operations import App
        self.room = Path(tempfile.mkdtemp(prefix="democut-http-review-"))
        self.addCleanup(shutil.rmtree, str(self.room), True)
        self.app = App(self.room)
        self.addCleanup(self.app.close)
        self.server = SimpleNamespace(app=self.app, token="review-token", hosts={"127.0.0.1:4777"},
                                      origins={"http://127.0.0.1:4777"},
                                      url="http://127.0.0.1:4777", closing=threading.Event())

    def request(self, method, path, body=b"", token=True, **headers):
        import io
        from email.message import Message
        from types import SimpleNamespace
        handler = object.__new__(server.Handler)
        handler.server, handler.command, handler.path = self.server, method, path
        handler.request_version, handler.requestline = "HTTP/1.1", method + " " + path
        handler.headers = Message()
        for name, value in dict({"Host": "127.0.0.1:4777", "Content-Length": str(len(body))},
                                **headers).items():
            handler.headers[name] = value
        if token:
            handler.headers["Authorization"] = "Bearer " + self.server.token
        handler.rfile, handler.wfile = io.BytesIO(body), io.BytesIO()
        handler.close_connection = False
        handler.gone = lambda: False
        handler.connection = SimpleNamespace(shutdown=lambda *_: None, settimeout=lambda *_: None)
        handler._handle()
        head, _, data = handler.wfile.getvalue().partition(b"\r\n\r\n")
        return int(head.split()[1]), data

    def test_every_documented_private_route_requires_token(self):
        for path, methods in openapi.document()["paths"].items():
            if path == "/api/health":
                continue
            for method in methods:
                self.assertEqual(self.request(method.upper(), path, token=False)[0], 401, path)
        self.assertEqual(self.request("POST", "/mcp", token=False)[0], 401)
        self.assertEqual(self.request("GET", "/api/health", token=False)[0], 200)
        self.assertEqual(self.request("GET", "/api/health", Origin="https://example.com")[0], 403)
        self.assertEqual(self.request("GET", "/api/health", Host="evil.example:4777")[0], 403)

    def test_upload_and_download_cannot_escape_or_execute_user_code(self):
        status, data = self.request("POST", "/api/create_project", b'{"name":"Review"}')
        self.assertEqual(status, 200)
        project = json.loads(data)["id"]
        path = "/api/projects/" + project
        script = b'print("USER FILE MUST NOT EXECUTE")\n'
        with mock.patch("subprocess.Popen", side_effect=AssertionError("user code executed")):
            status, data = self.request("POST", path + "/upload?name=C%3A%5C..%5C..%5Ctake.py", script)
        self.assertEqual(status, 200, data)
        added = json.loads(data)["added"][0]
        stored = self.room / project / added["file"]
        self.assertEqual(stored.read_bytes(), script)
        self.assertEqual(stored.suffix, ".txt")
        for relative in ("../../.http-token", "C:%5CWindows%5Csecret", "%2e%2e/project.json"):
            self.assertIn(self.request("GET", path + "/files/" + relative)[0], (400, 404))
        with mock.patch("subprocess.Popen", side_effect=AssertionError("executable launched")):
            status, _ = self.request("POST", path + "/upload?name=tool.exe", b"MZ" + bytes(range(256)))
        self.assertEqual(status, 400)
        self.assertEqual(list((self.room / project).glob("upload-*")), [])

    def test_upload_size_limit_refuses_before_reading(self):
        status, data = self.request("POST", "/api/create_project", b'{"name":"Review"}')
        project = json.loads(data)["id"]
        with mock.patch.object(server, "MAX_VIDEO_BYTES", 2):
            status, _ = self.request("POST", "/api/projects/" + project + "/upload?name=a.txt", b"abcd")
        self.assertEqual(status, 413)
