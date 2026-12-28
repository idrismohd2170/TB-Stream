"""Run with: python -m unittest -v
The playback test needs mpv and ffmpeg and is skipped without them.
"""
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import tbstream


def video(file_id, name, **extra):
    return {"id": file_id, "name": f"Show/{name}", "short_name": name, "size": 10**9,
            "mimetype": "video/mp4", **extra}


class MockTorBox(BaseHTTPRequestHandler):
    clip = b""
    requests = []

    def log_message(self, *args):
        pass

    def reply(self, status, body, headers=()):
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        query = dict(urllib.parse.parse_qsl(url.query))
        MockTorBox.requests.append((url.path, query))
        base = f"http://127.0.0.1:{self.server.server_port}"
        if url.path.startswith("/cdn/"):
            if url.path.endswith("/3"):
                return self.reply(200, b"1\n00:00:00,000 --> 00:00:05,000\nhello\n")
            return self.reply(200, self.clip)
        if self.headers.get("Authorization") != "Bearer good":
            return self.reply(403, b'{"success":false,"detail":"Bad token"}')
        data = []
        if url.path == "/torrents/mylist":
            data = [{"id": 7, "name": "Show", "download_present": True, "created_at": "2026-01-01",
                     "files": [video(2, "Show.S01E10.mp4"), video(1, "Show.S01E02.mp4"),
                               video(3, "Show.S01E02.en.srt", mimetype="text/plain"),
                               video(4, "sample.mp4", size=1000)]},
                    {"id": 8, "name": "Still downloading", "download_present": False,
                     "files": [video(1, "a.mp4")]}]
        elif url.path == "/usenet/mylist":
            return self.reply(403, b'{"success":false,"detail":"Plan has no usenet"}')
        elif url.path.endswith("/requestdl"):
            data = f"{base}/cdn/{query['file_id']}"
        elif url.path == "/user/me":
            data = {}
        self.reply(200, json.dumps({"success": True, "data": data}).encode())


def serve(handler, port=0):
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["TBSTREAM_DATA"] = self.tmp.name
        os.environ.pop("TORBOX_API_KEY", None)
        MockTorBox.requests = []
        self.mock = serve(MockTorBox)
        tbstream.API_BASE = f"http://127.0.0.1:{self.mock.server_port}"
        self.server = serve(tbstream.Handler)
        self.app = tbstream.Handler.app = tbstream.App(self.server.server_port)
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.app.stop_player()
        for server in (self.server, self.mock):
            server.shutdown()
            server.server_close()
        self.tmp.cleanup()

    def call(self, path, body=None, headers=None):
        if headers is None:
            headers = {"X-TBStream": "1"}
        data = None if body is None else json.dumps(body).encode()
        try:
            with urllib.request.urlopen(urllib.request.Request(
                    self.base + path, data=data, headers=headers)) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as err:
            return err.code, err.read()


