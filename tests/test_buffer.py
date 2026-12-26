"""Buffer: nothing leaves without a yes given in the Studio, nothing leaves twice."""

from __future__ import annotations

import ctypes
import datetime
import json
import threading
import traceback
import unittest
from pathlib import Path
from unittest import mock

from democut import buffer, buffer_ops, keychain, studio_api
from democut.operations import OPERATIONS
from tests.buffer_server import KEY, FakeBuffer
from tests.helpers import EnvironmentCase, requires_ffmpeg
from tests.test_clients import finished
from tests.test_studio import _Studio

NEUTRAL = {"signature": "neutral"}


def soon(hours=24):
    return (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=hours)
            ).strftime("%Y-%m-%dT%H:%M+00:00")


class TheGate(unittest.TestCase):
    def test_a_post_that_publishes_by_itself_never_leaves(self):
        for given in ({"mode": "shareNow", "schedulingType": "automatic"},
                      {"mode": "customScheduled", "schedulingType": "automatic", "dueAt": "x"},
                      {"mode": "addToQueue", "schedulingType": "notification"},
                      {"mode": "addToQueue", "schedulingType": "automatic", "saveToDraft": False},
                      {"saveToDraft": True, "dueAt": "x"}, {}):
            with self.assertRaises(buffer.BufferProblem):
                buffer._only_waits(given)

    def test_every_post_it_can_build_waits_for_somebody(self):
        for platform, service in buffer.SERVICES.items():
            for kind in ("business", "profile"):
                for mode in buffer.MODES:
                    built = buffer.post(platform, {"id": "c", "service": service, "type": kind},
                                        {"title": "T", "text": "x"}, mode, "2027-01-08T17:30:00Z",
                                        ["ai", "paid"])
                    buffer._only_waits(built)
                    details = built["metadata"][service]
                    self.assertTrue(details["isAiGenerated"])
                    self.assertEqual(details.get("privacy", "private"), "private")

    def test_no_word_of_it_reaches_an_ai_but_the_two_operations(self):
        self.assertNotIn("confirm_send", OPERATIONS)
        self.assertIn("confirm_send", studio_api.ROUTES)
        self.assertTrue(OPERATIONS["prepare_post"].reads)
        for name in OPERATIONS:
            self.assertNotIn("key", OPERATIONS[name].input["properties"], name)

    def test_the_key_never_follows_a_redirect(self):
        self.assertIsNone(buffer._NoRedirect().redirect_request(
            None, None, 302, "Found", {}, "https://example.com"))

    def test_network_failure_tracebacks_do_not_include_the_key(self):
        with mock.patch.object(buffer, "_open", side_effect=OSError("failed " + KEY)), \
                mock.patch.object(buffer.web_assets, "offline", return_value=False):
            try:
                buffer.Account(KEY).channels()
            except buffer.Unsure:
                self.assertNotIn(KEY, traceback.format_exc())
            else:
                self.fail("the broken connection was accepted")


class _Tool(object):
    """What `security` and `secret-tool` do, without this computer's own keys."""

    def __init__(self):
        self.kept, self.commands = {}, []

    def __call__(self, command, given=""):
        self.commands.append(command)
        if command == ["security", "-i"]:
            words = given.split()
            self.kept[words[3].strip('"')] = words[7].strip('"')
            return ""
        if "store" in command:
            self.kept[command[5]] = given
            return ""
        item = command[3]
        if "delete-generic-password" in command or "clear" in command:
            self.kept.pop(item, None)
            return ""
        return self.kept.get(item)


class _Advapi(object):
    """The Credential Manager's four calls, on the structure DemoCut hands it."""

    def __init__(self):
        self.kept, self.freed = {}, 0

    def CredWriteW(self, credential, flags):
        given = credential._obj
        assert (given.Type, given.Persist) == (1, 2)
        self.kept[given.TargetName] = ctypes.string_at(given.CredentialBlob,
                                                       given.CredentialBlobSize)
        return 1

    def CredReadW(self, name, kind, flags, found):
        if name not in self.kept:
            return 0
        self.blob = ctypes.create_string_buffer(self.kept[name])
        self.made = keychain._Credential(
            CredentialBlobSize=len(self.kept[name]),
            CredentialBlob=ctypes.cast(self.blob, ctypes.c_void_p))
        found._obj.contents = self.made
        return 1

    def CredDeleteW(self, name, kind, flags):
        return int(self.kept.pop(name, None) is not None)

    def CredFree(self, found):
        self.freed += 1


