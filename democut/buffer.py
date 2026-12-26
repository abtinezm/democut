"""The user's own Buffer account: a finished video put there as a draft or a reminder.

Off until somebody gives a key, made in Buffer's own settings. It comes from
``BUFFER_API_KEY`` or from the system's key store (:mod:`democut.keychain`), and is
never written, logged or put in an answer. Two addresses are talked to, nothing else.

Nothing here publishes. A draft waits in Buffer; a reminder rings on the user's
phone, where they post by hand. The two other ways Buffer has, publishing by itself
at a time and publishing now, are not written in this file.
"""

from __future__ import annotations

import base64
import http.client
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from democut import activity, keychain, redact, web_assets

API = "https://api.buffer.com"
UPLOADS = "https://uploads.buffer.com/uploads"
KEY_PAGE = "https://publish.buffer.com/settings/api"
HOME = "https://publish.buffer.com"
KEY_ENV = "BUFFER_API_KEY"
ITEM = "democut-buffer"
SERVICES = {"tiktok": "tiktok", "reels": "instagram", "shorts": "youtube"}
DRAFT, REMINDER = "draft", "reminder"
MODES = (DRAFT, REMINDER)
TIMEOUT, UPLOAD_TIMEOUT = 40, 600
MAX_FILE = 100 * 1024 * 1024    # in one request; a render weighs about 20 MB
CHUNK = 256 * 1024
READY_WITHIN = 60               # seconds a stored video may take to be ready
MAX_POST_PAGES = 20             # an incomplete search must never permit a duplicate send
YOUTUBE_CATEGORY = "28"         # Science & Technology


class BufferProblem(RuntimeError):
    """What Buffer refused, or why it was not asked. Nothing was created."""


class Unsure(BufferProblem):
    """The request left and no answer came back: the post may be there."""


# --------------------------------------------------------------------------
# The key
# --------------------------------------------------------------------------

def key() -> Optional[str]:
    return os.environ.get(KEY_ENV, "").strip() or keychain.read(ITEM)


def key_place() -> str:
    """Where the key is: ``env``, ``store``, or empty without one."""
    if os.environ.get(KEY_ENV, "").strip():
        return "env"
    return "store" if keychain.read(ITEM) else ""


# --------------------------------------------------------------------------
# Talking to it
# --------------------------------------------------------------------------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """The key belongs to Buffer, never to wherever a redirect points."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _open(request, timeout):
    """The one place that touches the network. Tests replace it."""
    return urllib.request.build_opener(_NoRedirect()).open(request, timeout=timeout)


_CODES = {
    "UNAUTHORIZED": "Buffer does not know this key: make a new one in its settings",
    "FORBIDDEN": "this Buffer key may not do that: make a new one with every access",
}


def _message(value: Any, secret: str, limit: int = 200) -> str:
    """An upstream error may echo the credential; scrub it before truncating or storing it."""
    return redact.secrets(str(value).replace(secret, redact.REDACTED) if secret else str(value))[:limit]


def _refusal(code: int, headers) -> str:
    if code == 401:
        return _CODES["UNAUTHORIZED"]
    if code == 403:
        return _CODES["FORBIDDEN"]
    if code == 429:
        wait = str((headers or {}).get("Retry-After") or "")
        return "Buffer asks to wait%s: too many requests" % (
            " %s seconds" % wait if wait.isdigit() else "")
    # HTTP bodies can truncate an echoed credential. Only the status is safe to show.
    return "Buffer answered %d" % code


def _ask(request, timeout: float) -> Any:
    try:
        with _open(request, timeout) as answer:
            read = json.loads(answer.read(4 << 20).decode("utf-8"))
    except urllib.error.HTTPError as error:
        with error:
            text = _refusal(error.code, error.headers)
        raise (Unsure if error.code >= 500 else BufferProblem)(text) from None
    except (OSError, ValueError, http.client.HTTPException):
        # The reason may quote the request, and the request carries the key.
        raise Unsure("Buffer did not answer: check the connection") from None
    if not isinstance(read, dict):
        raise Unsure("Buffer did not answer as expected")
    return read