class AppTest(Base):
    def test_key_is_checked_saved_and_never_returned(self):
        self.assertEqual(self.call("/api/key", {"api_key": "wrong"})[0], 502)
        self.assertEqual(self.app.api_key, "")
        self.assertEqual(self.call("/api/key", {"api_key": "good"})[0], 200)
        self.assertEqual(self.app.api_key, "good")
        for path in ("/api/status", "/api/library"):
            self.assertNotIn(b'"good"', self.call(path)[1])
        if os.name != "nt":
            mode = (Path(self.tmp.name) / "config.json").stat().st_mode & 0o777
            self.assertEqual(mode, 0o600)

    def test_library_filters_sorts_and_survives_one_failing_source(self):
        self.app.config["api_key"] = "good"
        status, body = self.call("/api/library")
        data = json.loads(body)
        self.assertEqual(status, 200)
        self.assertEqual([i["name"] for i in data["items"]], ["Show"])
        files = data["items"][0]["files"]
        self.assertEqual([f["id"] for f in files], [1, 2])  # E02 before E10, sample dropped
        self.assertEqual([s["id"] for s in files[0]["subs"]], [3])
        self.assertEqual(files[1]["subs"], [])
        self.assertIn("usenet: Plan has no usenet", data["errors"])

    def test_rejects_cross_site_requests(self):
        self.assertEqual(self.call("/api/key", {"api_key": "good"}, headers={})[0], 403)
        self.assertEqual(self.call("/api/status", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.call("/stream/guess/t/7/1")[0], 404)
        self.assertEqual(self.call("/catalog.js")[0], 200)

    def test_watched_toggle_rejects_path_tricks(self):
        self.assertEqual(self.call("/api/watched", {"key": "../../x", "watched": True})[0], 400)
        self.assertEqual(self.call("/api/watched", {"key": "t-7-1", "watched": True})[0], 200)
        self.assertTrue(self.app.progress()["t-7-1"]["watched"])
        self.call("/api/watched", {"key": "t-7-1", "watched": False})
        self.assertEqual(self.app.progress(), {})

    def test_usenet_and_web_use_their_own_id_names(self):
        client = tbstream.TorBox("good")
        for kind, name in (("u", "usenet_id"), ("w", "web_id"), ("t", "torrent_id")):
            client.download_link(kind, 5, 1)
            self.assertEqual(MockTorBox.requests[-1][1][name], "5")

    def test_removed_downloads_are_not_listed(self):
        files = [video(1, "a.mp4")]
        gone = {"id": 1, "download_present": False, "download_finished": True, "files": files}
        self.assertIsNone(tbstream.build_item("t", gone))
        self.assertIsNotNone(tbstream.build_item("t", {"id": 1, "download_finished": True, "files": files}))

    def test_mpv_args_must_be_a_list(self):
        (Path(self.tmp.name) / "config.json").write_text('{"mpv_args": "--fs"}', encoding="utf-8")
        with self.assertRaises(SystemExit):
            tbstream.App(1)

    def test_subtitle_matching(self):
        def f(name):
            return {"name": f"Pack/{name}", "short_name": name.rsplit("/", 1)[-1]}
        subs = [f("S01.E02.eng.srt"), f("1x03.srt"), f("11.srt"), f("Subs/1/English.srt")]
        names = lambda video: [s["name"][5:] for s in tbstream.match_subs(f(video), subs, 3)]
        self.assertEqual(names("Show.S01E02.mkv"), ["S01.E02.eng.srt"])
        self.assertEqual(names("Show.S01E03.mkv"), ["1x03.srt"])
        self.assertEqual(names("1.mkv"), ["Subs/1/English.srt"])

    def test_broken_config_stops_instead_of_being_overwritten(self):
        path = Path(self.tmp.name) / "config.json"
        path.write_text(r'{"mpv_path": "C:\Tools\mpv.exe",}', encoding="utf-8")
        with self.assertRaises(SystemExit):
            tbstream.App(1)
        path.write_text('\ufeff{"api_key": "good"}', encoding="utf-8")
        self.assertEqual(tbstream.App(1).api_key, "good")

    def test_partial_load_warning_survives_reload(self):
        self.app.config["api_key"] = "good"
        self.call("/api/library")
        self.assertTrue(json.loads(self.call("/api/library")[1])["errors"])


@unittest.skipUnless(shutil.which("mpv") and shutil.which("ffmpeg"), "needs mpv and ffmpeg")
class PlaybackTest(Base):
    """Real mpv against the mock: redirect, subtitles, progress and resume."""

    def test_play_saves_progress_and_resumes(self):
        clip = Path(self.tmp.name) / "clip.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=d=60:s=160x90:r=10",
                        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(clip)], check=True)
        MockTorBox.clip = clip.read_bytes()
        log = Path(self.tmp.name) / "mpv.log"
        self.app.config.update(api_key="good", mpv_args=[
            "--vo=null", "--ao=null", "--no-config", "--no-terminal", f"--log-file={log}"])
        progress = Path(self.tmp.name) / "progress" / "t-7-1.json"
        progress.write_text(json.dumps({"position": 30, "duration": 60, "watched": False}))

        self.assertEqual(self.call("/api/play", {"kind": "t", "id": 7, "file_id": 1})[0], 200)
        deadline = time.time() + 20
        saved = {}
        while time.time() < deadline and saved.get("position", 0) <= 31:
            time.sleep(0.5)
            saved = tbstream.read_json(progress, {})
        self.assertGreater(saved.get("position", 0), 31, "did not resume from 30s and save")
        self.assertIn("/cdn/1", [r[0] for r in MockTorBox.requests])
        self.assertIn("/cdn/3", [r[0] for r in MockTorBox.requests], "subtitle not loaded")
        time.sleep(6)  # let the periodic save run again
        self.app.stop_player()
        self.assertNotIn("Lua error", log.read_text(errors="replace"))

    def test_cut_off_stream_is_not_marked_watched(self):
        clip = Path(self.tmp.name) / "clip.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=d=60:s=160x90:r=10",
                        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(clip)], check=True)
        data = clip.read_bytes()
        MockTorBox.clip = data[:len(data) // 2]  # header says 60s, the data stops half way
        self.app.config.update(api_key="good",
                               mpv_args=["--vo=null", "--ao=null", "--no-config", "--no-terminal"])
        self.app.play("t", 7, 2)  # last file, so mpv exits at its end
        self.app.player.wait(timeout=90)
        saved = self.app.progress()["t-7-2"]
        self.assertFalse(saved["watched"])
        self.assertGreater(saved["position"], 10)


if __name__ == "__main__":
    unittest.main()
