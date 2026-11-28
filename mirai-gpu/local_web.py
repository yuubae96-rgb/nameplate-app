"""Serve the existing colorizer and run the server-side exporter on loopback."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from threading import Lock
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
MAX_BYTES = 256 * 1024 * 1024
JOB_PATH = re.compile(r"/mirai-local/jobs/([a-f0-9]{32})(/video)?")
jobs = {}
lock = Lock()


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body):
        encoded = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(encoded)

    def send_file(self, path, content_type, attachment=None):
        with path.open("rb") as stream:
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(path.stat().st_size))
            if attachment:
                self.send_header("Content-Disposition", f'attachment; filename="{attachment}"')
            self.end_headers()
            shutil.copyfileobj(stream, self.wfile)

    def do_GET(self):
        if self.path in ("/", "/video-colorizer.html"):
            return self.send_file(ROOT / "video-colorizer.html", "text/html; charset=utf-8")
        if self.path == "/mirai-local.js":
            return self.send_file(ROOT / "mirai-local.js", "text/javascript; charset=utf-8")
        if self.path == "/mirai-local/available":
            return self.reply(200, {"available": True, "maxBytes": MAX_BYTES})
        match = JOB_PATH.fullmatch(self.path)
        if not match:
            return self.reply(404, {"error": "Unknown path"})
        with lock:
            job = jobs.get(match[1])
        if job is None:
            return self.reply(404, {"error": "Job not found"})
        directory, worker = job
        exit_code = worker.poll()
        result = directory / "colored.mp4"
        state = "running" if exit_code is None else "completed" if exit_code == 0 and result.is_file() else "failed"
        if match[2]:
            if state != "completed":
                return self.reply(409, {"error": "Output unavailable"})
            return self.send_file(result, "video/mp4", "mirai-color.mp4")
        self.reply(200, {"state": state})

    def do_POST(self):
        if self.path != "/mirai-local/jobs":
            return self.reply(404, {"error": "Unknown path"})
        # A cross-origin browser request cannot send this header without a preflight.
        if self.headers.get("X-Mirai-Local") != "1" or not self.headers.get("Host", "").startswith(("127.0.0.1:", "localhost:")):
            return self.reply(403, {"error": "Loopback request required"})
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            size = 0
        if not 0 < size <= MAX_BYTES:
            return self.reply(413, {"error": "����̏����256 MiB�ł��B"})
        with lock:
            if any(worker.poll() is None for _, worker in jobs.values()):
                return self.reply(409, {"error": "�������̓��悪1������܂��B"})
            job_id = uuid4().hex
            directory = self.server.storage / job_id
            directory.mkdir()
            self.connection.settimeout(60)
            try:
                source = directory / "source"
                with source.open("wb") as output:
                    remaining = size
                    while remaining:
                        chunk = self.rfile.read(min(remaining, 1024 * 1024))
                        if not chunk:
                            raise ValueError("Upload disconnected")
                        output.write(chunk)
                        remaining -= len(chunk)
                with (directory / "worker.log").open("wb") as log:
                    worker = subprocess.Popen(
                        [sys.executable, str(ROOT / "mirai-gpu/export_video.py"), str(source),
                         str(directory / "colored.mp4"), "--image-endpoint", self.server.image_endpoint],
                        stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
                    )
            except (OSError, ValueError):
                shutil.rmtree(directory)
                return self.reply(400, {"error": "����̃A�b�v���[�h�Ɏ��s���܂����B"})
            jobs[job_id] = (directory, worker)
        self.reply(202, {"jobId": job_id})


if __name__ == "__main__":
    from color_references import ENDPOINT

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--image-endpoint", default=ENDPOINT)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="mirai-local-") as storage:
        with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
            server.storage = Path(storage)
            server.image_endpoint = args.image_endpoint
            print(f"http://127.0.0.1:{server.server_port}/video-colorizer.html", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                import os
                import signal
                for _, worker in jobs.values():
                    if worker.poll() is None:
                        os.killpg(worker.pid, signal.SIGTERM)
                        worker.wait()
