#!/usr/bin/env python3
"""TB-Stream: browse your TorBox library and play it in mpv. Standard library only."""
import argparse
import http.client
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
API_BASE = "https://api.torbox.app/v1/api"
# kind -> (API section, name of the id parameter in requestdl)
KINDS = {"t": ("torrents", "torrent_id"), "u": ("usenet", "usenet_id"), "w": ("webdl", "web_id")}
VIDEO_EXT = {".mkv", ".mp4", ".m4v", ".avi", ".mov", ".webm", ".ts", ".m2ts", ".wmv", ".flv",
             ".mpg", ".mpeg", ".ogv", ".3gp", ".vob", ".iso"}
SUB_EXT = {".srt", ".ass", ".ssa", ".vtt", ".sub"}
EPISODE_RE = re.compile(r"s(\d{1,2})[ ._-]?e(\d{1,3})|(?<![a-z\d])(\d{1,2})x(\d{2,3})(?![a-z\d])", re.I)
PAGE_SIZE = 1000


class TorBoxError(Exception):
    pass


# ---------------------------------------------------------------- local state

def data_dir():
    custom = os.environ.get("TBSTREAM_DATA")
    path = Path(custom) if custom else Path.home() / ".tbstream"
    (path / "progress").mkdir(parents=True, exist_ok=True)
    return path


def read_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def load_config(path):
    """A typo must stop the app: silently starting empty would overwrite the file later."""
    if not path.exists():
        return {}
    try:
        config = json.loads(path.read_text(encoding="utf-8-sig"))  # Notepad may add a BOM
        if not isinstance(config, dict):
            problem = "it is not a JSON object"
        elif not isinstance(config.get("mpv_args", []), list):
            problem = 'mpv_args must be a list, like ["--fullscreen"]'
        else:
            return config
    except (OSError, ValueError) as err:
        problem = str(err)
    sys.exit(f"Cannot read {path}: {problem}. Fix or delete the file. "
             "In Windows paths write \\\\ instead of \\.")


def write_private(path, text):
    """Write a file only the current user can read (POSIX); Windows relies on the profile ACL.
    The old file stays whole until the new one is complete."""
    temp = f"{path}.tmp"
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(temp, path)


# ---------------------------------------------------------------- TorBox API

class TorBox:
    def __init__(self, api_key):
        self.api_key = api_key

    def get(self, path, **params):
        url = f"{API_BASE}/{path}?{urllib.parse.urlencode(params)}"
        request = urllib.request.Request(url, headers={
            "Authorization": f"Bearer {self.api_key}",
            "User-Agent": "TB-Stream/1.0",
        })
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                body = json.load(response)
        except urllib.error.HTTPError as err:
            try:
                detail = json.load(err).get("detail")
            except (ValueError, AttributeError):
                detail = None
            raise TorBoxError(detail or f"TorBox answered HTTP {err.code}") from None
        except (urllib.error.URLError, http.client.HTTPException, OSError) as err:
            raise TorBoxError(f"Cannot reach TorBox: {getattr(err, 'reason', err)}") from None
        except ValueError:
            raise TorBoxError("TorBox sent a reply that is not JSON") from None
        if not isinstance(body, dict):
            raise TorBoxError("TorBox sent an unexpected reply")
        if not body.get("success"):
            raise TorBoxError(body.get("detail") or body.get("error") or "TorBox request failed")
        return body.get("data")

    def mylist(self, kind, fresh=False):
        section = KINDS[kind][0]
        items, offset = [], 0
        while True:
            params = {"offset": offset, "limit": PAGE_SIZE}
            if fresh:
                params["bypass_cache"] = "true"
            page = self.get(f"{section}/mylist", **params) or []
            items += page
            if len(page) < PAGE_SIZE:
                return items
            offset += PAGE_SIZE

    def download_link(self, kind, item_id, file_id):
        section, id_name = KINDS[kind]
        # requestdl authenticates with ?token= rather than only the header.
        link = self.get(f"{section}/requestdl", token=self.api_key,
                        file_id=file_id, **{id_name: item_id})
        if not isinstance(link, str) or not link.startswith(("https://", "http://")):
            raise TorBoxError("TorBox did not return a download link")
        return link


