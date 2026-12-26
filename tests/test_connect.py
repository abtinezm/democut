"""``connect``: the right lines in the right file, and nothing else touched."""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from democut import cli, connect
from democut.connect import CLIENTS, ConnectError, Machine
from tests.mcp_client import StdioClient

ENTRY = {"command": "/py", "args": ["-m", "democut", "mcp"], "env": {"A": "b\\c"}}


class _Case(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="democut home é "))
        self.addCleanup(shutil.rmtree, str(self.home), True)
        self.said = []

    def machine(self, os_name="darwin", **env):
        return Machine(os_name, self.home, env)

    def windows(self):
        return self.machine("win32", APPDATA=str(self.home / "AppData" / "Roaming"),
                            LOCALAPPDATA=str(self.home / "AppData" / "Local"))

    def run_for(self, name, machine=None, **more):
        self.said = []
        return connect.run(name, machine=machine or self.machine(), say=self.said.append, **more)


class Places(_Case):
    def where(self, name, machine):
        return [path.relative_to(self.home).as_posix()
                for path in CLIENTS[name].places(machine)]

    def test_each_system(self):
        roaming = "AppData/Roaming/"
        for name, mac, windows, linux in (
                ("claude-desktop", "Library/Application Support/Claude/claude_desktop_config.json",
                 roaming + "Claude/claude_desktop_config.json",
                 ".config/Claude/claude_desktop_config.json"),
                ("claude-code", ".claude.json", ".claude.json", ".claude.json"),
                ("cursor", ".cursor/mcp.json", ".cursor/mcp.json", ".cursor/mcp.json"),
                ("vscode", "Library/Application Support/Code/User/mcp.json",
                 roaming + "Code/User/mcp.json", ".config/Code/User/mcp.json"),
                ("codex", ".codex/config.toml", ".codex/config.toml", ".codex/config.toml"),
                ("zed", ".config/zed/settings.json", roaming + "Zed/settings.json",
                 ".config/zed/settings.json"),
                ("lmstudio", ".lmstudio/mcp.json", ".lmstudio/mcp.json", ".lmstudio/mcp.json")):
            for machine, wanted in ((self.machine(), mac), (self.windows(), windows),
                                    (self.machine("linux"), linux)):
                self.assertEqual(self.where(name, machine), [wanted], name)

    def test_windsurf_writes_to_each_version_that_is_there(self):
        both = [".codeium/windsurf/mcp_config.json", ".config/devin/mcp_config.json"]
        self.assertEqual(self.where("windsurf", self.machine()), both)
        self.assertEqual(self.where("windsurf", self.windows())[1],
                         "AppData/Roaming/devin/mcp_config.json")
        for path in both:
            (self.home / path).parent.mkdir(parents=True)
            (self.home / path).write_text("{}", encoding="utf-8")
        self.assertEqual(self.run_for("windsurf", install=True), 0)
        for path in both:
            self.assertIn("democut", (self.home / path).read_text(encoding="utf-8"))

    def test_claude_desktop_from_the_windows_store_reads_its_own_copy(self):
        machine = self.windows()
        store = (machine.local / "Packages" / "Claude_pzs8sxrjxfjjc" / "LocalCache" / "Roaming"
                 / "Claude")
        store.mkdir(parents=True)
        self.assertEqual(connect.targets(CLIENTS["claude-desktop"], machine),
                         [store / "claude_desktop_config.json"])

    def test_variables_that_move_a_folder(self):
        self.assertEqual(self.where("codex", self.machine(CODEX_HOME=str(self.home / "x"))),
                         ["x/config.toml"])
        self.assertEqual(self.where("claude-code", self.machine(
            CLAUDE_CONFIG_DIR=str(self.home / "y"))), ["y/.claude.json"])

    def test_one_project_only(self):
        for name, wanted in (("claude-code", ".mcp.json"), ("cursor", ".cursor/mcp.json"),
                             ("vscode", ".vscode/mcp.json"), ("codex", ".codex/config.toml")):
            self.run_for(name, install=True, folder=self.home)
            self.assertTrue((self.home / wanted).is_file(), name)
        with self.assertRaises(ConnectError):
            self.run_for("claude-desktop", folder=self.home)


