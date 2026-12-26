"""The local HTTP API: who may talk to it, what it accepts, and what it says."""

from __future__ import annotations

import http.client
import io
import json
import os
import shutil
import socket
import stat
import tempfile
import unittest
from pathlib import Path

from democut import contracts, jsonschema, openapi, server
from democut.operations import OPERATIONS, App
from tests.helpers import make_clip, make_image, requires_ffmpeg
from tests.mcp_client import events

BOUNDARY = "----demo"


def form(*files):
    parts = []
    for name, data in files:
        parts.append(("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"%s\"\r\n"
                      "Content-Type: application/octet-stream\r\n\r\n" % (BOUNDARY, name)
                      ).encode("utf-8") + data + b"\r\n")
    return b"".join(parts) + ("--%s--\r\n" % BOUNDARY).encode("ascii")


class _Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = Path(tempfile.mkdtemp(prefix="democut api "))
        cls.app = App(cls.folder / "projects")
        cls.server = server.Server(cls.app, 0).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.close()
        cls.app.close()
        shutil.rmtree(str(cls.folder), True)

    def ask(self, method, path, body=None, headers=None, token=True):
        sent = {"Authorization": "Bearer " + self.server.token} if token else {}
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode("utf-8")
            sent["Content-Type"] = "application/json"
        sent.update(headers or {})
        connection = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=240)
        try:
            connection.request(method, path, body, sent)
            response = connection.getresponse()
            self.headers = {name.lower(): value for name, value in response.getheaders()}
            data = response.read()
        finally:
            connection.close()
        # A HEAD answer keeps the headers of the GET but never has a body.
        if method != "HEAD" and self.headers.get("content-type", "").startswith("application/json"):
            data = json.loads(data.decode("utf-8"))
        return response.status, data

    def do(self, name, /, **given):
        status, data = self.ask("POST", "/api/" + name, given)
        self.assertEqual(status, 200, data)
        self.assertEqual(jsonschema.problems(data, OPERATIONS[name].output), [])
        return data

    def project(self):
        return self.do("create_project", name="Box")["id"]


