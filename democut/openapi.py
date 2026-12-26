"""The local API described for automation tools: n8n, Make, Postman, a script.

It is generated from the table of operations, the one the server obeys, and a
copy is shipped as ``docs/openapi.json`` for whoever imports a file. A test
fails when the two differ; ``python -m democut openapi --write`` settles it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

from democut import __version__, contracts, studio_api
from democut.operations import OPERATIONS

SHIPPED = Path(__file__).resolve().parent.parent / "docs" / "openapi.json"
BASE = "http://127.0.0.1:4777"

_SHARED = {"Input": contracts.INPUT, "Note": contracts.NOTE, "Look": contracts.LOOK,
           "Style": contracts.STYLE, "Revision": contracts.REVISION, "Job": contracts.WORK,
           "Output": contracts.OUTPUT, "Project": contracts.VIEW, "Plan": contracts.PLAN,
           "Pictures": contracts.PICTURES, "Qa": contracts.QA}

_INTRO = """\
DemoCut turns a real product demo into a postable vertical video, on this computer.

Start it with `python -m democut serve`. It answers on 127.0.0.1 only, and private API requests need \
the token it prints, as `Authorization: Bearer <token>`.

The operations are the tools of the MCP server, with the same names, arguments and results: \
create_project, add_inputs, draft_plan or set_plan, render, then job_status or the job's events, \
then get_outputs. No operation calls a paid service, and nothing is published."""

_ERRORS = {
    "400": "The request is not valid. `problems` lists everything that is wrong with it.",
    "401": "The token is missing or wrong.",
    "403": "The request comes from another site, or is not addressed to this computer.",
    "404": "No such project, input, plan or render.",
    "409": "Something is under way that must end first.",
    "413": "Too large.",
    "500": "It failed. The message says why.",
    "503": "This computer lacks something, such as FFmpeg.",
}


def _named(schema: Any, inside: Optional[str] = None) -> Any:
    """The schema with every shared part replaced by its name."""
    if isinstance(schema, dict):
        for name, shared in _SHARED.items():
            if schema is shared and name != inside:
                return {"$ref": "#/components/schemas/" + name}
        return {key: _named(value) for key, value in schema.items()}
    if isinstance(schema, (list, tuple)):
        return [_named(item) for item in schema]
    return schema


def _answers(description: str, content: Dict[str, Any], *errors: str) -> Dict[str, Any]:
    found = {"200": {"description": description, "content": content}}   # type: Dict[str, Any]
    for status in errors:
        found[status] = {"$ref": "#/components/responses/E" + status}
    return found


def _json(schema: Any) -> Dict[str, Any]:
    return {"application/json": {"schema": schema}}


def _path(name: str, description: str, **schema) -> Dict[str, Any]:
    return {"name": name, "in": "path", "required": True, "description": description,
            "schema": dict({"type": "string"}, **schema)}


_BYTES = {"type": "string", "format": "binary"}
_EVENTS = {"text/event-stream": {"schema": {"type": "string"}}}


