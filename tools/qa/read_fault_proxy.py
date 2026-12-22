"""Local-only read fault fixture for browser QA; rejects writes and never reaches production."""

import json
import mimetypes
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
CONTROL = ROOT / ".local/qa/ui-read-state/control.json"
DIST = ROOT / "web/dist"
UPSTREAM = "http://127.0.0.1:18042"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass  # Never log cookies, request parameters or body content.

    def send(self, status, content, mime="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(content)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        path = urlsplit(self.path).path
        if path.startswith("/api/v1/"):
            if path != "/api/v1/auth/me":
                deadline = time.monotonic() + 45
                while True:
                    mode = json.loads(CONTROL.read_text())["mode"]
                    if mode != "hold" or time.monotonic() >= deadline:
                        break
                    time.sleep(0.05)
                if mode != "pass":
                    self.send(503, json.dumps({"error": {"message": "本地合成故障：读取暂不可用"}}).encode())
                    return
            request = urllib.request.Request(
                UPSTREAM + self.path,
                headers={"Cookie": self.headers.get("Cookie", ""), "Accept": "application/json"},
            )
            try:
                with urllib.request.urlopen(request, timeout=15) as response:
                    self.send(response.status, response.read(), response.headers.get_content_type())
            except urllib.error.HTTPError as error:
                self.send(error.code, error.read())
            return
        if not path.startswith("/app/"):
            self.send(404, b"{}")
            return
        candidate = (DIST / unquote(path.removeprefix("/app/"))).resolve()
        if not candidate.is_relative_to(DIST.resolve()):
            self.send(404, b"{}")
            return
        file = candidate if candidate.is_file() else DIST / "index.html"
        self.send(200, file.read_bytes(), mimetypes.guess_type(file.name)[0] or "application/octet-stream")

    def reject_write(self):
        self.send(405, b'{"error":{"message":"QA proxy accepts reads only"}}')

    do_POST = do_PUT = do_PATCH = do_DELETE = reject_write


if __name__ == "__main__":
    assert CONTROL.is_file(), "Create the explicit local QA control file first"
    server = ThreadingHTTPServer(("127.0.0.1", 18043), Handler)
    print("Read-only QA proxy listening on 127.0.0.1:18043", flush=True)
    server.serve_forever()