class WhoMayAsk(_Case):
    def test_nothing_is_done_without_the_token(self):
        for path in ("/api/list_projects", "/api/create_project", "/mcp",
                     "/api/projects/x/upload?name=a.png"):
            for headers in ({}, {"Authorization": "Bearer wrong"}, {"X-DemoCut-Token": "é"},
                            {"Authorization": "Basic " + self.server.token}):
                status, _ = self.ask("POST", path, b"{}", {
                    name: value.encode("utf-8") for name, value in headers.items()}, token=False)
                self.assertEqual(status, 401, (path, headers))
        for path in ("/api/projects/x/files/a.png", "/api/jobs/x.r1/events", "/api/events", "/mcp",
                     "/api/list_projects?token=" + self.server.token[:-1]):
            self.assertEqual(self.ask("GET", path, token=False)[0], 401, path)

    def test_the_token_goes_in_a_header_or_in_the_address(self):
        given = {"Content-Type": "application/json"}
        for path, headers in (("", {"X-DemoCut-Token": self.server.token}),
                              ("?token=" + self.server.token, {})):
            self.assertEqual(self.ask("POST", "/api/list_projects" + path, b"{}",
                                      dict(given, **headers), token=False)[0], 200)

    def test_other_sites_are_refused_even_with_the_token(self):
        own = self.server.url
        for origin, status in ((own, 200), (own.replace("127.0.0.1", "localhost"), 200),
                               ("https://evil.example", 403), ("null", 403),
                               ("http://127.0.0.1:1", 403), (own + ".evil.example", 403)):
            self.assertEqual(self.ask("POST", "/api/list_projects", {}, {"Origin": origin})[0],
                             status, origin)
        self.assertNotIn("access-control-allow-origin", self.headers)
        self.assertEqual(self.ask("OPTIONS", "/api/list_projects", headers={
            "Origin": "https://evil.example"})[0], 403)

    def test_a_name_made_to_point_here_is_refused(self):
        for host in ("evil.example", "evil.example:%d" % self.server.port, "127.0.0.1", ""):
            self.assertEqual(self.ask("GET", "/", headers={"Host": host})[0], 403, host)

    def test_it_listens_on_this_computer_only(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")

    def test_the_token_is_kept_and_can_be_renewed(self):
        root = self.folder / "tokens"
        first = server.saved_token(root)
        self.assertEqual(server.saved_token(root), first)
        self.assertGreaterEqual(len(first), 40)
        self.assertNotEqual(server.saved_token(root, renew=True), first)
        if os.name != "nt":
            mode = (root / server.TOKEN_FILE).stat().st_mode
            self.assertEqual(stat.S_IMODE(mode), 0o600)

    def test_the_token_file_is_not_a_project_nor_a_page(self):
        self.assertEqual(self.do("list_projects")["projects"].count(server.TOKEN_FILE), 0)
        self.assertEqual(self.ask("GET", "/" + server.TOKEN_FILE)[0], 404)


class Requests(_Case):
    def test_errors_have_one_form(self):
        project = self.project()
        cases = [("POST", "/api/create_project", {}, 400, "invalid"),
                 ("POST", "/api/get_project", {"project": "nothing"}, 404, "not_found"),
                 ("POST", "/api/get_project", {"project": "../x"}, 400, "invalid"),
                 ("POST", "/api/nothing", {}, 404, "not_found"),
                 ("GET", "/api/list_projects", None, 405, "method"),
                 ("POST", "/api/create_project", [1], 400, "invalid"),
                 ("POST", "/api/draft_plan", {"project": project}, 400, "invalid")]
        for method, path, body, status, code in cases:
            seen, data = self.ask(method, path, body)
            self.assertEqual((seen, data["error"]["code"]), (status, code), path)
            self.assertTrue(data["error"]["problems"])

    def test_a_body_must_be_json_and_say_so(self):
        # A page of another site can send text/plain without asking the browser first.
        self.assertEqual(self.ask("POST", "/api/list_projects", b"{}", {
            "Content-Type": "text/plain"})[0], 415)
        for body in (b"{", b'{"a":' * 100000):
            self.assertEqual(self.ask("POST", "/api/list_projects", body, {
                "Content-Type": "application/json"})[0], 400)

    def test_an_announced_length_over_the_limit_is_refused_before_it_is_read(self):
        with socket.create_connection(("127.0.0.1", self.server.port), 10) as raw:
            raw.sendall(("POST /api/list_projects HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n"
                         "Authorization: Bearer %s\r\nContent-Length: 99999999999\r\n\r\n"
                         % (self.server.port, self.server.token)).encode("ascii"))
            self.assertIn(b" 413 ", raw.recv(100))

    def test_one_connection_serves_several_requests(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=10)
        self.addCleanup(connection.close)
        for _ in range(3):
            connection.request("POST", "/api/list_projects", b"{}", {
                "Authorization": "Bearer " + self.server.token,
                "Content-Type": "application/json"})
            self.assertEqual(connection.getresponse().read()[:1], b"{")
            self.assertIsNotNone(connection.sock)

    def test_the_page_is_served_and_nothing_around_it(self):
        status, page = self.ask("GET", "/", token=False)
        self.assertEqual(status, 200)
        self.assertIn(b"DemoCut", page)
        self.assertIn("default-src 'self'", self.headers["content-security-policy"])
        for path in ("/../server.py", "/%2e%2e/server.py", "/..%5cserver.py", "/.git/config",
                     "/c:/windows/win.ini", "//etc/passwd"):
            self.assertEqual(self.ask("GET", path)[0], 404, path)


class Files(_Case):
    @requires_ffmpeg
    def test_upload_as_the_body(self):
        project = self.project()
        image = Path(make_image(self.folder / "a.png")).read_bytes()
        status, data = self.ask("POST", "/api/projects/%s/upload?name=%s" % (
            project, "..%2F..%2FMon%20%C3%A9cran.png"), image)
        self.assertEqual(status, 200, data)
        self.assertEqual(jsonschema.problems(data, OPERATIONS["add_inputs"].output), [])
        added = data["added"][0]
        self.assertEqual(added["kind"], "image")
        self.assertTrue(added["file"].startswith("inputs/"))
        folder = self.app.store.root / project
        self.assertEqual((folder / added["file"]).read_bytes(), image)
        self.assertEqual(list(folder.glob("upload-*")), [])
        self.assertEqual(self.ask("GET", "/api/projects/%s/files/%s" % (project, added["file"])),
                         (200, image))
        self.assertIn("sandbox", self.headers["content-security-policy"])

    @requires_ffmpeg
    def test_upload_as_a_form_with_files_that_look_like_boundaries(self):
        project = self.project()
        clip = Path(make_clip(self.folder / "clip.mp4", 320, 180, 2.0)).read_bytes()
        text = ("# Box\r\n\r\n--%s_not\r\n--\r\nIt sorts.\r\n" % BOUNDARY).replace("_not", "")
        text = text.replace("--" + BOUNDARY, "-" + BOUNDARY)
        status, data = self.ask("POST", "/api/projects/%s/upload" % project, form(
            ("clip.mp4", clip), ("nothing.txt", b""), ("README.md", text.encode("utf-8")),
            ("tool.exe", b"MZ" + bytes(range(256)) * 40)),
            {"Content-Type": "multipart/form-data; boundary=" + BOUNDARY})
        self.assertEqual(status, 200, data)
        self.assertEqual([item["kind"] for item in data["added"]], ["video", "markdown"])
        self.assertEqual([item["what"] for item in data["failed"]], ["nothing.txt", "tool.exe"])
        kept = self.app.store.root / project / data["added"][0]["file"]
        self.assertEqual(kept.read_bytes(), clip)

    @requires_ffmpeg
    def test_upload_of_unknown_length(self):
        image = Path(make_image(self.folder / "b.png")).read_bytes()
        connection = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=30)
        self.addCleanup(connection.close)
        connection.request("POST", "/api/projects/%s/upload?name=b.png" % self.project(),
                           iter([image[:7], image[7:50000], image[50000:]] if len(image) > 50000
                                else [image[:7], image[7:]]),
                           {"Authorization": "Bearer " + self.server.token,
                            "Transfer-Encoding": "chunked"}, encode_chunked=True)
        response = connection.getresponse()
        self.assertEqual(response.status, 200)
        self.assertEqual(json.loads(response.read().decode())["added"][0]["bytes"], len(image))

    def test_an_upload_that_is_refused_leaves_nothing(self):
        project = self.project()
        folder = self.app.store.root / project
        before = sorted(path.name for path in folder.rglob("*"))
        for path, body, headers in (
                ("?name=a.exe", b"MZ\0\0", {}), ("?name=a.png", b"\x89PNG\r\n\x1a\nbroken", {}),
                ("", b"x", {}), ("?name=a.txt", b"", {}),
                ("", b"no boundary here", {"Content-Type": "multipart/form-data; boundary=x"}),
                ("", form()[:-6], {"Content-Type": "multipart/form-data; boundary=" + BOUNDARY})):
            status, data = self.ask("POST", "/api/projects/%s/upload%s" % (project, path),
                                    body, headers)
            self.assertEqual(status, 400, (path, data))
        self.assertEqual(sorted(path.name for path in folder.rglob("*")), before)

    def test_files_stay_inside_the_project(self):
        project = self.project()
        (self.app.store.root / "secret.txt").write_text("no", encoding="utf-8")
        for path in ("../secret.txt", "%2e%2e/secret.txt", "..%5Csecret.txt", "..%2fsecret.txt",
                     "/etc/passwd", "C:/x", "project.json", "a%00.png", "inputs", ""):
            status, _ = self.ask("GET", "/api/projects/%s/files/%s" % (project, path))
            self.assertIn(status, (400, 404), path)

    def test_a_link_out_of_the_project_is_not_followed(self):
        project = self.project()
        outside = self.folder / "outside.txt"
        outside.write_text("no", encoding="utf-8")
        inputs = self.app.store.root / project / "inputs"
        inputs.mkdir(exist_ok=True)
        try:
            (inputs / "link.txt").symlink_to(outside)
        except OSError:
            self.skipTest("links need a privilege here")
        self.assertEqual(self.ask("GET", "/api/projects/%s/files/inputs/link.txt" % project)[0],
                         404)

    def test_a_player_asks_for_parts(self):
        project = self.project()
        folder = self.app.store.root / project / "previews"
        folder.mkdir(exist_ok=True)
        (folder / "x.png").write_bytes(bytes(range(100)))
        path = "/api/projects/%s/files/previews/x.png" % project
        for asked, status, wanted in (("bytes=0-9", 206, range(10)), ("bytes=90-", 206,
                                      range(90, 100)), ("bytes=-5", 206, range(95, 100)),
                                      ("bytes=50-999", 206, range(50, 100)),
                                      ("bytes=200-", 200, range(100)), ("x", 200, range(100))):
            self.assertEqual(self.ask("GET", path, headers={"Range": asked}),
                             (status, bytes(wanted)), asked)
        self.ask("GET", path + "?download=1")
        self.assertIn("attachment", self.headers["content-disposition"])
        self.assertEqual(self.ask("HEAD", path), (200, b""))
        self.assertEqual(self.headers["content-length"], "100")