class WhereTheKeyIs(EnvironmentCase):
    def round_trip(self):
        self.assertIsNone(keychain.read("democut-x"))
        keychain.keep("democut-x", KEY)
        self.assertEqual(keychain.read("democut-x"), KEY)
        keychain.forget("democut-x")
        self.assertIsNone(keychain.read("democut-x"))

    def test_mac_and_linux_never_show_it_in_a_command_line(self):
        for system in ("darwin", "linux"):
            tool = _Tool()
            with mock.patch.object(keychain, "_tool", tool), \
                    mock.patch.object(keychain.plat, "current_os", return_value=system):
                self.round_trip()
            self.assertNotIn(KEY, str(tool.commands))

    def test_windows_keeps_it_in_the_credential_manager(self):
        library = _Advapi()
        with mock.patch.object(keychain, "_advapi", return_value=library), \
                mock.patch.object(keychain.plat, "current_os", return_value="windows"):
            self.round_trip()
        self.assertEqual(library.freed, 2)      # the check after writing, and the reading

    def test_the_structure_is_the_one_windows_documents(self):
        if ctypes.sizeof(ctypes.c_void_p) == 8:
            self.assertEqual(ctypes.sizeof(keychain._Credential), 80)

    def test_what_could_leave_the_quotes_is_no_key(self):
        for key in ('abc"defgh', "abc defgh", "abc\ndefgh", "a\\bcdefgh", "short"):
            with self.assertRaises(ValueError):
                keychain.keep("democut-x", key)

    def test_a_store_that_does_not_answer_is_said(self):
        with mock.patch.object(keychain, "_tool", return_value=None), \
                mock.patch.object(keychain.plat, "current_os", return_value="linux"):
            self.assertRaises(keychain.NoStore, keychain.keep, "democut-x", KEY)

    def test_the_environment_comes_first(self):
        with mock.patch.object(keychain, "read", return_value="kept-one"):
            self.set_env(BUFFER_API_KEY=None)
            self.assertEqual((buffer.key(), buffer.key_place()), ("kept-one", "store"))
            self.set_env(BUFFER_API_KEY=KEY)
            self.assertEqual((buffer.key(), buffer.key_place()), (KEY, "env"))


@requires_ffmpeg
class _Sending(_Studio):
    def setUp(self):
        self.there = FakeBuffer()
        self.addCleanup(self.there.close)
        self.store = {buffer.ITEM: KEY}
        for patch in (self.there.plugged(),
                      mock.patch.object(keychain, "read", side_effect=self.store.get),
                      mock.patch.object(keychain, "possible", return_value=True),
                      mock.patch.object(keychain, "keep", side_effect=self.store.__setitem__),
                      mock.patch.object(keychain, "forget", side_effect=lambda item:
                                        self.store.pop(item, None)),
                      mock.patch.dict("os.environ", {"BUFFER_API_KEY": "", "DEMOCUT_OFFLINE": ""}),
                      mock.patch.object(buffer.time, "sleep")):
            patch.start()
            self.addCleanup(patch.stop)
        self.id = self.project()
        self.of = self.app.store.open(self.id)
        self.job = self.rendered(1)
        self.do("update_project", project=self.id, promotes="own")

    def rendered(self, number, card=NEUTRAL):
        plan = self.written(self.id) if number == 1 else self.do(
            "get_plan", project=self.id)["plan"]
        plan["rendered_with"] = {"voice": {"available": True, "selection": {"engine": "say"}}}
        return finished(self.app.store.open(self.id), number, dict(plan, end_card=card)
                        if card else plan)

    def ready(self, platform="tiktok", **given):
        return self.do("prepare_post", project=self.id, job=given.pop("job", self.job),
                       platform=platform, **given)

    def yes(self, platform="tiktok", again=False, **given):
        job = given.pop("job", self.job)
        shown = self.ready(platform, job=job, **given)
        self.assertEqual(shown["blocked"], [])
        return self.studio("confirm_send", project=self.id, job=job, platform=platform,
                           confirmation=shown["confirmation"], again=again, **given)["send"]

    def send(self, platform="tiktok", **given):
        return self.do("send_post", project=self.id, job=given.get("job", self.job),
                       platform=platform)

    def no(self, name, **given):
        status, data = self.ask("POST", "/api/" + name, dict(
            {"project": self.id, "job": self.job, "platform": "tiktok"}, **given))
        self.assertGreaterEqual(status, 400, data)
        return data["error"]["message"]

    def older(self, **age):
        """The same record, from a while ago."""
        with self.app.store.open(self.id).editing() as data:
            data["sends"][-1]["at"] = buffer_ops._utc(
                datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(**age))