# ---------------------------------------------------------------- library

def natural_key(text):
    return [int(p) if p.isdigit() else p.casefold() for p in re.split(r"(\d+)", text)]


def file_name(f):
    return f.get("short_name") or str(f.get("name") or "").rsplit("/", 1)[-1]


def ext_of(f):
    return os.path.splitext(file_name(f))[1].lower()


def is_video(f):
    ext = ext_of(f)
    if ext in SUB_EXT:
        return False
    return ext in VIDEO_EXT or str(f.get("mimetype") or "").startswith("video/")


def is_sample(f):
    return "sample" in file_name(f).lower() and (f.get("size") or 0) < 300 * 1024 * 1024


def episode_of(text):
    found = list(EPISODE_RE.finditer(text))
    return tuple(int(g) for g in found[-1].groups() if g) if found else None


def match_subs(video, subs, video_count):
    """External subtitle files that belong to this video."""
    if video_count == 1:
        return subs
    stem = os.path.splitext(file_name(video))[0].lower()
    episode = episode_of(stem)
    found = []
    for sub in subs:
        full = str(sub.get("name") or file_name(sub)).lower()
        # "Show.S01E02.en.srt" or "Subs/Show.S01E02/English.srt", but not "11.srt" for "1.mkv".
        named = any(part == stem or part.startswith((stem + ".", stem + "_", stem + "-"))
                    for part in full.split("/"))
        if named or (episode and episode_of(full) == episode):
            found.append(sub)
    return found


def build_item(kind, raw):
    """Turn a mylist entry into what the app needs, or None if nothing is playable yet."""
    # "present" means the files are still on TorBox; "finished" stays true after they are gone.
    present = raw.get("download_present")
    if not (raw.get("download_finished") if present is None else present):
        return None
    files = raw.get("files") or []
    videos = [f for f in files if is_video(f)]
    videos = [f for f in videos if not is_sample(f)] or videos
    if not videos:
        return None
    videos.sort(key=lambda f: natural_key(str(f.get("name") or file_name(f))))
    subs = [f for f in files if ext_of(f) in SUB_EXT]
    return {
        "kind": kind,
        "id": raw["id"],
        "name": raw.get("name") or file_name(videos[0]),
        "added": raw.get("created_at") or "",
        "files": [{
            "id": f["id"],
            "name": file_name(f),
            "size": f.get("size") or 0,
            "subs": [{"id": s["id"], "name": file_name(s)}
                     for s in match_subs(f, subs, len(videos))],
        } for f in videos],
    }


def fetch_library(client, fresh=False):
    def one(kind):
        try:
            return kind, client.mylist(kind, fresh), None
        except TorBoxError as err:
            return kind, [], str(err)

    items, errors = [], []
    with ThreadPoolExecutor(max_workers=3) as pool:
        for kind, raw_items, error in pool.map(one, KINDS):
            if error:
                errors.append(f"{KINDS[kind][0]}: {error}")
            items += filter(None, (build_item(kind, raw) for raw in raw_items))
    items.sort(key=lambda i: i["added"], reverse=True)
    return items, errors


# ---------------------------------------------------------------- mpv

