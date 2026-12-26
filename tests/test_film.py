"""Filming a page: a real browser, on a small site served by the test."""

import http.server
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from democut import chrome, ffmpeg, film, jsonschema, webpage
from democut.contracts import INPUT
from tests.helpers import EnvironmentCase, have_ffmpeg
from tests.test_cli import run_cli
from tests.test_studio import _Studio

APP = """<!doctype html><title>Box, the app</title><style>body{margin:0;font:20px sans-serif}
main{height:2600px;padding:20px}#low{margin-top:1900px}#slide{width:60px;height:60px;background:#c30}
details p{margin:0}</style><main><h1>Box</h1><button id=go>Export <b>now</b></button> <p id=said>nothing</p>
<label>Your name <input id=who></label> <label>Secret <input type=password id=secret></label>
<select id=size aria-label="Paper size"><option>A4</option><option>Letter</option></select>
<div id=slide role=slider aria-label="Volume" tabindex=0></div>
<a href="/next" target=_blank>Read more</a> <button id=mail>Send it</button>
<details><summary>Options</summary><button>Folded away</button></details>
<button hidden>Never seen</button><button id=open>Open the dialog</button>
<dialog id=box><button id=yes>Agree</button></dialog>
<button id=low>Down there</button></main><script>
const say = (it) => { said.textContent = it; };
go.onclick = () => say('exported');
low.onclick = () => say('found');
who.onkeydown = (event) => { if (event.key === 'Enter') say('hello ' + who.value); };
size.onchange = () => say('paper ' + size.value);
open.onclick = () => document.querySelector('#box').showModal();
document.querySelector('#open').onclick = () => document.querySelector('#box').showModal();
yes.onclick = () => { document.querySelector('#box').close(); say('agreed'); };
let from = null;
slide.onmousedown = (event) => { from = event.clientX; };
onmouseup = (event) => { if (from !== null) say('volume ' + (event.clientX - from)); from = null; };
mail.onclick = () => fetch('/send', {method: 'POST', body: 'x'}).then(() => say('sent'), () => say('refused'));
</script>"""
WITHIN = """<!doctype html><title>Within</title><p id=said>waiting</p><iframe src="http://localhost:%d/sends"></iframe>
<script>const ws = new WebSocket('ws://127.0.0.1:%d/live');
ws.onerror = () => { said.textContent = 'no socket'; };</script>"""
SENDS = """<!doctype html><form method=post action="/send"><input name=a value=b></form>
<script>document.forms[0].submit(); navigator.sendBeacon('/send', 'x');
new Worker(URL.createObjectURL(new Blob(["fetch('" + origin + "/send', {method: 'POST', body: 'w'})"])));</script>"""
WORKER_SOCKET = """<!doctype html><title>Worker socket</title><script>
new Worker(URL.createObjectURL(new Blob(["new WebSocket('ws://127.0.0.1:%d/worker-live')"])));
</script>"""
OUTSIDE = """<!doctype html><title>Local app</title><button id=send>Send outside</button><script>
send.onclick = () => fetch('http://localhost:%d/send', {method: 'POST', body: 'x'});
</script>"""
SLOW = """<!doctype html><title>Slow</title><p>Loading</p><script>setTimeout(() => {
document.body.innerHTML = '<button>Ready now</button>'; }, 3000);</script>"""

VIEW = """<!doctype html><title>View</title><style>body{margin:0;height:3000px}input{position:absolute;opacity:0}
canvas{display:block;width:100vw;height:900px}label{display:inline-block;margin:260px 20px}</style>
<canvas></canvas><input type=radio name=clip id=walk><label for=walk>Walk</label><p id=said>still</p><script>
let turned = 0;
document.querySelector('canvas').onwheel = (event) => { event.preventDefault(); turned++; };
walk.onchange = () => { said.textContent = `walks, zoomed ${turned} times, ${Math.round(scrollY / 100)}`; };</script>"""