class Events(_Case):
    def _open(self, path):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=120)
        self.addCleanup(connection.close)
        # A browser's EventSource sends no header: the token goes in the address.
        connection.request("GET", path + "?token=" + self.server.token)
        response = connection.getresponse()
        self.assertEqual(response.status, 200)
        self.assertTrue(response.getheader("Content-Type").startswith("text/event-stream"))
        return events(response)

    @requires_ffmpeg
    def test_a_render_is_followed_to_its_end(self):
        project = self.project()
        make_clip(self.folder / "c.mp4", 640, 360, 4.0)
        self.do("add_inputs", project=project, paths=[str(self.folder / "c.mp4")])
        self.do("draft_plan", project=project, narration="none")
        job = self.do("render", project=project, engine="ffmpeg", voice_engine="none")["job"]
        seen = list(self._open("/api/jobs/%s/events" % job["job"]))
        self.assertEqual([name for name, _ in seen[:-1]], ["progress"] * (len(seen) - 1))
        self.assertEqual((seen[-1][0], seen[-1][1]["state"]), ("done", "done"))
        for _, data in seen:
            self.assertEqual(jsonschema.problems(data, contracts.WORK), [])
        shares = [data["progress"] for _, data in seen]
        self.assertEqual(shares, sorted(shares))

    def test_changes_are_announced(self):
        stream = self._open("/api/events")
        self.assertEqual(next(stream)[0], "ready")
        project = self.project()
        # The render of the test above may still be announcing its own project.
        told = next(one for one in stream if one[1]["project"] == project)
        self.assertEqual(told, ("project", {"project": project}))

    def test_an_unknown_render(self):
        self.assertEqual(self.ask("GET", "/api/jobs/nothing.r1/events")[0], 404)


