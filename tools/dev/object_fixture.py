"""Loopback-only synthetic S3 endpoint for storage UI acceptance, never production.

This exercises real HTTP, pagination and immutable writes. Signature correctness
is separately checked against published AWS and Alibaba SDK vectors in pytest.
No real credentials or network destinations are accepted by this development tool.
"""

import argparse
import hashlib
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlsplit
from uuid import uuid4
from xml.etree import ElementTree as ET


def server(port=19052):
    objects, uploads = {}, {}
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_):
            pass

        def reply(self, status, raw=b"", headers=None):
            self.send_response(status)
            self.send_header("Content-Length", str(len(raw)))
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            with lock:
                self.handle_object()

        do_PUT = do_DELETE = do_POST = do_GET

        def handle_object(self):
            url = urlsplit(self.path)
            if not self.headers.get("Authorization", "").startswith(
                "AWS4-HMAC-SHA256 Credential=synthetic-access/"
            ) or not url.path.startswith("/synthetic-bucket/"):
                return self.reply(403)
            query = parse_qs(url.query, keep_blank_values=True)
            key = unquote(url.path.removeprefix("/synthetic-bucket/"))
            if self.command == "POST" and "uploads" in query:
                self.rfile.read(int(self.headers.get("Content-Length", "0")))
                upload = str(uuid4())
                uploads[upload] = {"key": key, "parts": {}}
                return self.reply(200, f"<InitiateMultipartUploadResult><UploadId>{upload}</UploadId></InitiateMultipartUploadResult>".encode())
            if "uploadId" in query:
                upload = query["uploadId"][0]
                raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                state = uploads.get(upload)
                if not state or state["key"] != key:
                    return self.reply(404)
                if self.command == "DELETE":
                    uploads.pop(upload)
                    return self.reply(204)
                if self.command == "PUT":
                    state["parts"][int(query["partNumber"][0])] = raw
                    return self.reply(200, headers={"ETag": '"' + hashlib.sha256(raw).hexdigest() + '"'})
                if self.command == "POST":
                    if key in objects and self.headers.get("If-None-Match") == "*":
                        return self.reply(412)
                    root = ET.fromstring(raw)
                    parts = [state["parts"][int(part.findtext("PartNumber"))] for part in root]
                    if any(part.findtext("ETag") != '"' + hashlib.sha256(blob).hexdigest() + '"' for part, blob in zip(root, parts, strict=True)):
                        return self.reply(400)
                    objects[key] = b"".join(parts)
                    uploads.pop(upload)
                    return self.reply(200, b"<CompleteMultipartUploadResult/>")
            if query.get("list-type") == ["2"]:
                keys = sorted(k for k in objects if k.startswith(query.get("prefix", [""])[0]))
                start = int(query.get("continuation-token", ["0"])[0])
                page = keys[start : start + 2]
                end = start + len(page)
                rows = "".join(
                    f"<Contents><Key>{quote(k, safe='/')}</Key><Size>{len(objects[k])}</Size></Contents>"
                    for k in page
                )
                return self.reply(
                    200,
                    (
                        f"<ListBucketResult><EncodingType>url</EncodingType><IsTruncated>{str(end < len(keys)).lower()}</IsTruncated>"
                        f"{rows}<NextContinuationToken>{end}</NextContinuationToken></ListBucketResult>"
                    ).encode(),
                )
            if self.command == "GET":
                return self.reply(200, objects[key]) if key in objects else self.reply(404)
            if self.command == "PUT":
                size = int(self.headers.get("Content-Length", "0"))
                if size > 50 * 1024 * 1024:
                    return self.reply(413)
                raw = self.rfile.read(size)
                if key in objects and self.headers.get("If-None-Match") == "*":
                    return self.reply(412)
                objects[key] = raw
                return self.reply(200)
            if self.command == "DELETE":
                objects.pop(key, None)
                return self.reply(204)
            return self.reply(405)

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=19052)
    args = parser.parse_args()
    with server(args.port) as fixture:
        print(f"Synthetic S3 fixture on http://127.0.0.1:{fixture.server_port}", flush=True)
        fixture.serve_forever()