class AYesFirst(_Sending):
    def test_without_one_nothing_leaves(self):
        self.ready()
        self.assertIn("has not said yes", self.no("send_post"))
        self.assertEqual((self.there.posts, self.there.assets), ({}, {}))

    def test_a_yes_holds_for_what_was_shown_and_nothing_else(self):
        shown = self.ready()
        given = {"project": self.id, "job": self.job, "platform": "tiktok",
                 "confirmation": shown["confirmation"]}
        self.assertEqual(self.refused("confirm_send", **dict(given, mode="reminder", at=soon()))
                         ["code"], "conflict")
        self.do("update_project", project=self.id, promotes="paid")
        self.assertIn("changed since", self.refused("confirm_send", **given)["message"])
        self.assertIsNone(self.ready()["send"])

    def test_a_yes_does_not_last(self):
        self.yes()
        self.older(minutes=61)
        self.assertIn("has not said yes", self.no("send_post"))

    def test_another_video_under_the_same_name_is_not_what_was_agreed(self):
        self.yes()
        with (self.of.folder / "outputs/r1/final.mp4").open("ab") as file:
            file.write(b"x")
        self.assertIn("changed since", self.no("send_post"))
        self.assertEqual(self.there.posts, {})

    def test_what_stands_in_the_way(self):
        def ids(**given):
            shown = self.ready(**given)
            self.assertEqual((shown["ready"], shown["confirmation"]), (False, ""))
            return [item["id"] for item in shown["blocked"]]
        signed = self.rendered(2, None)
        self.assertEqual(ids(job=signed), ["signature"])
        self.assertTrue(self.ready(job=signed, keep_mark=True)["ready"])
        self.there.channels[0]["hasActiveMemberDevice"] = False
        self.assertEqual(ids(mode="reminder", at=soon()), ["phone"])
        self.there.channels[0]["isDisconnected"] = True
        self.assertEqual(ids(), ["closed"])
        self.there.channels.append(dict(self.there.channels[0], id="t2", isDisconnected=False))
        self.assertEqual(ids(), ["choose"])
        self.assertTrue(self.ready(channel="t2")["ready"])
        self.there.channels = []
        self.assertEqual(ids(), ["channel"])
        self.there.key = "changed"
        self.assertEqual(ids(), ["buffer"])
        self.store.clear()
        self.assertEqual(ids(), ["key"])
        with mock.patch.dict("os.environ", {"DEMOCUT_OFFLINE": "1"}):
            self.assertEqual(ids(), ["offline"])

    def test_it_says_first_what_it_promotes(self):
        other = self.project()
        job = finished(self.app.store.open(other), 1, dict(self.written(other),
                                                            end_card=NEUTRAL))
        shown = self.do("prepare_post", project=other, job=job, platform="tiktok")
        self.assertEqual([item["id"] for item in shown["blocked"]], ["promotes"])

    def test_a_reminder_rings_later_and_not_in_a_year_and_a_day(self):
        for at in (None, "tomorrow", soon(-1), soon(24 * 366)):
            self.assertIn("at:", self.no("prepare_post", mode="reminder",
                                         **({"at": at} if at else {})))