class _Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.asked.append(self.path)
        port = self.server.server_address[1]
        page = {"/": APP, "/next": "<!doctype html><title>Next</title><h1>The next page</h1>",
                "/within": WITHIN % (port, port), "/sends": SENDS, "/slow": SLOW, "/view": VIEW,
                "/worker-socket": WORKER_SOCKET % port, "/outside": OUTSIDE % port}.get(self.path, "")
        self.answer(page)

    def do_POST(self):
        self.server.sent.append(self.path)
        self.answer("ok")

    def answer(self, page):
        body = page.encode("utf-8")
        self.send_response(200 if body else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


class _Filmed(EnvironmentCase):
    def setUp(self):
        super().setUp()
        self.tmp = Path(self.tmp)
        self.site = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Site)
        self.site.asked, self.site.sent = [], []
        threading.Thread(target=self.site.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(self.site.server_close)
        self.addCleanup(self.site.shutdown)
        settle = chrome.Chrome.settle       # this site has nothing slow to load
        patch = mock.patch.object(chrome.Chrome, "settle", lambda page, most: settle(page, most, 0.3))
        patch.start()
        self.addCleanup(patch.stop)
        self.url = "http://127.0.0.1:%d/" % self.site.server_address[1]

    def try_(self, *steps, **given):
        return film.shoot(given.pop("url", self.url), self.tmp, steps, rehearse=True, **given)

    def said(self, *steps, **given):
        """What the page answers, read among what it shows."""
        with mock.patch.object(film._Page, "shot", lambda page, target: page.run(
                "document.querySelector('#said').textContent")):
            return self.try_(*steps, **given).picture

    def as_public(self):
        """This computer's site, treated like one of the web."""
        direct = film._options
        for patch in (mock.patch.object(film, "local", lambda url: False),
                      mock.patch.object(webpage, "_check"),
                      mock.patch.object(film, "_options", lambda port, ours: direct(port, True))):
            patch.start()
            self.addCleanup(patch.stop)


@unittest.skipUnless(have_ffmpeg() and chrome.find(), "needs FFmpeg and a browser")
class AnAppOfThisComputer(_Filmed):
    def test_a_local_app_cannot_send_to_a_public_address(self):
        # A second loopback name stands in for the public destination: no external request.
        original = film.local
        with mock.patch.object(film, "local", lambda url: original(url) and url.startswith(self.url)):
            seen = self.try_({"do": "click", "target": "Send outside"}, url=self.url + "outside")
        self.assertEqual(self.site.sent, [])
        self.assertIn("localhost", " ".join(seen.notes))

    def test_everything_a_hand_does(self):
        for wanted, steps in (
                ("exported", [{"do": "click", "target": "Export"}]),
                ("exported", [{"do": "click", "target": "#go"}]),
                ("found", [{"do": "click", "target": "down there"}]),
                ("hello Élodie 2", [{"do": "type", "target": "Your name", "text": "Élodie 2"},
                                    {"do": "press", "text": "Enter"}]),
                ("paper Letter", [{"do": "type", "target": "Paper size", "text": "letter"}]),
                ("volume 80", [{"do": "drag", "target": "Volume", "by": {"x": 80}}]),
                ("agreed", [{"do": "click", "target": "Open the dialog"},
                            {"do": "click", "target": "Agree"}]),
                ("sent", [{"do": "click", "target": "Send it"}])):
            with self.subTest(wanted):
                self.assertEqual(self.said(*steps), wanted)

    def test_a_rehearsal_says_what_can_be_used(self):
        seen = self.try_({"do": "hover", "target": "Export"})
        self.assertIsNone(seen.video)
        things = {item["target"]: item for item in seen.things}
        self.assertIn("Export now", things)
        self.assertTrue(things["Export now"]["in_view"])
        self.assertFalse(things["Down there"]["in_view"])
        self.assertEqual(things["Paper size"]["kind"], "select")
        for never in ("Folded away", "Never seen", "Agree"):
            self.assertNotIn(never, things)
        self.assertEqual(ffmpeg.probe(seen.picture).display_size(), (1640, 2048))
        self.assertEqual(seen.title, "Box, the app")

    def test_a_link_to_another_tab_stays_in_the_picture(self):
        seen = self.try_({"do": "click", "target": "Read more"})
        self.assertEqual((seen.title, seen.address), ("Next", self.url + "next"))

    def test_a_view_above_its_controls_stays_in_sight(self):
        """The wheel turns beside it, no further than needed. A hidden choice goes by its label."""
        self.assertEqual(self.said({"do": "click", "target": "Walk"}, url=self.url + "view"),
                         "walks, zoomed 0 times, 4")
        seen = self.try_({"do": "scroll", "target": "Walk"}, url=self.url + "view")
        self.assertEqual([item["kind"] for item in seen.things if item["name"] == "Walk"], ["radio"])


@unittest.skipUnless(have_ffmpeg() and chrome.find(), "needs FFmpeg and a browser")
class ItsRecording(_Filmed):
    def test_the_recording_holds_what_was_done(self):
        seen = film.shoot(self.url, self.tmp, [
            {"do": "click", "target": "Export", "seconds": 0.5},
            {"do": "scroll", "target": "Down there", "seconds": 0.5}])
        info = ffmpeg.probe(seen.video)
        self.assertEqual(info.display_size(), (1640, 2048))
        self.assertEqual(round(info.video.fps), film.FPS)
        self.assertAlmostEqual(info.duration, seen.seconds, delta=0.2)
        self.assertEqual([item["do"] for item in seen.gestures], ["click", "scroll"])
        click = seen.gestures[0]
        self.assertTrue(0 < click["at"] < seen.seconds)
        # In the recording's pixels: twice the page's.
        self.assertGreater(click["box"]["w"], 150)
        before, after = (ffmpeg.ffmpeg(
            ["-ss", "%.2f" % at, "-i", str(seen.video), "-frames:v", "1", "-vf", "scale=32:32,format=gray",
             "-f", "rawvideo", "pipe:1"], binary_stdout=True)[1] for at in (0.1, seen.seconds - 0.2))
        self.assertNotEqual(before, after)

    def test_a_wait_placed_first_is_not_filmed(self):
        seen = film.shoot(self.url + "slow", self.tmp, [
            {"do": "wait", "target": "Ready now", "seconds": 0.3}])
        self.assertLess(seen.seconds, 2.5)

    def test_what_cannot_be_done_is_explained(self):
        for step, words in (({"do": "click", "target": "Buy"}, "« Export now »"),
                            ({"do": "click"}, "needs a target"),
                            ({"do": "click", "at": {"x": 5000, "y": 1}}, "820 by 1024"),
                            ({"do": "drag", "target": "Volume"}, "needs by"),
                            ({"do": "press", "text": "Return"}, "Enter"),
                            ({"do": "press"}, "needs the key"),
                            ({"do": "type", "target": "Paper size", "text": "A9"}, "A4, Letter")):
            with self.subTest(step), mock.patch.object(film, "LOOKS", 0.1):
                with self.assertRaises(film.NotFilmed) as caught:
                    self.try_({"do": "wait", "seconds": 0}, step)
                self.assertIn("step 2: ", str(caught.exception))
                self.assertIn(words, str(caught.exception))

    def test_an_app_that_is_not_running(self):
        self.site.shutdown()
        self.site.server_close()
        with self.assertRaisesRegex(film.NotFilmed, "is the app running"):
            self.try_()

    def test_a_recording_that_never_ends_is_refused(self):
        with mock.patch.object(film, "MOST_SECONDS", 1.0):
            with self.assertRaisesRegex(film.NotFilmed, "several goes"):
                film.shoot(self.url, self.tmp, [{"do": "wait", "seconds": 5}])

    def test_down_the_page_without_steps(self):
        seen = self.try_()
        self.assertEqual({item["do"] for item in seen.gestures}, {"scroll"})
        self.assertGreaterEqual(len(seen.gestures), 3)


@unittest.skipUnless(have_ffmpeg() and chrome.find(), "needs FFmpeg and a browser")
class APublicPage(_Filmed):
    def setUp(self):
        super().setUp()
        self.as_public()

    def test_nothing_is_sent(self):
        seen = self.try_({"do": "click", "target": "Send it"})
        self.assertEqual(self.site.sent, [])
        self.assertIn("127.0.0.1", " ".join(seen.notes))

    def test_not_even_from_a_frame_a_worker_or_a_socket(self):
        self.assertEqual(film.shoot(self.url + "within", self.tmp, (), rehearse=True).title, "Within")
        self.assertIn("/sends", self.site.asked)
        self.assertEqual(self.site.sent, [])
        self.assertNotIn("/live", self.site.asked)

    def test_a_worker_cannot_open_a_socket(self):
        self.try_({"do": "wait", "seconds": 1}, url=self.url + "worker-socket")
        self.assertNotIn("/worker-live", self.site.asked)

    def test_a_password_is_not_typed(self):
        with self.assertRaisesRegex(film.NotFilmed, "password"):
            self.try_({"do": "type", "target": "Secret", "text": "hunter2"})


class TheFrames(EnvironmentCase):
    def test_each_one_is_held_until_the_next_was_drawn(self):
        listed = film.listing([(5.0, "a.jpg"), (5.5, "b.jpg"), (5.501, "c.jpg")], 7.0).splitlines()
        # 15 then 45 images, a 25th of a second each: b was replaced within one image.
        self.assertEqual(listed, ["ffconcat version 1.0", "file 'a.jpg'", "duration 0.60",
                                  "file 'c.jpg'", "duration 1.80", "file 'c.jpg'"])

    @unittest.skipUnless(have_ffmpeg(), "needs FFmpeg")
    def test_the_recording_keeps_their_time(self):
        room, times = Path(self.tmp), [0.0]
        ffmpeg.ffmpeg(["-f", "lavfi", "-i", "testsrc=s=64x64:d=2:r=30", str(room / "%02d.jpg")])
        for index in range(59):
            times.append(times[-1] + (0.017, 0.033, 0.05)[index * 7 % 3])
        camera = film.Camera(room, 64, 64)
        self.addCleanup(camera.__exit__)
        camera.develop([(at, "%02d.jpg" % (index + 1)) for index, at in enumerate(times)],
                       times[-1] + 1, room / "it.mp4")
        self.assertAlmostEqual(ffmpeg.probe(room / "it.mp4").duration, times[-1] + 1, delta=0.05)


class TheAddress(EnvironmentCase):
    def test_windows_filming_options_keep_the_proxy_and_do_not_select_metal(self):
        with mock.patch.object(film.plat, "current_os", return_value=film.plat.WINDOWS):
            public = film._options(9876, False)
            local = film._options(9876, True)
        self.assertIn("--proxy-server=http://127.0.0.1:9876", public)
        self.assertIn("--proxy-bypass-list=<-loopback>", public)
        self.assertTrue(any(";localhost;" in option for option in local))
        self.assertFalse(any("metal" in option for option in public + local))

    def test_which_ones_are_of_this_computer(self):
        for url in ("http://localhost:3000", "http://127.0.0.1:8000/a?b", "https://[::1]:1/",
                    "http://app.localhost:3000"):
            self.assertTrue(film.local(url), url)
        for url in ("https://localhost.example.com", "http://192.168.1.4", "https://example.com",
                    "http://me:pw@localhost:3000", "file:///etc/hosts", "http://localhost:99999"):
            self.assertFalse(film.local(url), url)

    def test_what_is_refused(self):
        for url in ("http://example.com", "file:///etc/hosts", "https://u:p@example.com",
                    "https://example.com:8443", "javascript:alert(1)"):
            with self.assertRaises(webpage.PageError, msg=url):
                film.shoot(url, Path("."))

    def test_offline_and_without_a_browser(self):
        self.set_env(DEMOCUT_OFFLINE="1")
        with self.assertRaisesRegex(film.NotFilmed, "DEMOCUT_OFFLINE"):
            film.shoot("https://example.com", Path("."))
        with mock.patch.object(chrome, "find", return_value=None):
            with self.assertRaisesRegex(film.NotFilmed, "install Chrome"):
                film.shoot("http://localhost:3000", Path("."))


class TheOperation(_Studio):
    """Its answer and what it leaves in the project. The browser is played by a stand-in."""

    def setUp(self):
        super().setUp()
        self.project = self.do("create_project", name="Box")["id"]
        self.tmp = Path(tempfile.mkdtemp(dir=str(self.folder)))

    def shoot(self, url, folder, steps=(), view="tall", rehearse=False):
        self.asked = (url, list(steps), view, rehearse)
        ffmpeg.ffmpeg(["-f", "lavfi", "-i", "testsrc2=s=820x1024:d=9:r=30", "-pix_fmt", "yuv420p",
                       "-y", str(folder / "page.mp4")])
        ffmpeg.ffmpeg(["-i", str(folder / "page.mp4"), "-frames:v", "1", "-y", str(folder / "page.png")])
        done = [{"at": 0.4, "do": "wait", "what": ""},
                {"at": 6.0, "do": "click", "what": "Export", "box": {"x": 1, "y": 2, "w": 30, "h": 40}}]
        return film.Film(None if rehearse else folder / "page.mp4", 9.0, folder / "page.png", done,
                         [{"target": "Export", "name": "Export", "kind": "button", "in_view": True,
                           "box": {"x": 1, "y": 2, "w": 15, "h": 20}}], "Box", url, ["a note"])

    def film(self, **given):
        with mock.patch.object(film, "shoot", self.shoot):
            return self.do("film_page", project=self.project, **given)

    def test_a_rehearsal_leaves_no_input(self):
        found = self.film(url="localhost:3000", rehearse=True)
        self.assertEqual(self.asked[0], "http://localhost:3000")
        self.assertIsNone(found["input"])
        self.assertEqual(len(found["pictures"]), 1)
        self.assertEqual(self.do("get_project", project=self.project)["inputs"], [])

    def test_the_recording_joins_the_inputs(self):
        found = self.film(url="box.example", name="The app", steps=[{"do": "click", "target": "Export"}])
        self.assertEqual(self.asked[:2], ("https://box.example", [{"do": "click", "target": "Export"}]))
        kept = self.do("get_project", project=self.project)["inputs"][0]
        self.assertEqual(kept, found["input"])
        self.assertEqual(jsonschema.problems(kept, INPUT), [])
        self.assertEqual((kept["name"], kept["url"], kept["gestures"][1]["what"]),
                         ("The app.mp4", "https://box.example", "Export"))
        self.assertEqual(len(found["pictures"]), 2)

    def test_it_is_named_after_the_page(self):
        for url, name in (("https://www.box.example/", "box-example.mp4"),
                          ("https://box.example/me/the-tool", "box-example-the-tool.mp4"),
                          ("http://localhost:3000/editor.html?a=1", "localhost-editor.mp4")):
            self.assertEqual(self.film(url=url)["input"]["name"], name)

    def test_the_draft_starts_on_what_was_done(self):
        self.film(url="https://box.example")
        self.do("draft_plan", project=self.project, narration="none")
        plan = self.do("get_plan", project=self.project)["plan"]
        starts = [scene["in"] for scene in plan["scenes"][1:] if scene["type"] == "capture"]
        self.assertTrue(any(start.endswith("04.800") for start in starts), starts)

    def test_steps_nobody_can_follow(self):
        for steps in ([{"do": "steal"}], [{"target": "Export"}], [{"do": "click", "else": 1}],
                      [{"do": "wait", "seconds": 600}], [{"do": "wait"}] * 31):
            status, _ = self.ask("POST", "/api/film_page", {
                "project": self.project, "url": "x.example", "steps": steps})
            self.assertEqual(status, 400, steps)

    def test_the_command(self):
        steps = self.tmp / "steps.json"
        steps.write_text(json.dumps([{"do": "click", "target": "Export"}]), encoding="utf-8")
        with mock.patch.object(film, "shoot", self.shoot):
            code, out, err = run_cli(["film", "New one", "https://box.example", "--steps", str(steps),
                                     "--projects", str(self.tmp / "p")])
            self.assertEqual(code, 0, err)
            self.assertIn("click Export", out)
            self.assertTrue((self.tmp / "p" / "new-one").is_dir())
            steps.write_text("{", encoding="utf-8")
            code, out, err = run_cli(["film", "new-one", "https://box.example", "--steps", str(steps),
                                     "--projects", str(self.tmp / "p")])
        self.assertNotEqual(code, 0)
        self.assertIn("steps.json", err)


if __name__ == "__main__":
    unittest.main()