def find_mpv(configured=None):
    candidates = [configured, shutil.which("mpv")]
    local = os.environ.get("LOCALAPPDATA", "")
    program_files = os.environ.get("ProgramFiles", "")
    candidates += [
        str(APP_DIR / "mpv.exe"),
        os.path.join(program_files, "mpv", "mpv.exe") if program_files else None,
        os.path.join(program_files, "MPV Player", "mpv.exe") if program_files else None,
        os.path.join(local, "Programs", "mpv", "mpv.exe") if local else None,
        "/opt/homebrew/bin/mpv",
        "/usr/local/bin/mpv",
        "/Applications/mpv.app/Contents/MacOS/mpv",
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return None


def progress_key(kind, item_id, file_id):
    return f"{kind}-{item_id}-{file_id}"


class App:
    def __init__(self, port):
        self.port = port
        self.dir = data_dir()
        self.config = load_config(self.dir / "config.json")
        self.secret = secrets.token_urlsafe(16)
        self.items = None
        self.errors = []
        self.player = None
        self.last_error = ""
        self.lock = threading.Lock()

    @property
    def api_key(self):
        return os.environ.get("TORBOX_API_KEY") or self.config.get("api_key", "")

    def set_api_key(self, key):
        TorBox(key).get("user/me")  # reject a wrong key before saving it
        self.config["api_key"] = key
        write_private(self.dir / "config.json", json.dumps(self.config, indent=2))
        self.items = None

    def client(self):
        if not self.api_key:
            raise TorBoxError("No API key saved yet")
        return TorBox(self.api_key)

    def library(self, fresh=False):
        if self.items is None or fresh:
            items, errors = fetch_library(self.client(), fresh)
            if errors and not items:
                raise TorBoxError("; ".join(errors))
            self.items, self.errors = items, errors
        return self.items, self.errors

    def progress(self):
        result = {}
        for path in (self.dir / "progress").glob("*.json"):
            entry = read_json(path, None)
            if isinstance(entry, dict):
                result[path.stem] = entry
        return result

    def set_watched(self, key, watched):
        if not re.fullmatch(r"[tuw]-\d+-\d+", key):
            raise ValueError("bad key")
        path = self.dir / "progress" / f"{key}.json"
        if watched:
            path.write_text(json.dumps({"position": 0, "duration": 0, "watched": True,
                                        "updated": int(time.time())}), encoding="utf-8")
        else:
            path.unlink(missing_ok=True)

    def stream_url(self, kind, item_id, file_id):
        # mpv gets this local address; the real CDN link is fetched only when the file opens,
        # so long playlists never hold expired links and the API key stays in this process.
        return f"http://127.0.0.1:{self.port}/stream/{self.secret}/{kind}/{item_id}/{file_id}"

    def play(self, kind, item_id, file_id, from_start=False):
        items, _ = self.library()
        item = next((i for i in items if i["kind"] == kind and i["id"] == item_id), None)
        if not item:
            raise TorBoxError("That item is no longer in the library. Press Refresh.")
        start = next((n for n, f in enumerate(item["files"]) if f["id"] == file_id), None)
        if start is None:
            raise TorBoxError("That file is no longer in the item. Press Refresh.")
        mpv = find_mpv(self.config.get("mpv_path"))
        if not mpv:
            raise TorBoxError("mpv was not found. Install it, or set \"mpv_path\" in "
                              f"{self.dir / 'config.json'}")

        entries, playlist = {}, ["#EXTM3U"]
        for f in item["files"]:
            url = self.stream_url(kind, item_id, f["id"])
            title = re.sub(r"[\r\n]+", " ", f["name"])
            entries[url] = {
                "key": progress_key(kind, item_id, f["id"]),
                "subs": [{"url": self.stream_url(kind, item_id, s["id"]), "name": s["name"]}
                         for s in f["subs"]],
            }
            playlist += [f"#EXTINF:-1,{title}", url]
        if from_start:
            (self.dir / "progress" / f"{progress_key(kind, item_id, file_id)}.json").unlink(
                missing_ok=True)

        with self.lock:
            self.stop_player()
            session = self.dir / "session.json"
            playlist_path = self.dir / "playlist.m3u"
            write_private(session, json.dumps(entries))
            write_private(playlist_path, "\n".join(playlist) + "\n")
            command = [
                mpv,
                f"--script={APP_DIR / 'tbstream.lua'}",
                "--force-window=immediate",
                "--no-resume-playback",  # resume is handled by tbstream.lua
                *self.config.get("mpv_args", []),
                f"--playlist-start={start}",
                f"--playlist={playlist_path}",
            ]
            env = dict(os.environ, TBSTREAM_SESSION=str(session),
                       TBSTREAM_PROGRESS=str(self.dir / "progress"))
            env.pop("TORBOX_API_KEY", None)
            self.last_error = ""
            try:
                self.player = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL)
            except OSError as err:
                raise TorBoxError(f"Could not start mpv: {err}") from None
            try:
                code = self.player.wait(timeout=0.7)
            except subprocess.TimeoutExpired:
                return
            if code != 0:
                raise TorBoxError(f"mpv exited with code {code}. Check the terminal window.")

    def stop_player(self):
        if self.player and self.player.poll() is None:
            self.player.terminate()
            try:
                self.player.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.player.kill()