class WhatArrives(_Sending):
    def test_a_draft_with_its_text_and_its_labels(self):
        shown = self.ready()
        self.assertEqual((shown["labels"], shown["channel"]), (["brand"], "t1"))
        self.assertNotIn("brand", [step["id"] for step in shown["by_hand"]])
        self.assertEqual(self.yes()["state"], "confirmed")
        sent = self.send()
        self.assertEqual((sent["new"], sent["send"]["state"], sent["send"]["channel"]),
                         (True, "sent", "@box"))
        post, = self.there.posts.values()
        self.assertEqual((post["status"], post["text"], post["metadata"]), (
            "draft", shown["text"], {"tiktok": {"isAiGenerated": False, "isBrandOrganic": True}}))
        kit = self.do("publishing_kit", project=self.id, job=self.job)
        self.assertEqual(kit["platforms"][0]["buffer"]["state"], "sent")
        self.assertIsNone(kit["platforms"][0]["posted"])        # a draft is not online

    def test_a_reminder_leaves_tiktoks_boxes_to_the_person(self):
        due = soon()
        shown = self.ready(mode="reminder", at=due)
        self.assertEqual(shown["labels"], [])
        self.assertIn("brand", [step["id"] for step in shown["by_hand"]])
        self.yes(mode="reminder", at=due)
        self.send()
        post, = self.there.posts.values()
        self.assertEqual((post["status"], post["schedulingType"], post["saveToDraft"]),
                         ("scheduled", "notification", False))
        self.assertEqual(post["dueAt"], shown["due"])

    def test_a_box_ticked_in_the_studio_is_ticked_there(self):
        self.studio("tick", project=self.id, job=self.job, platform="tiktok", step="ai",
                    done=True)
        self.assertIn("ai", self.ready()["labels"])

    def test_a_short_stays_private_and_a_personal_reel_only_reminds(self):
        self.there.channels[1]["type"] = "profile"
        for platform in ("shorts", "reels"):
            self.yes(platform)
            self.send(platform)
        short, reel = self.there.posts.values()
        self.assertEqual(short["metadata"]["youtube"]["privacy"], "private")
        self.assertTrue(short["metadata"]["youtube"]["title"])
        self.assertTrue(reel["metadata"]["instagram"]["isAiGenerated"])
        self.assertEqual((reel["schedulingType"], reel["status"]), ("notification", "draft"))
        self.assertEqual(len(self.there.assets), 1)     # the same video travels once

    def test_a_video_buffer_is_still_reading_is_waited_for(self):
        self.there.processing = 3
        self.yes()
        self.assertTrue(self.send()["new"])
        self.assertEqual(self.there.seen.count("assets("), 3)


