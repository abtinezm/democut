"""A Buffer on this computer, as strict as its public documentation. No test reaches the real one."""

from __future__ import annotations

import base64
import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from democut import buffer

KEY = "buf_test_0123456789abcdef"
FIELDS = {"channelId", "text", "schedulingType", "mode", "saveToDraft", "dueAt", "metadata",
          "assets"}
CHANNELS = (("t1", "tiktok", "business", "@box"), ("i1", "instagram", "business", "box.app"),
            ("y1", "youtube", "channel", "Box"), ("x1", "twitter", "profile", "@box_x"))


class FakeBuffer(object):
    def __init__(self):
        self.key, self.posts, self.assets, self.seen = KEY, {}, {}, []
        self.channels = [dict(id=i, service=s, type=t, name=n, displayName=n, isDisconnected=False,
                              isLocked=False, hasActiveMemberDevice=True)
                         for i, s, t, n in CHANNELS]
        self.next = []          # what goes wrong, one per createPost: lose, drop, refuse, 500, 429
        self.hidden = False     # the list of posts lags behind
        self.processing = 0
        self.post_page_info = True
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                outer.answer(self)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d" % self.server.server_port

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def plugged(self):
        return mock.patch.multiple(buffer, API=self.url, UPLOADS=self.url + "/uploads")

    # -- answers ---------------------------------------------------------------------------
    def answer(self, request):
        body = request.rfile.read(int(request.headers.get("Content-Length") or 0))
        if request.headers.get("Authorization") != "Bearer " + self.key:
            return self.say(request, 401, {"error": "Unauthorized"})
        if request.path == "/uploads":
            return self.upload(request, body)
        asked = json.loads(body.decode("utf-8"))
        query, variables = asked["query"], asked["variables"]
        name = "createPost" if "createPost" in query else next(
            word for word in ("channels(", "assets(", "posts(", "account") if word in query)
        self.seen.append(name)
        if name == "createPost":
            return self.create(request, variables["input"])
        self.say(request, 200, {"data": {
            "account": lambda: {"account": {"organizations": [{"id": "org"}]}},
            "channels(": lambda: {"channels": self.channels},
            "assets(": lambda: {"assets": {"edges": [{"node": self.progress(item)}
                                                     for item in variables["ids"]]}},
            "posts(": lambda: {"posts": self.list_posts(variables)}}[name]()})

    def list_posts(self, variables):
        found = [] if self.hidden else [post for post in self.posts.values() if post["channelId"]
                                       in variables["input"]["filter"]["channelIds"]]
        start = int(variables.get("after") or 0)
        end = start + 50
        result = {"edges": [{"node": post} for post in found[start:end]]}
        if self.post_page_info:
            result["pageInfo"] = {"hasNextPage": end < len(found), "endCursor": str(end)}
        return result

    def progress(self, asset):
        self.processing -= 1
        return {"id": asset, "status": "processing" if self.processing > 0 else "ready"}

    def upload(self, request, body):
        self.seen.append("upload")
        given = dict(pair.split(" ") for pair in request.headers["Upload-Metadata"].split(","))
        said = {key: base64.b64decode(value).decode("utf-8") for key, value in given.items()}
        if (request.headers["Tus-Resumable"], int(request.headers["Upload-Length"]),
                request.headers["Content-Type"], said["organizationId"]) != (
                "1.0.0", len(body), "application/offset+octet-stream", "org") \
                or not said["filename"].endswith(".mp4") or body[4:8] != b"ftyp":
            return self.say(request, 422, {"error": "This is not a file Buffer can read"})
        name = "a%d" % (len(self.assets) + 1)
        self.assets[name] = hashlib.sha256(body).hexdigest()
        self.say(request, 201, {"id": name, "type": "video", "mimeType": "video/mp4",
                                "status": "processing" if self.processing else "ready"})

    def create(self, request, given):
        wrong = self.next.pop(0) if self.next else ""
        if wrong == "http-secret":
            return self.say(request, 400, {"message": "Rejected key " + self.key})
        if wrong == "graphql-secret":
            return self.say(request, 200, {"errors": [{"message": "Rejected key " + self.key,
                            "extensions": {"code": "INVALID_INPUT"}}]})
        if wrong == "mutation-secret":
            return self.say(request, 200, {"data": {"createPost": {
                "__typename": "InvalidInputError", "message": "Rejected key " + self.key}}})
        if wrong == "drop":
            return request.connection.close()
        if wrong in ("500", "429"):
            return self.say(request, int(wrong), {}, {"Retry-After": "30"})
        problem = "The channel is full" if wrong == "refuse" else self.problem(given)
        if problem:
            return self.say(request, 200, {"data": {"createPost": {
                "__typename": "InvalidInputError", "message": problem}}})
        name = "p%d" % (len(self.posts) + 1)
        self.posts[name] = dict(given, id=name, dueAt=given.get("dueAt"),
                                status="draft" if given["saveToDraft"] else "scheduled")
        if wrong == "lose":
            return request.connection.close()
        self.say(request, 200, {"data": {"createPost": {
            "__typename": "PostActionSuccess", "post": {"id": name}}}})

    def problem(self, given):
        if set(given) - FIELDS:
            return "unknown field"
        if given["assets"][0]["video"]["id"] not in self.assets:
            return "no such asset"
        channel = next(item for item in self.channels if item["id"] == given["channelId"])
        if channel["type"] == "profile" and given["schedulingType"] != "notification":
            return "Instagram personal profile channels require notification scheduling"
        return "" if list(given["metadata"]) == [channel["service"]] else "wrong metadata"

    def say(self, request, code, data, headers=None):
        body = json.dumps(data).encode("utf-8")
        request.send_response(code)
        for name, value in dict({"Content-Length": str(len(body)),
                                 "Content-Type": "application/json"}, **(headers or {})).items():
            request.send_header(name, value)
        request.end_headers()
        request.wfile.write(body)
