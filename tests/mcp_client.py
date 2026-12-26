"""A small MCP client, over stdio or HTTP, that trusts nothing it receives."""

from __future__ import annotations

import http.client
import json
import os
import queue
import subprocess
import sys
import threading
import time

from democut import jsonschema

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATIENCE = 240.0
MODERN = "2026-07-28"
_KEY = "io.modelcontextprotocol/"


class ServerError(Exception):
    def __init__(self, error, status=None):
        super().__init__(error["message"])
        self.code = error["code"]
        self.data = error.get("data")
        self.status = status


class Client(object):
    """What both transports share. ``version`` None is the one of ``_meta``."""

    def __init__(self, sampler=None):
        self.version = None
        self.sampler = sampler
        self.told = []              # every notification, in order
        self.schemas = {}
        self._count = 0

    def meta(self, **more):
        return dict({_KEY + "protocolVersion": MODERN,
                     _KEY + "clientInfo": {"name": "tests", "version": "1"},
                     _KEY + "clientCapabilities": {"sampling": {}} if self.sampler else {}},
                    **more)

    def open(self, version="2025-06-18"):
        result = self.request("initialize", {
            "protocolVersion": version, "clientInfo": {"name": "tests", "version": "1"},
            "capabilities": {"sampling": {}} if self.sampler else {}})
        self.version = result["protocolVersion"]
        self.notify("notifications/initialized")
        return result

    def request(self, method, params=None, **options):
        self._count += 1
        message = {"jsonrpc": "2.0", "id": self._count, "method": method,
                   "params": dict(params or {})}
        if self.version is None and method != "initialize":
            message["params"]["_meta"] = self.meta(**message["params"].get("_meta", {}))
        answer, status = self.exchange(message, **options)
        assert answer["jsonrpc"] == "2.0" and answer["id"] == message["id"], answer
        if "error" in answer:
            raise ServerError(answer["error"], status)
        return answer["result"]

    def heard(self, message):
        """Something that is not the answer: a notification, or a question for us."""
        if "id" not in message:
            self.told.append(message)
            return
        assert message["method"] == "sampling/createMessage", message
        self.post({"jsonrpc": "2.0", "id": message["id"], "result": {
            "role": "assistant", "model": "tests", "content": {
                "type": "text", "text": self.sampler(message["params"])}}})

    def notify(self, method, params=None):
        self.post({"jsonrpc": "2.0", "method": method, "params": params or {}})

    def tools(self):
        found = self.request("tools/list")["tools"]
        self.schemas = {item["name"]: item.get("outputSchema") for item in found}
        return found

    def raw_call(self, name, given, meta=None):
        params = {"name": name, "arguments": given}
        if meta:
            params["_meta"] = meta
        return self.request("tools/call", params)

    def call(self, name, /, **given):
        """The structured result, after checking it against the tool's own schema."""
        if not self.schemas:
            self.tools()
        result = self.raw_call(name, given)
        assert not result["isError"], result["content"]
        data = result["structuredContent"]
        wrong = jsonschema.problems(data, self.schemas[name])
        assert not wrong, (name, wrong)
        assert json.loads(result["content"][0]["text"]) == data
        self.pictures = [item for item in result["content"] if item["type"] == "image"]
        return data

    def progress(self, token):
        return [item["params"] for item in self.told
                if item["method"] == "notifications/progress"
                and item["params"]["progressToken"] == token]


class StdioClient(Client):
    def __init__(self, projects, sampler=None, command=None, env=None):
        super().__init__(sampler)
        self.process = subprocess.Popen(
            command or [sys.executable, "-m", "democut", "mcp"], cwd=ROOT, shell=False,
            env=dict(os.environ, DEMOCUT_PROJECTS=str(projects), **(env or {})),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.lines = queue.Queue()
        self.errors = []
        self._threads = [threading.Thread(target=self._read, daemon=True),
                         threading.Thread(target=self._complain, daemon=True)]
        for thread in self._threads:
            thread.start()

    def _read(self):
        for line in self.process.stdout:
            self.lines.put(json.loads(line.decode("utf-8")))    # nothing but messages
        self.lines.put(None)

    def _complain(self):
        for line in self.process.stderr:
            self.errors.append(line.decode("utf-8", "replace"))

    def post(self, message):
        self.write(json.dumps(message, ensure_ascii=False).encode("utf-8"))

    def write(self, line):
        self.process.stdin.write(line + b"\n")
        self.process.stdin.flush()

    def next(self, patience=PATIENCE):
        message = self.lines.get(timeout=patience)
        assert message is not None, "the server left: " + "".join(self.errors)[-2000:]
        return message

    def exchange(self, message):
        self.post(message)
        return self.wait(message["id"]), None

    def wait(self, identifier):
        while True:
            seen = self.next()
            if seen.get("id") == identifier and "method" not in seen:
                return seen
            self.heard(seen)

    def close(self):
        """What a client does: close stdin, and the server ends by itself."""
        self.process.stdin.close()
        code = self.process.wait(30)
        for thread in self._threads:
            thread.join(5)
        self.process.stdout.close()
        self.process.stderr.close()
        return code


class HttpClient(Client):
    def __init__(self, port, token, sampler=None):
        super().__init__(sampler)
        self.port = port
        self.headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json",
                        "Accept": "application/json, text/event-stream"}
        self.session = None
        self.streamed = False

    def _send(self, message, headers=None, method="POST"):
        sent = dict(self.headers)
        params = message.get("params", {}) if isinstance(message, dict) else {}
        if self.version:
            sent["MCP-Protocol-Version"] = self.version
        elif _KEY + "protocolVersion" in (params.get("_meta") or {}):
            sent["MCP-Protocol-Version"] = params["_meta"][_KEY + "protocolVersion"]
            sent["Mcp-Method"] = message["method"]
            if "name" in params or "uri" in params:
                sent["Mcp-Name"] = params.get("name", params.get("uri"))
        if self.session:
            sent["Mcp-Session-Id"] = self.session
        sent.update(headers or {})
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=PATIENCE)
        body = json.dumps(message).encode("utf-8") if method == "POST" else None
        connection.request(method, "/mcp", body,
                           {name: value for name, value in sent.items() if value is not None})
        return connection, connection.getresponse()

    def post(self, message):
        connection, response = self._send(message)
        body = response.read()
        connection.close()
        assert response.status == 202 and not body, (response.status, body)

    def exchange(self, message, headers=None):
        connection, response = self._send(message, headers)
        try:
            self.session = response.getheader("Mcp-Session-Id") or self.session
            self.streamed = response.getheader("Content-Type", "").startswith("text/event-stream")
            if not self.streamed:
                return json.loads(response.read().decode("utf-8")), response.status
            for event, seen in events(response):
                if "method" not in seen:
                    return seen, response.status
                self.heard(seen)
            raise AssertionError("the stream ended without an answer")
        finally:
            connection.close()


def events(response):
    """``(name, data)`` for each server-sent event."""
    name, data = "message", []
    while True:
        line = response.readline().decode("utf-8")
        if not line:
            return
        line = line.rstrip("\n")
        if line.startswith("event: "):
            name = line[7:]
        elif line.startswith("data: "):
            data.append(line[6:])
        elif not line and data:
            yield name, json.loads("\n".join(data))
            name, data = "message", []


def until(check, patience=30.0):
    limit = time.monotonic() + patience
    while time.monotonic() < limit:
        found = check()
        if found:
            return found
        time.sleep(0.05)
    raise AssertionError("it did not happen in %d seconds" % patience)
