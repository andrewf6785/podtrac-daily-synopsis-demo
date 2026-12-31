"""Offline tests: the real SDK talks to a fake API on localhost, git to a local bare repo,
and the real rclone to a "onedrive:" remote that is really a local folder.

Run with: .venv/bin/python -m unittest -v   (from the setup folder)
"""
import datetime as dt
import io
import json
import os
import re
import subprocess
import tempfile
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import daily_synopsis as ds

DATE = dt.date(2026, 12, 31)
SRT = "1\r\n00:00:01,760 --> 00:00:03,840\r\n<i>Hello</i> there 42\r\n\r\n2\r\n00:00:04,000 --> 00:00:05,000\r\nbye\r\n"


class FakeAPI(BaseHTTPRequestHandler):
    calls, mode = [], ""

    def log_message(self, *args):
        pass

    def reply(self, body, kind="application/json"):
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(200)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_DELETE(self):
        self.reply({"id": "x", "type": "file_deleted"})

    def do_GET(self):
        file_id = self.path.split("/")[3].split("?")[0]
        if "/content" not in self.path:
            name = {"file_zip": "out.zip", "file_md": "readme.md"}[file_id]
            return self.reply({"id": file_id, "type": "file", "filename": name, "mime_type": "x",
                               "size_bytes": 1, "created_at": "2026-12-31T00:00:00Z", "downloadable": True})
        if file_id == "file_md":
            return self.reply(b"# Overall", "text/markdown")
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            for n, name in enumerate(ds.CATEGORIES, 1):
                archive.writestr(f"synopsis/{n}_{name.replace(' ', '_')}.md", f"# {name}")
        self.reply(buffer.getvalue(), "application/zip")

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["content-length"]))
        if self.path.startswith("/v1/files"):
            return self.reply({"id": "file_up", "type": "file", "filename": "synopsis.zip", "mime_type": "x",
                               "size_bytes": 1, "created_at": "2026-12-31T00:00:00Z", "downloadable": False})
        body = json.loads(raw)
        self.calls.append(body)
        text = json.dumps(body["messages"][0], ensure_ascii=False)
        stop, container = "end_turn", None
        if "Take notes for a colleague" in text:
            block = {"type": "text", "text": "notes"}
            if "badword" in text:
                stop, block["text"] = "refusal", ""
        else:
            container = {"id": "cont_1", "expires_at": "2027-01-01T00:00:00Z"}
            wants_zip = "Given the following podcasts" in text
            files = [{"type": "bash_code_execution_output", "file_id": "file_zip" if wants_zip else "file_md"}]
            if wants_zip and len(body["messages"]) == 1:
                stop, files = "pause_turn", []
            if self.mode == "no files":
                files = []
            block = {"type": "bash_code_execution_tool_result", "tool_use_id": "srvtoolu_1", "content": {
                "type": "bash_code_execution_result", "stdout": "", "stderr": "", "return_code": 0,
                "content": files}}
        usage = {"input_tokens": 1, "output_tokens": 1, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
        events = [
            {"type": "message_start", "message": {
                "id": "msg_1", "type": "message", "role": "assistant", "model": body["model"], "content": [],
                "stop_reason": None, "stop_sequence": None, "usage": usage, "container": container}},
            {"type": "content_block_start", "index": 0, "content_block": block},
            {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None, "container": container},
             "usage": usage},
            {"type": "message_stop"},
        ]
        self.reply("".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode(),
                   "text/event-stream")