class Lines(_Case):
    def test_each_client_gets_its_own_words(self):
        for name, client in CLIENTS.items():
            local = connect.entry(client)
            self.assertEqual(local["args"], ["-m", "democut", "mcp"])
            self.assertTrue(Path(local["command"]).is_absolute())
            self.assertTrue((Path(local["env"]["PYTHONPATH"]) / "democut").is_dir())
            if client.remote:
                far = connect.entry(client, "T0KEN")
                self.assertEqual(far[client.remote], connect.URL)
                self.assertIn("Bearer T0KEN", json.dumps(far))
        self.assertEqual(connect.entry(CLIENTS["vscode"])["type"], "stdio")
        self.assertEqual(connect.entry(CLIENTS["windsurf"], "t")["serverUrl"], connect.URL)
        self.assertIn("http_headers", connect.entry(CLIENTS["codex"], "t"))
        with self.assertRaises(ConnectError):
            connect.entry(CLIENTS["claude-desktop"], "t")

    def test_the_command_that_is_written_starts_a_server(self):
        self.run_for("cursor", install=True)
        read = json.loads((self.home / ".cursor" / "mcp.json").read_text(encoding="utf-8"))
        given = read["mcpServers"]["democut"]
        client = StdioClient(self.home / "projects", command=[given["command"]] + given["args"],
                             env=given["env"])
        self.assertEqual(client.open()["serverInfo"]["name"], "democut")
        self.assertEqual(client.close(), 0)

    def test_the_command_line_knows_the_same_clients(self):
        parser = cli.build_parser()
        for name in CLIENTS:
            self.assertEqual(parser.parse_args(["connect", name]).client, name)

    def test_without_write_nothing_is_written(self):
        for name in CLIENTS:
            self.assertEqual(self.run_for(name), 0)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_the_suggested_command_writes_what_was_shown(self):
        self.run_for("cursor", token="t", url="http://127.0.0.1:5000/mcp", folder=self.home)
        self.assertIn('connect cursor --http --port 5000 --project "%s" --write' % self.home,
                      "\n".join(self.said))
        self.run_for("cursor", token="t")
        self.assertIn("connect cursor --http --write", "\n".join(self.said))


class Json(_Case):
    def edit(self, text, section="mcpServers"):
        return connect._json_with(text, section, ENTRY)

    def test_whatever_the_file_looks_like(self):
        for text in ("", "\n", "{}", "{ }", "{\n}\n", '{"a": 1}', '{"mcpServers": {}}',
                     '{"mcpServers": {"x": {"command": "y"}}, "z": [1, {"b": null}]}',
                     '{\n\t"mcpServers": {\n\t\t"x": {},\n\t},\n}\n',
                     '// mine\n{\n  /* here */ "k": "// no", // yes\n  "mcpServers": { // all\n'
                     '    "x": {"url": "http://a/*b*/"}, // last\n  },\n}\n// end\n',
                     '{"mcpServers": {"democut": {"command": "old"}, "x": {}}}',
                     '{"mcpServers": {"x": {}, "democut": {"command": "old"}}}'):
            made = self.edit(text)
            read = connect._Json(made).value
            self.assertEqual(read["mcpServers"]["democut"], ENTRY, text)
            before = connect._Json(text).value if text.strip() else {}
            before.get("mcpServers", {}).pop("democut", None)
            read["mcpServers"].pop("democut")
            self.assertEqual(read, dict({"mcpServers": {}}, **before), text)
            for comment in re.findall(r"// (?:mine|yes|all|last|end)|/\* here \*/", text):
                self.assertIn(comment, made)
            self.assertEqual(self.edit(made), made)     # once more changes nothing

    def test_a_plain_file_stays_plain_json(self):
        json.loads(self.edit('{\n  "a": 1\n}'))
        json.loads(self.edit('{"mcpServers": {"x": {}}}'))

    def test_what_cannot_be_read_is_left_alone(self):
        path = self.home / ".cursor" / "mcp.json"
        path.parent.mkdir()
        for text in ('{"a": }', "[1]", '{"mcpServers": []}', '{"a": 1} x', "{'a': 1}"):
            path.write_text(text, encoding="utf-8")
            with self.assertRaises(ConnectError):
                self.run_for("cursor", install=True)
            self.assertEqual(path.read_text(encoding="utf-8"), text)
        self.assertEqual(len(list(path.parent.iterdir())), 1)


