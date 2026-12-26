"""Web assets end to end, with the network replaced by canned answers."""

import contextlib
import io
import json
import urllib.error
from pathlib import Path
from unittest import mock

from democut import cli, web_assets
from tests.helpers import EnvironmentCase, make_image, minimal_plan, requires_ffmpeg

LICENCE = "https://creativecommons.org/licenses/by/2.0/"


def openverse(url="https://live.example.org/tv.jpg", **fields):
    item = {"id": "abc", "title": "Old <b>TV</b>", "creator": "Zoé", "license": "by",
            "license_version": "2.0", "license_url": LICENCE, "url": url,
            "foreign_landing_url": "https://example.org/tv", "width": 1600, "height": 1200}
    item.update(fields)
    return {"results": [item]}


class FakeWeb(object):
    """Answers by substring of the URL, and remembers what was asked."""

    def __init__(self, answers):
        self.answers = answers
        self.asked = []

    def __call__(self, request, timeout):
        self.asked.append(request)
        for part, body in self.answers.items():
            if part in request.full_url:
                if isinstance(body, Exception):
                    raise body
                if isinstance(body, (dict, list)):
                    body = json.dumps(body).encode("utf-8")
                return contextlib.closing(io.BytesIO(body))
        raise AssertionError("unexpected request: %s" % request.full_url)


class WebCase(EnvironmentCase):
    def setUp(self):
        super().setUp()
        self.set_env(DEMOCUT_OFFLINE=None, PEXELS_API_KEY=None, UNSPLASH_ACCESS_KEY=None)
        self.web = FakeWeb({})
        for target, value in (("_open", self.web), ):
            patch = mock.patch.object(web_assets, target, value)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(web_assets.time, "sleep")
        patch.start()
        self.addCleanup(patch.stop)
        self.library = web_assets.Library(Path(self.tmp) / "web-assets")

    def picture(self):
        return Path(make_image(self.path("raw.jpg"), 1000, 800)).read_bytes()


PAGE = b"""<html><head><meta property="og:site_name" content="Acme">
<meta property="og:image" content="https://cdn.example.org/share.png?w=1&amp;h=2">
<link rel="apple-touch-icon" href="/icon.png"></head><body>
<img src="data:image/png;base64,xx"><img src="/logo.svg"><img src="http://169.254.169.254/x.png">
<img src="small.png" srcset="small.png 1x, big.png 2x" alt="The editor"></body></html>"""


class OfficialTests(WebCase):
    URL = "https://acme.example.org/product/"
    REQUEST = {"kind": "image", "query": "official", "page": URL, "pick": None}

    def test_a_page_lists_its_pictures_and_their_owner(self):
        self.web.answers = {"acme.example.org": PAGE}
        found = web_assets.page_pictures(self.URL)
        self.assertEqual([item["download_url"] for item in found][:3], [
            "https://cdn.example.org/share.png?w=1&h=2", "https://acme.example.org/icon.png",
            "https://169.254.169.254/x.png"])
        self.assertEqual(found[-1]["download_url"], "https://acme.example.org/product/big.png")
        self.assertEqual(found[0]["licence"], "\u00a9 Acme, all rights reserved")

    @requires_ffmpeg
    def test_it_is_credited_to_its_owner_and_never_called_free(self):
        self.web.answers = {"product/big.png": self.picture(), "acme.example.org": PAGE}
        record = self.library.get(dict(self.REQUEST, pick="The editor"))
        self.assertEqual(self.library.warnings, [])
        line = web_assets.credits([record])[0]
        self.assertIn("all rights reserved", line)
        self.assertIn("no affiliation", line)
        self.assertNotIn("CC", line)
        self.assertNotIn("two colours", line)
        self.web.answers = {}
        self.assertEqual(self.library.get(dict(self.REQUEST, pick="The editor")), record)

    def test_a_page_never_reaches_the_local_network(self):
        self.web.answers = {"acme.example.org": PAGE}
        self.assertIsNone(self.library.get(dict(self.REQUEST, pick=2)))
        self.assertIn("private address", self.library.warnings[0])
        self.assertEqual(len(self.web.asked), 1)

    def test_a_search_result_cannot_claim_to_be_official(self):
        self.web.answers = {"api.openverse.org": openverse(license="all-rights-reserved")}
        with self.assertRaises(web_assets.AssetError):
            web_assets.search_openverse("tv") or web_assets.search("tv", "openverse")