class Account(object):
    """One key and what it opens."""

    def __init__(self, given: Optional[str] = None) -> None:
        if web_assets.offline():
            raise BufferProblem("Buffer needs the network: drop --offline or DEMOCUT_OFFLINE")
        self._key = given or key()
        if not self._key:
            raise BufferProblem("no Buffer key yet: the user gives it in the Studio")

    def __repr__(self) -> str:
        return "<Buffer account>"

    def _graphql(self, query: str, variables: Dict[str, Any]) -> Dict[str, Any]:
        read = _ask(urllib.request.Request(
            API, json.dumps({"query": query, "variables": variables}).encode("utf-8"),
            {"Authorization": "Bearer " + self._key, "Content-Type": "application/json",
             "User-Agent": "DemoCut"}), TIMEOUT)
        errors = read.get("errors")
        if errors:
            first = errors[0] if isinstance(errors, list) and isinstance(errors[0], dict) else {}
            code = (first.get("extensions") or {}).get("code")
            if code == "RATE_LIMIT_EXCEEDED":
                raise BufferProblem(_refusal(429, None))
            raise (Unsure if code in (None, "UNEXPECTED") else BufferProblem)(
                _CODES.get(code) or "Buffer answered: %s" % _message(first.get("message"), self._key))
        if not isinstance(read.get("data"), dict):
            raise Unsure("Buffer did not answer as expected")
        return read["data"]

    def channels(self) -> List[Dict[str, Any]]:
        """The TikTok, Instagram and YouTube accounts connected there."""
        account = self._graphql("query { account { organizations { id } } }", {})["account"]
        found = []
        for organization in account["organizations"]:
            for channel in self._graphql(_CHANNELS, {"of": organization["id"]})["channels"]:
                if channel["service"] in SERVICES.values():
                    found.append({
                        "id": channel["id"], "organization": organization["id"],
                        "service": channel["service"], "type": channel.get("type") or "",
                        "name": channel.get("displayName") or channel.get("name") or "",
                        "closed": bool(channel.get("isDisconnected") or channel.get("isLocked")),
                        "phone": bool(channel.get("hasActiveMemberDevice"))})
        return found

    def upload(self, video: Path, organization: str, name: str) -> str:
        """Store the video there and return its id. Nobody sees it until a post uses it."""
        size = video.stat().st_size
        if size > MAX_FILE:
            raise BufferProblem("the video weighs %d MB and Buffer takes %d in one go"
                                % (size >> 20, MAX_FILE >> 20))
        with video.open("rb") as file:
            asset = _ask(urllib.request.Request(UPLOADS, _Reader(file, size), {
                "Authorization": "Bearer " + self._key, "Tus-Resumable": "1.0.0",
                "Content-Type": "application/offset+octet-stream", "Content-Length": str(size),
                "Upload-Length": str(size), "User-Agent": "DemoCut",
                "Upload-Metadata": "filename %s,organizationId %s" % (
                    _b64(name), _b64(organization))}, method="POST"), UPLOAD_TIMEOUT)
        if not asset.get("id"):
            raise BufferProblem("Buffer did not keep the video")
        self._wait(asset, organization)
        return asset["id"]

    def _wait(self, asset: Dict[str, Any], organization: str) -> None:
        pause, waited, status = 5, 0, asset.get("status")
        while status == "processing" and waited < READY_WITHIN:
            time.sleep(pause)
            waited, pause = waited + pause, pause * 2
            edges = self._graphql(_ASSETS, {"of": organization, "ids": [asset["id"]]}
                                  )["assets"]["edges"]
            status = edges[0]["node"]["status"] if edges else "failed"
        if status != "ready":
            raise BufferProblem("Buffer could not read the video")

    def create(self, post: Dict[str, Any]) -> Dict[str, Any]:
        """Make the draft or the reminder. Raises :class:`Unsure` when nobody can tell."""
        _only_waits(post)
        made = self._graphql(_CREATE, {"input": post}).get("createPost") or {}
        if made.get("post"):
            return made["post"]
        if made.get("__typename") in (None, "UnexpectedError", "RestProxyError"):
            raise Unsure("Buffer answered: %s" % _message(made.get("message"), self._key, 300))
        raise BufferProblem("Buffer refused: %s" % _message(made.get("message"), self._key, 300))

    def find(self, organization: str, channel: str, text: str, since: str,
             exclude: Sequence[str] = ()
             ) -> Optional[Dict[str, Any]]:
        """The post with that text made on that channel since then, if there is one."""
        variables = {"input": {
            "organizationId": organization,
            "filter": {"channelIds": [channel], "createdAt": {"start": since}}}, "after": None}
        cursors = set()
        for _ in range(MAX_POST_PAGES):
            page = self._graphql(_POSTS, variables).get("posts") or {}
            for edge in page.get("edges", []):
                node = edge["node"]
                if node["id"] not in exclude and _bare(node.get("text")) == _bare(text):
                    return node
            info = page.get("pageInfo") or {}
            if info.get("hasNextPage") is False:
                return None
            cursor = info.get("endCursor")
            if info.get("hasNextPage") is not True or not cursor or cursor in cursors:
                break
            cursors.add(cursor)
            variables["after"] = cursor
        raise Unsure("Buffer's post list is incomplete: check again before sending another copy")