class Description(_Case):
    def test_the_shipped_file_is_the_one_the_code_makes(self):
        shipped = openapi.SHIPPED.read_text(encoding="utf-8")
        self.assertEqual(shipped, openapi.shipped_text(),
                         "run `python -m democut openapi --write`")

    def test_it_is_served_with_the_address_of_this_server(self):
        status, served = self.ask("GET", "/openapi.json", token=False)
        self.assertEqual(status, 200)
        self.assertEqual(served["servers"], [{"url": self.server.url}])
        self.assertEqual(served["paths"], json.loads(openapi.shipped_text())["paths"])

    def test_it_holds_every_operation_and_no_dead_reference(self):
        document = openapi.document()
        for name in OPERATIONS:
            self.assertIn("post", document["paths"]["/api/" + name])
        found = []

        def walk(value):
            if isinstance(value, dict):
                if isinstance(value.get("$ref"), str) and value["$ref"].startswith("#/comp"):
                    found.append(value["$ref"])
                for item in value.values():
                    walk(item)
            elif isinstance(value, list):
                for item in value:
                    walk(item)

        walk(document)
        self.assertGreater(len(found), 50)
        for reference in set(found):
            _, _, kind, name = reference.split("/")
            self.assertIn(name, document["components"][kind])

    def test_every_path_it_names_exists(self):
        for path, methods in openapi.document()["paths"].items():
            for method in methods:
                real = path.replace("{project}", "none").replace("{file}", "a.png").replace(
                    "{job}", "none.r1")
                status = self.ask(method.upper(), real, token=False)[0]
                self.assertEqual(status, 200 if path == "/api/health" else 401, path)


class BodyFraming(unittest.TestCase):
    def test_chunk_size_is_checked_before_reading_payload(self):
        body = server._Body(io.BytesIO(b"1000\r\n"), {"Transfer-Encoding": "chunked"}, 16)
        with self.assertRaises(server.Refused) as caught:
            body.read(1)
        self.assertEqual(caught.exception.code, "too_large")

    def test_chunk_delimiters_and_trailers_must_be_complete(self):
        for data in (b"1\r\naXX0\r\n\r\n", b"0\r\n", b"0\r\nX: " + b"a" * 9000):
            with self.assertRaises(server.Refused):
                server._Body(io.BytesIO(data), {"Transfer-Encoding": "chunked"}, 16).all()


if __name__ == "__main__":
    unittest.main()