class ImageTests(WebCase):
    REQUEST = {"kind": "image", "query": "old television", "provider": "openverse", "pick": None}

    @requires_ffmpeg
    def test_a_picture_is_fetched_once_and_credited(self):
        self.web.answers = {"api.openverse.org": openverse(), "live.example.org": self.picture()}
        record = self.library.get(self.REQUEST)
        self.assertEqual(self.library.warnings, [])
        self.assertEqual((record["author"], record["licence"], record["title"]),
                         ("Zoé", "CC BY 2.0", "Old TV"))
        line = web_assets.credits([record])[0]
        for part in ("Zoé", "CC BY 2.0", LICENCE, "https://example.org/tv", "cropped"):
            self.assertIn(part, line)
        manifest = json.loads((self.library.root / "assets.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["assets"][0]["origin"], "openverse:abc")
        # A second library, without a network, finds it.
        asked = len(self.web.asked)
        again = web_assets.Library(self.library.root, allow_network=False)
        self.assertEqual(again.get(self.REQUEST)["sha256"], record["sha256"])
        self.assertEqual(len(self.web.asked), asked)

    def test_a_page_pretending_to_be_a_picture_is_refused(self):
        self.web.answers = {"api.openverse.org": openverse(),
                            "live.example.org": b"<html>sorry</html>"}
        self.assertIsNone(self.library.get(self.REQUEST))
        self.assertIn("not a JPEG", self.library.warnings[0])

    def test_a_result_cannot_point_at_the_local_network(self):
        self.web.answers = {"api.openverse.org": openverse("https://192.168.1.1/admin.jpg")}
        self.assertIsNone(self.library.get(self.REQUEST))
        self.assertEqual(len(self.web.asked), 1)

    def test_a_missing_pin_is_reported_not_replaced(self):
        self.web.answers = {"api.openverse.org": openverse()}
        self.assertIsNone(self.library.get(dict(self.REQUEST, pick="openverse:gone")))
        self.assertIn("no longer", self.library.warnings[0])

    def test_commons_keeps_only_attribution_licences(self):
        def page(number, licence):
            return {"pageid": number, "index": number, "title": "File:Clap %d.jpg" % number,
                    "imageinfo": [{"mime": "image/jpeg", "width": 2000, "height": 1500,
                                   "url": "https://upload.example.org/%d.jpg" % number,
                                   "descriptionurl": "https://commons.example.org/%d" % number,
                                   "extmetadata": {"LicenseShortName": {"value": licence},
                                                   "Artist": {"value": "<a>Ana</a>"}}}]}
        self.web.answers = {"commons.wikimedia.org": {"query": {"pages": {
            "1": page(1, "CC BY-SA 4.0"), "2": page(2, "CC BY 4.0"), "3": page(3, "GFDL")}}}}
        found = web_assets.search_commons("clap")
        self.assertEqual([(item["id"], item["author"]) for item in found], [("commons:2", "Ana")])

    def test_optional_providers_need_the_users_own_key(self):
        for name in ("pexels", "unsplash"):
            with self.assertRaisesRegex(web_assets.AssetError, "your own free key"):
                web_assets.SEARCHES[name]("clap")
        self.assertEqual(self.web.asked, [])
        self.set_env(PEXELS_API_KEY="mine")
        self.web.answers = {"api.pexels.com": {"photos": []}}
        self.assertEqual(web_assets.search_pexels("clap"), [])
        self.assertEqual(self.web.asked[0].get_header("Authorization"), "mine")

    def test_a_busy_server_is_retried_and_a_missing_page_is_not(self):
        for code, tries in ((503, web_assets.RETRIES), (404, 1)):
            del self.web.asked[:]
            self.web.answers = {"example.org": urllib.error.HTTPError(
                "https://example.org", code, "no", {}, None)}
            with self.assertRaises(web_assets.AssetError):
                web_assets.fetch("https://example.org/a", 100)
            self.assertEqual(len(self.web.asked), tries)

    def test_oversized_answers_are_refused(self):
        self.web.answers = {"example.org": b"x" * 101}
        with self.assertRaisesRegex(web_assets.AssetError, "larger"):
            web_assets.fetch("https://example.org/a", 100)


class LogoTests(WebCase):
    ICONS = [{"title": "Git", "hex": "F03C2E", "source": "https://git-scm.com/logos",
              "license": {"type": "CC-BY-3.0"}},
             {"title": "GitHub", "hex": "181717", "source": "https://github.com/logos"},
             {"title": "Rust", "hex": "000000", "source": "https://rust-lang.org",
              "license": {"type": "CC-BY-SA-4.0"}}]
    SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0"/></svg>'

    def test_only_a_logo_with_its_own_free_licence_is_used(self):
        self.web.answers = {"simple-icons.json": self.ICONS, "git.svg": self.SVG}
        record = self.library.get({"kind": "logo", "name": "git"})
        self.assertEqual(record["licence"], "CC BY 3.0")
        self.assertIn("trademark", web_assets.credits([record])[0])
        for name in ("github", "rust", "unknown"):
            self.assertIsNone(self.library.get({"kind": "logo", "name": name}), name)
        self.assertEqual(len(self.library.warnings), 3)

    def test_an_active_svg_is_refused(self):
        for body in (b'<svg><script>1</script><path d=""/></svg>',
                     b'<svg><path onload="x()" d=""/></svg>',
                     b'<svg><use href="https://x"/><path d=""/></svg>'):
            self.web.answers = {"simple-icons.json": self.ICONS, "git.svg": body}
            self.assertIsNone(self.library.get({"kind": "logo", "name": "git"}))

    def test_slugs_follow_simple_icons(self):
        for title, slug in (("Node.js", "nodedotjs"), ("C++", "cplusplus"),
                            ("Pokémon", "pokemon"), ("AT&T", "atandt")):
            self.assertEqual(web_assets._icon_slug(title), slug)


class EmojiTests(WebCase):
    def test_house_reactions_ship_with_the_package(self):
        for name in ("feu", "yeux", "fusee", "clap", "mind-blown"):
            record = self.library.get({"kind": "emoji", "name": web_assets.EMOJI[name]})
            self.assertTrue(record and self.library.path(record).is_file(), name)
        self.assertEqual(self.web.asked, [])
        self.assertIn("MIT", web_assets.credits([record])[0])


class AssetsCommandTests(WebCase):
    def write_plan(self, **hook):
        raw = minimal_plan(make_image(self.path("still.png")))
        raw["scenes"][0].update(hook)
        path = Path(self.path("plan.json"))
        path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        return str(path)

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["assets"] + list(args))
        return code, out.getvalue(), err.getvalue()

    @requires_ffmpeg
    def test_it_fetches_reports_and_then_works_offline(self):
        plan = self.write_plan(emoji="feu", web_image={"query": "old television",
                                                       "provider": "openverse"})
        self.web.answers = {"api.openverse.org": openverse(), "live.example.org": self.picture()}
        code, out, _ = self.run_cli(plan)
        self.assertEqual(code, cli.EXIT_OK)
        self.assertIn("2 of 2", out)
        self.assertIn("Zoé", out)
        self.web.answers = {}
        code, out, _ = self.run_cli(plan, "--offline", "--json")
        self.assertEqual((code, len(json.loads(out)["assets"])), (cli.EXIT_OK, 2))

    @requires_ffmpeg
    def test_a_missing_asset_is_an_error_here_and_only_a_warning_in_a_render(self):
        plan = self.write_plan(web_image={"query": "old television"})
        code, out, err = self.run_cli(plan, "--offline")
        self.assertEqual(code, cli.EXIT_ERROR)
        self.assertIn("0 of 1", out)
        self.assertIn("network is off", err)