def _others() -> Dict[str, Any]:
    """What is not an operation: files in, files out, and events."""
    project = _path("project", contracts.PROJECT["description"],
                    pattern=contracts.PROJECT["pattern"])
    return {
        "/api/projects/{project}/upload": {"post": {
            "operationId": "upload", "tags": ["files"], "summary": "Upload inputs",
            "description": "Send one file as the body with `?name=`, or a form with several. The "
                           "kind is found in the content. The result is that of add_inputs.",
            "parameters": [project, {
                "name": "name", "in": "query", "schema": {"type": "string"},
                "description": "The file's name, when the body is the file itself."}],
            "requestBody": {"required": True, "content": {
                "application/octet-stream": {"schema": _BYTES},
                "multipart/form-data": {"schema": {
                    "type": "object", "properties": {"file": {"type": "array", "items": _BYTES}}}},
            }},
            "responses": _answers("What was added", _json(_named(
                OPERATIONS["add_inputs"].output)), "400", "401", "403", "404", "413")}},
        "/api/projects/{project}/files/{file}": {"get": {
            "operationId": "get_file", "tags": ["files"], "summary": "Read a project's file",
            "description": "A video, a cover, a picture named by an answer. Ranges are supported. "
                           "`file` is a path: its slashes stay as they are.",
            "parameters": [project, _path("file", "Path inside the project."), {
                "name": "download", "in": "query", "schema": {"type": "string"},
                "description": "Present: answer with a file to save."}],
            "responses": dict(_answers("The file", {"*/*": {"schema": _BYTES}},
                                       "401", "403", "404"),
                              **{"206": {"description": "The part that was asked for"}})}},
        "/api/jobs/{job}/events": {"get": {
            "operationId": "job_events", "tags": ["events"], "summary": "Follow a render",
            "description": "Server-sent events: `progress` at each change, then `done`. The data "
                           "of both is a Job.",
            "parameters": [_path("job", contracts.JOB["description"],
                                 pattern=contracts.JOB["pattern"])],
            "responses": _answers("The events", _EVENTS, "401", "403", "404")}},
        "/api/events": {"get": {
            "operationId": "events", "tags": ["events"], "summary": "Follow the projects",
            "description": "Server-sent events: `project`, with {\"project\": id}, each time one "
                           "changes through this server.",
            "responses": _answers("The events", _EVENTS, "401", "403")}},
        "/api/health": {"get": {
            "operationId": "health", "tags": ["server"], "summary": "Is it running?",
            "security": [],
            "responses": _answers("It is", _json({
                "type": "object", "required": ["name", "version"], "properties": {
                    "name": {"const": "democut"}, "version": {"type": "string"}}}))}},
    }


def document(base: str = BASE) -> Dict[str, Any]:
    paths = {}      # type: Dict[str, Any]
    for name, op in sorted(OPERATIONS.items()):
        paths["/api/" + name] = {"post": {
            "operationId": name, "tags": ["operations"], "summary": op.title,
            "description": op.description, "x-read-only": op.reads,
            "x-destructive": op.destroys,
            "requestBody": {"required": bool(op.input["required"]),
                            "content": _json(_named(op.input))},
            "responses": _answers("Done", _json(_named(op.output)), "400", "401", "403", "404",
                                  "409", "500", "503")}}
    paths.update(_others())
    for name, route in studio_api.ROUTES.items():
        paths["/api/studio/" + name] = {"post": {
            "operationId": "studio_" + name, "tags": ["studio"],
            "summary": (route.run.__doc__ or name).strip(),
            "description": "Studio internal endpoint; its response may change with the UI.",
            "requestBody": {"required": bool(route.input["required"]),
                            "content": _json(_named(route.input))},
            "responses": _answers("Done", _json({"type": "object"}),
                                  "400", "401", "403", "404", "409", "500", "503")}}
    upload = paths["/api/projects/{project}/upload"]
    upload["put"] = dict(upload["post"], operationId="upload_put")
    for path in ("/api/health", "/api/projects/{project}/files/{file}"):
        get = paths[path]["get"]
        paths[path]["head"] = dict(get, operationId=get["operationId"] + "_head",
                                  responses={code: {key: value for key, value in response.items()
                                                    if key != "content"}
                                             for code, response in get["responses"].items()})
    return {
        "openapi": "3.1.0",
        "info": {"title": "DemoCut", "version": __version__, "description": _INTRO},
        "servers": [{"url": base}],
        "security": [{"token": []}],
        "tags": [{"name": "operations", "description": "What the MCP tools do, over HTTP."},
                 {"name": "files"}, {"name": "events"}, {"name": "server"},
                 {"name": "studio"}],
        "paths": paths,
        "components": {
            "securitySchemes": {"token": {"type": "http", "scheme": "bearer"}},
            "schemas": dict({name: _named(shared, name) for name, shared in _SHARED.items()},
                            Error={
                "type": "object", "required": ["error"], "properties": {"error": {
                    "type": "object", "required": ["code", "message", "problems"],
                    "properties": {"code": {"type": "string"}, "message": {"type": "string"},
                                   "problems": {"type": "array",
                                                "items": {"type": "string"}}}}}}),
            "responses": {"E" + status: {
                "description": text,
                "content": _json({"$ref": "#/components/schemas/Error"})}
                for status, text in _ERRORS.items()},
        },
    }


def shipped_text() -> str:
    return json.dumps(document(), indent=2, ensure_ascii=False) + "\n"