def _only_waits(post: Dict[str, Any]) -> None:
    """The last gate: whatever was asked for, a post that publishes by itself never leaves."""
    if post.get("saveToDraft") is True and "dueAt" not in post:
        return
    if post.get("schedulingType") == "notification" and post.get("mode") == "customScheduled" \
            and post.get("dueAt"):
        return
    raise BufferProblem("DemoCut only sends drafts and reminders to Buffer")


def _bare(text: Optional[str]) -> str:
    return " ".join((text or "").split())


def _b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


class _Reader(object):
    """A file that tells how far it was read, and stops when the user does."""

    def __init__(self, file, size: int) -> None:
        self.file, self.size, self.sent, self.told = file, max(1, size), 0, 0.0

    def read(self, count: int = -1) -> bytes:
        data = self.file.read(CHUNK if count < 0 else min(count, CHUNK))
        self.sent += len(data)
        share = self.sent / self.size
        if share - self.told >= 0.01:
            self.told = share
            if activity.current():
                activity.current().check()
            activity.within(share, "sending the video to Buffer")
        return data


_CHANNELS = """query Channels($of: OrganizationId!) { channels(input: {organizationId: $of}) {
  id name displayName service type isDisconnected isLocked hasActiveMemberDevice } }"""
_ASSETS = """query Assets($of: OrganizationId!, $ids: [AssetId!]!) {
  assets(input: {organizationId: $of, ids: $ids}) { edges { node { id status } } } }"""
_POSTS = """query Posts($input: PostsInput!, $after: String) {
  posts(first: 50, after: $after, input: $input) {
  edges { node { id text status dueAt } } pageInfo { hasNextPage endCursor } } }"""
_CREATE = """mutation CreatePost($input: CreatePostInput!) { createPost(input: $input) {
  __typename
  ... on PostActionSuccess { post { id status dueAt } }
  ... on MutationError { message } } }"""


# --------------------------------------------------------------------------
# What a post is made of
# --------------------------------------------------------------------------

def only_reminds(channel: Dict[str, Any]) -> bool:
    """Instagram lets nobody post on a personal profile but its owner."""
    return channel["service"] == "instagram" and channel["type"] == "profile"


def post(platform: str, channel: Dict[str, Any], words: Dict[str, str], mode: str,
         due: Optional[str], labels: List[str]) -> Dict[str, Any]:
    """Buffer's CreatePostInput, all but the video."""
    reminds = mode == REMINDER or only_reminds(channel)
    built = {"channelId": channel["id"], "text": words["text"],
             "schedulingType": "notification" if reminds else "automatic",
             "mode": "customScheduled" if mode == REMINDER else "addToQueue",
             "saveToDraft": mode != REMINDER}   # type: Dict[str, Any]
    if mode == REMINDER:
        built["dueAt"] = due
    ai = "ai" in labels
    if platform == "tiktok":
        details = {"isAiGenerated": ai}         # type: Dict[str, Any]
        if "brand" in labels:
            details["isBrandOrganic"] = True
        if "paid" in labels:
            details["isBrandedContent"] = True
        built["metadata"] = {"tiktok": details}
    elif platform == "reels":
        built["metadata"] = {"instagram": {"type": "reel", "shouldShareToFeed": True,
                                           "isAiGenerated": ai}}
    else:
        # Private: whoever sends it out of Buffer opens it to everybody.
        built["metadata"] = {"youtube": {
            "title": words["title"], "categoryId": YOUTUBE_CATEGORY, "type": "short",
            "privacy": "private", "isAiGenerated": ai}}
    return built