class Toml(_Case):
    KEPT = ('model = "x" # mine\n\n[mcp_servers.other]\ncommand = "y"\n\n[profiles.a]\n'
            'text = """\n[mcp_servers.democut]\nnot a table\n"""\n')

    def test_added_then_replaced(self):
        made = connect._toml_with(self.KEPT, ENTRY)
        self.assertTrue(made.startswith(self.KEPT))
        self.assertIn('[mcp_servers.democut.env]\nA = "b\\\\c"\n', made)
        self.assertEqual(connect._toml_with(made, ENTRY), made)
        moved = "[mcp_servers.democut]\ncommand = 'old'\n[mcp_servers.democut.env]\nX = '1'\n\n"
        after = "# about b\n[profiles.b]\n" + self.KEPT.split("\n\n", 1)[1]
        again = connect._toml_with(moved + after, ENTRY)
        self.assertNotIn("old", again)
        self.assertNotIn("X = ", again)
        self.assertTrue(again.endswith(after))

    def test_the_form_it_cannot_edit(self):
        for text in ('mcp_servers = {a = {command = "b"}}\n', 'mcp_servers.democut.command = "x"\n',
                     '[mcp_servers]\ndemocut = {command = "x"}\n', 'a = """\nopen\n'):
            with self.assertRaises(ConnectError):
                connect._toml_with(text, ENTRY)


class Writing(_Case):
    def setUp(self):
        super().setUp()
        self.path = self.home / ".cursor" / "mcp.json"
        self.path.parent.mkdir()

    def backups(self):
        return [path for path in self.path.parent.iterdir() if "backup" in path.name]

    def test_the_change_is_shown_and_the_old_file_kept(self):
        old = '{\r\n  "mcpServers": {\r\n    "x": {"env": {"KEY": "hunter2hunter2"}}\r\n  }\r\n}\r\n'
        self.path.write_bytes(old.encode("utf-8"))
        os.chmod(str(self.path), 0o600)
        self.assertEqual(self.run_for("cursor", install=True), 0)
        self.assertEqual(self.backups()[0].read_bytes(), old.encode("utf-8"))
        made = self.path.read_bytes().decode("utf-8")
        self.assertEqual(made.count("\n"), made.count("\r\n"))
        self.assertIn("hunter2hunter2", made)
        shown = "\n".join(self.said)
        self.assertIn('+    "democut": {', shown)
        self.assertNotIn("hunter2", shown)
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(self.run_for("cursor", install=True), 0)
        self.assertIn("already connected", self.said[0])
        self.assertEqual(len(self.backups()), 1)

    def test_no_means_no(self):
        self.path.write_text("{}", encoding="utf-8")
        self.assertEqual(self.run_for("cursor", install=True, agreed=lambda: False), 1)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{}")

    def test_repeated_writes_keep_every_backup(self):
        self.path.write_text("{}", encoding="utf-8")
        with mock.patch.object(connect.datetime, "datetime") as clock:
            clock.now.return_value.strftime.return_value = "20261223-120000"
            for value in ("one", "two", "three"):
                connect.write(connect.change(CLIENTS["cursor"], self.path, {"command": value}))
        self.assertEqual(len(self.backups()), 3)
        originals = [path.read_text(encoding="utf-8") for path in self.backups()]
        self.assertIn("{}", originals)
        for value in ("one", "two"):
            self.assertTrue(any('"command": "' + value + '"' in text for text in originals))

    def test_a_link_to_a_dotfile_stays_a_link(self):
        real = self.home / "dotfiles.json"
        real.write_text("{}", encoding="utf-8")
        try:
            self.path.symlink_to(real)
        except OSError:
            self.skipTest("links need a privilege here")
        self.run_for("cursor", install=True)
        self.assertTrue(self.path.is_symlink())
        self.assertIn("democut", real.read_text(encoding="utf-8"))

    def test_there_is_no_file_for_an_unknown_client(self):
        with self.assertRaises(ConnectError):
            self.run_for("generic", install=True)


if __name__ == "__main__":
    unittest.main()