# ---------------------------------------------------------------- web server

class Handler(BaseHTTPRequestHandler):
    app = None  # set in main()

    def log_message(self, *args):
        pass  # request lines would print the stream secret

    def send(self, status, body, content_type="application/json", headers=()):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def local_host(self):
        """Block DNS rebinding: only answer requests addressed to this machine."""
        allowed = {f"127.0.0.1:{self.app.port}", f"localhost:{self.app.port}"}
        return self.headers.get("Host") in allowed

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self.local_host():
            return self.send(403, {"error": "forbidden"})
        url = urllib.parse.urlsplit(self.path)
        try:
            if url.path == "/":
                return self.send(200, (APP_DIR / "index.html").read_bytes(),
                                 "text/html; charset=utf-8")
            if url.path == "/catalog.js":
                return self.send(200, (APP_DIR / "catalog.js").read_bytes(),
                                 "text/javascript; charset=utf-8")
            if url.path == "/api/status":
                return self.send(200, {"has_key": bool(self.app.api_key),
                                       "mpv": find_mpv(self.app.config.get("mpv_path"))})
            if url.path == "/api/library":
                fresh = "refresh=1" in url.query
                items, errors = self.app.library(fresh)
                return self.send(200, {"items": items, "errors": errors})
            if url.path == "/api/progress":
                return self.send(200, {"progress": self.app.progress(),
                                       "error": self.app.last_error})
            match = re.fullmatch(r"/stream/([\w-]+)/([tuw])/(\d+)/(\d+)", url.path)
            if match and secrets.compare_digest(match[1], self.app.secret):
                link = self.app.client().download_link(match[2], int(match[3]), int(match[4]))
                return self.send(302, b"", headers=[("Location", link)])
            return self.send(404, {"error": "not found"})
        except TorBoxError as err:
            if url.path.startswith("/stream/"):
                self.app.last_error = str(err)
            return self.send(502, {"error": str(err)})

    def do_POST(self):
        # The custom header cannot be sent cross-site without a CORS preflight, which we refuse.
        if not self.local_host() or self.headers.get("X-TBStream") != "1":
            return self.send(403, {"error": "forbidden"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 <= length <= 10_000:
                return self.send(413, {"error": "request too large"})
            data = json.loads(self.rfile.read(length) or b"{}")
            if self.path == "/api/key":
                self.app.set_api_key(str(data["api_key"]).strip())
            elif self.path == "/api/play":
                if data["kind"] not in KINDS:
                    raise ValueError("bad kind")
                self.app.play(data["kind"], int(data["id"]), int(data["file_id"]),
                              bool(data.get("from_start")))
            elif self.path == "/api/watched":
                self.app.set_watched(str(data["key"]), bool(data["watched"]))
            else:
                return self.send(404, {"error": "not found"})
            return self.send(200, {"ok": True})
        except TorBoxError as err:
            return self.send(502, {"error": str(err)})
        except (KeyError, TypeError, ValueError):
            return self.send(400, {"error": "bad request"})


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR would let a second copy silently share the port.
    allow_reuse_address = os.name != "nt"


def main():
    parser = argparse.ArgumentParser(description="Play your TorBox library in mpv.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    Handler.app = App(args.port)
    try:
        server = Server(("127.0.0.1", args.port), Handler)
    except OSError as err:
        sys.exit(f"Cannot use port {args.port} ({err}). Is TB-Stream already running? "
                 "Otherwise try --port 8766")
    address = f"http://127.0.0.1:{args.port}/"
    print(f"TB-Stream is running at {address}  (Ctrl+C to stop)")
    if not find_mpv(Handler.app.config.get("mpv_path")):
        print("Warning: mpv was not found. See README.md.")
    if not args.no_browser:
        threading.Timer(0.5, webbrowser.open, [address]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