class NeverTwice(_Sending):
    def test_a_lost_post_is_found_after_the_first_page(self):
        for number in range(51):
            self.there.posts["old%d" % number] = {
                "id": "old%d" % number, "channelId": "t1", "text": "Another post"}
        self.yes()
        self.there.next = ["lose"]
        self.assertEqual(self.send()["send"]["state"], "sent")
        self.assertEqual(self.there.seen.count("createPost"), 1)
        self.assertEqual(self.there.seen.count("posts("), 2)

    def test_an_earlier_identical_caption_does_not_hide_the_new_post(self):
        self.yes()
        self.send()
        self.yes(again=True)
        self.there.next = ["lose"]
        self.assertEqual(self.send()["send"]["state"], "sent")
        self.assertEqual(self.there.seen.count("createPost"), 2)

    def test_an_incomplete_post_list_cannot_prove_absence(self):
        self.yes()
        self.there.next, self.there.post_page_info = ["drop"], False
        self.assertEqual(self.send()["send"]["state"], "unsure")
        self.older(minutes=3)
        self.assertEqual(self.send()["send"]["state"], "unsure")

    def test_ten_sends_in_a_row(self):
        jobs = [self.job] + [self.rendered(number) for number in (2, 3, 4)]
        wanted = [(job, platform) for job in jobs for platform in ("tiktok", "reels", "shorts")
                  ][:10]
        for job, platform in wanted:
            self.yes(platform, job=job)
            self.assertTrue(self.send(platform, job=job)["new"])
            self.assertFalse(self.send(platform, job=job)["new"])
        self.assertEqual(len(self.there.posts), 10)
        self.assertEqual({post["status"] for post in self.there.posts.values()}, {"draft"})
        self.assertEqual(self.there.seen.count("createPost"), 10)

    def test_a_second_yes_is_asked_for_by_name(self):
        self.yes()
        self.send()
        shown = self.ready()
        given = {"project": self.id, "job": self.job, "platform": "tiktok",
                 "confirmation": shown["confirmation"]}
        self.assertIn("already in Buffer", self.refused("confirm_send", **given)["message"])
        self.yes(again=True)
        self.assertTrue(self.send()["new"])
        self.assertEqual(len(self.there.posts), 2)

    def test_a_lost_answer_is_looked_for(self):
        self.there.next = ["lose"]
        self.yes()
        sent = self.send()
        self.assertEqual((sent["new"], sent["send"]["state"]), (True, "sent"))
        self.assertEqual(self.there.seen.count("createPost"), 1)

    def test_nobody_knows_until_buffer_shows_it(self):
        self.there.next, self.there.hidden = ["lose"], True
        self.yes()
        self.assertEqual(self.send()["send"]["state"], "unsure")
        shown = self.ready()
        self.assertIn("nobody knows", self.refused(
            "confirm_send", project=self.id, job=self.job, platform="tiktok", again=True,
            confirmation=shown["confirmation"])["message"])
        self.there.hidden = False
        self.assertEqual(self.send()["send"]["state"], "sent")
        self.assertEqual(len(self.there.posts), 1)

    def test_what_never_arrived_needs_another_yes(self):
        self.there.next = ["drop"]
        self.yes()
        self.assertEqual(self.send()["send"]["state"], "unsure")
        self.older(minutes=3)
        self.assertEqual(self.send()["send"]["state"], "absent")
        self.assertIn("has not said yes", self.no("send_post"))
        self.yes()
        self.assertTrue(self.send()["new"])
        self.assertEqual(len(self.there.posts), 1)

    def test_a_plain_refusal_keeps_the_yes(self):
        for wrong, word in (("refuse", "The channel is full"), ("429", "wait 30 seconds")):
            self.there.next = [wrong]
            self.yes(again=True)
            self.assertIn(word, self.no("send_post"))
            self.assertEqual(self.ready()["send"]["state"], "confirmed")
            self.assertTrue(self.send()["new"])

    def test_two_at_once_make_one(self):
        self.yes()
        answers = []
        both = [threading.Thread(target=lambda: answers.append(self.ask(
            "POST", "/api/send_post", {"project": self.id, "job": self.job,
                                       "platform": "tiktok"})[0])) for _ in range(4)]
        for thread in both:
            thread.start()
        for thread in both:
            thread.join()
        self.assertIn(200, answers)
        self.assertEqual(len(self.there.posts), 1)

    def test_an_upload_given_up_for_lost_makes_nothing(self):
        self.yes()
        upload = buffer.Account.upload

        def slow(account, *given):
            done = upload(account, *given)
            self.older(minutes=20)
            self.assertEqual(self.send()["send"]["state"], "absent")
            return done
        with mock.patch.object(buffer.Account, "upload", slow):
            self.assertIn("took over", self.no("send_post"))
        self.assertEqual(self.there.posts, {})


class TheKey(_Sending):
    def test_malformed_credential_inputs_are_not_quoted_back(self):
        for value in ([KEY], {"value": KEY}):
            refused = self.refused("keep_buffer_key", key=value)
            self.assertFalse(KEY in json.dumps(refused), "credential leaked in validation error")

    def test_errors_echoing_the_key_are_neither_returned_nor_stored(self):
        self.yes()
        for wrong in ("http-secret", "graphql-secret", "mutation-secret"):
            self.there.next = [wrong]
            said = self.no("send_post")
            kept = (self.of.folder / "project.json").read_text(encoding="utf-8")
            self.assertNotIn(KEY, said + kept + json.dumps(self.ready()))

    def test_it_is_tried_kept_and_forgotten_and_never_said(self):
        self.store.clear()
        self.assertEqual(self.studio("buffer")["key"], "")
        self.assertIn("does not know this key",
                      self.refused("keep_buffer_key", key="buf_wrong_key_123")["message"])
        self.assertEqual(self.store, {})
        answer = self.studio("keep_buffer_key", key=KEY)
        self.assertEqual(answer["key"], "store")
        self.yes()
        said = json.dumps([answer, self.ready(), self.send(), self.studio("about")])
        written = "".join(path.read_text(encoding="utf-8", errors="replace")
                          for path in Path(str(self.folder)).rglob("*.json"))
        self.assertNotIn(KEY, said + written)
        self.assertEqual(self.studio("forget_buffer_key")["key"], "")

    def test_a_failure_does_not_quote_it(self):
        with mock.patch.object(buffer, "_open", side_effect=OSError("refused " + KEY)):
            with self.assertRaises(buffer.Unsure) as caught:
                buffer.Account().channels()
        self.assertNotIn(KEY, str(caught.exception))


if __name__ == "__main__":
    unittest.main()