class DailyRun(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.day = self.root / "podcasts" / f"srt_today_{DATE}"
        self.cloud = self.root / "cloud" / self.day.name
        self.day.parent.mkdir()
        (self.root / "podcasts" / "state.db").write_text("keep")
        self.remote = self.root / "remote.git"
        subprocess.run(["git", "init", "-q", "--bare", self.remote], check=True)
        server = ThreadingHTTPServer(("127.0.0.1", 0), FakeAPI)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        FakeAPI.calls, FakeAPI.mode = [], ""
        for patch in (
            mock.patch.dict(os.environ, {"ANTHROPIC_BASE_URL": f"http://127.0.0.1:{server.server_port}",
                                         "ANTHROPIC_API_KEY": "test", "NO_PROXY": "127.0.0.1",
                                         "RCLONE_CONFIG": str(self.root / "rclone.conf"),
                                         "RCLONE_CONFIG_ONEDRIVE_TYPE": "alias",
                                         "RCLONE_CONFIG_ONEDRIVE_REMOTE": str(self.root / "cloud")}),
            mock.patch.object(ds, "CONFIG_DIR", self.root / "config"),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.config = {**ds.DEFAULTS, "repo": "o/r", "remote": str(self.remote),
                       "podcasts_dir": str(self.root / "podcasts"), "settle_seconds": 0}
        self.synopsis = self.root / "podcasts" / "synopsis"

    def add(self, name, text=SRT):
        path = self.cloud / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def run_day(self, wait=False):
        return ds.run(DATE, self.config, wait=wait)

    def pushed(self, *args):
        return subprocess.run(["git", "--git-dir", self.remote, "-c", "core.quotepath=off", *args],
                              capture_output=True, text=True, check=True).stdout

    def test_small_day_is_two_calls_and_cleans_up(self):
        self.add("a.srt")
        self.add("nested/b.SRT")
        self.add("nested/notes.txt")
        self.assertEqual(self.run_day(), 0)
        self.assertTrue(self.day.is_dir())
        self.assertEqual([p for p in self.day.rglob("*") if p.is_file()], [])
        self.assertEqual({p.name for p in self.cloud.rglob("*") if p.is_file()},
                         {"notes.txt"})
        self.assertEqual({p.name for p in self.synopsis.iterdir()},
                         {*ds.CATEGORIES, "readme.md", "podtrac_logo.png"})
        self.assertTrue((self.root / "podcasts" / "state.db").exists())
        first, resumed, last = FakeAPI.calls
        self.assertIn(ds.SYNOPSIS_PROMPT, first["messages"][0]["content"])
        self.assertIn("=== a.srt ===\nHello there 42 bye", first["messages"][0]["content"])
        self.assertEqual(resumed["container"], "cont_1")
        self.assertEqual(last["messages"][0]["content"][1], {"type": "container_upload", "file_id": "file_up"})
        for call in FakeAPI.calls:
            self.assertIn(ds.READER_RULE, call["system"])
            self.assertEqual((call["model"], call["output_config"], call["tools"]),
                             ("claude-haiku-5-5", {"effort": "low"}, ds.CODE_EXECUTION))
        files = self.pushed("ls-tree", "-r", "--name-only", "December-31-Thursday-2026").splitlines()
        self.assertEqual(len(files), 12)
        self.assertIn("synopsis/Entertainment, celebrity and gossip/readme.md", files)

    def test_every_link_and_image_resolves(self):
        self.add("a.srt")
        self.run_day()
        from urllib.parse import unquote
        pages = list(self.synopsis.rglob("readme.md"))
        self.assertEqual(len(pages), 11)
        for page in pages:
            targets = re.findall(r'\]\(([^)]+)\)|src="([^"]+)"', page.read_text())
            self.assertGreaterEqual(len(targets), 2)
            for target in filter(lambda t: not t.startswith("http"), (a or b for a, b in targets)):
                self.assertTrue((page.parent / unquote(target)).is_file(), target)

    def test_pages_branch_holds_the_newest_day(self):
        self.add("a.srt")
        self.run_day()
        files = self.pushed("ls-tree", "-r", "--name-only", "gh-pages").splitlines()
        self.assertEqual(set(files), {"_config.yml", *ds.PAGES})
        self.assertIn("with_frontmatter: true", self.pushed("show", "gh-pages:_config.yml"))
        home = self.pushed("show", "gh-pages:readme.md")
        self.assertIn("(True%20Crime/)", home)
        self.assertNotIn("readme.md", home)
        self.assertIn("(True%20Crime/readme.md)", (self.synopsis / "readme.md").read_text())

    def test_contact_logo_date_and_links_come_before_the_text(self):
        self.add("a.srt")
        self.run_day()
        for page, link, text in (("readme.md", "- [Comedy]", "# Overall"),
                                 ("Comedy/readme.md", "[Back to the main", "# Comedy")):
            for content in ((self.synopsis / page).read_text(), self.pushed("show", f"gh-pages:{page}")):
                spots = [content.index(s) for s in (">Contact Us</a>", "<img", "**Thursday, December 31, 2026**", link, text)]
                self.assertEqual(spots, sorted(spots))

    def test_large_day_is_split_and_a_declined_show_is_isolated(self):
        self.config["part_chars"] = 60
        for n in range(6):
            self.add(f"{n}.srt", SRT.replace("42", "badword" if n == 3 else str(n)))
        self.assertEqual(self.run_day(), 0)
        notes = [c for c in FakeAPI.calls if "Take notes" in str(c["messages"][0])]
        self.assertTrue(all("tools" not in c for c in notes))
        alone = [c for c in notes if "badword" in str(c) and str(c).count(".srt ===") == 1]
        self.assertEqual(len(alone), 1)

    def test_failed_push_keeps_everything_and_rerun_costs_nothing(self):
        self.add("a.srt")
        self.config["remote"] = str(self.root / "missing.git")
        with self.assertRaises(RuntimeError):
            self.run_day()
        self.assertTrue((self.day / "a.srt").exists())
        self.assertTrue((self.cloud / "a.srt").exists())
        paid = len(FakeAPI.calls)
        self.config["remote"] = str(self.remote)
        self.assertEqual(self.run_day(), 0)
        self.assertEqual(len(FakeAPI.calls), paid)

    def test_missing_file_fails_without_deleting(self):
        self.add("a.srt")
        FakeAPI.mode = "no files"
        with self.assertRaises(ds.Unfinished):
            self.run_day()
        self.assertTrue((self.day / "a.srt").exists())

    def test_second_delivery_adds_a_commit_and_other_days_stay(self):
        self.add("a.srt")
        self.run_day()
        self.add("late.srt", SRT.replace("42", "43"))
        with mock.patch.object(ds, "CONTACT_URL", "https://example.com"):  # any changed output
            self.run_day()
        branch = ds.branch_name(DATE)
        self.assertEqual(self.pushed("rev-list", "--count", branch).strip(), "2")

    def test_waits_for_files_that_arrive_late(self):
        timer = threading.Timer(1.5, self.add, ["late.srt"])
        timer.start()
        self.assertEqual(self.run_day(wait=True), 0)
        self.assertIn("late.srt", str(FakeAPI.calls[0]["messages"]))

    def test_cloud_files_added_or_replaced_during_the_run_stay(self):
        for name in ("used é, 1.srt", "replaced.srt", "#odd name.srt"):
            self.add(name)
        real = ds.publish

        def publish(*args):
            real(*args)
            self.add("replaced.srt", SRT + "\nnewer")
            self.add("server2/new.srt")
        with mock.patch.object(ds, "publish", publish):
            self.assertEqual(self.run_day(), 0)
        self.assertEqual({p.name for p in self.cloud.rglob("*.srt")}, {"replaced.srt", "new.srt"})

    def test_failed_cloud_delete_does_not_fail_the_day(self):
        self.add("a.srt")
        real = ds.rclone
        def broken(*args):
            return subprocess.CompletedProcess(args, 1, "", "no access") if args[0] == "delete" else real(*args)
        with mock.patch.object(ds, "rclone", broken):
            self.assertEqual(self.run_day(), 0)
        self.assertTrue((self.cloud / "a.srt").exists())

    def test_same_file_name_from_two_servers(self):
        self.add("server1/show.srt")
        self.add("server2/show.srt", SRT.replace("42", "43"))
        self.assertEqual(self.run_day(), 0)
        sent = FakeAPI.calls[0]["messages"][0]["content"]
        self.assertIn("=== show.srt ===\nHello there 42", sent)
        self.assertIn("=== show_1.srt ===\nHello there 43", sent)
        self.assertEqual(list(self.cloud.rglob("*.srt")), [])
        self.assertEqual(list(self.day.iterdir()), [])

    def test_names_stay_put_when_a_failed_run_is_repeated(self):
        self.add("b/show.srt")
        self.add("c/show.srt", SRT.replace("42", "43"))
        self.add("c/show_1.srt", SRT.replace("42", "44"))
        ds.pull(self.day, self.config)
        first = ds.collect(self.day)
        self.assertEqual(first, {"show.srt": "b/show.srt", "show_1.srt": "c/show.srt", "show_1_1.srt": "c/show_1.srt"})
        self.add("a/show.srt", SRT.replace("42", "45"))   # sorts first, arrives last
        self.add("b/show.srt", SRT.replace("42", "4600"))  # replaced by a newer version
        ds.pull(self.day, self.config)
        self.assertEqual(ds.collect(self.day), {**first, "show_2.srt": "a/show.srt"})
        texts = {p.name: ds.clean_srt(p.read_bytes()) for p in ds.find_transcripts(self.day)}
        self.assertEqual({n: t.split()[2] for n, t in texts.items()},
                         {"show.srt": "4600", "show_1.srt": "43", "show_1_1.srt": "44", "show_2.srt": "45"})

    def test_nightly_run_without_rclone_or_sign_in_says_what_to_do(self):
        ds.ensure_cloud(self.config, ask=False)
        with self.assertRaisesRegex(RuntimeError, "--cloud"):
            ds.ensure_cloud({**self.config, "cloud": "other:"}, ask=False)
        with mock.patch.dict(os.environ, {"PATH": ""}), self.assertRaisesRegex(RuntimeError, "install.sh"):
            ds.ensure_cloud(self.config, ask=False)

    def test_sign_in_is_offered_when_a_person_is_there(self):
        with mock.patch("builtins.input") as asked:
            (self.root / "cloud").mkdir()
            ds.ensure_cloud(self.config, ask=True)
            asked.assert_not_called()
            real, commands = subprocess.run, []
            def fake(command, **options):
                if command[1] == "config":
                    commands.append(command)
                    return subprocess.CompletedProcess(command, 0, "", "")
                return real(command, **options)
            with mock.patch.object(subprocess, "run", fake), self.assertRaises(RuntimeError):
                ds.ensure_cloud({**self.config, "cloud": "other:"}, ask=True)
        asked.assert_called_once()
        self.assertEqual([c[1:4] for c in commands],
                         [["config", "create", "other"], ["config", "reconnect", "other:"]])

    def test_gives_up_when_nothing_arrives(self):
        self.config["max_wait_seconds"] = 1
        with self.assertRaises(RuntimeError):
            self.run_day(wait=True)

    def test_long_transcript_is_split_without_loss(self):
        parts = ds.make_parts([("a", "x" * 250), ("b", "y" * 40)], 100)
        self.assertTrue(all(sum(len(t) for _, t in p) <= 100 for p in parts))
        self.assertEqual(sum(len(t) for p in parts for _, t in p), 290)


if __name__ == "__main__":
    unittest.main()
