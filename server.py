#!/usr/bin/env python3
"""
Site Cloner Backend Server v1.1
Clones any website for offline learning use.
wget-powered with ZIP download support.

Run: python3 server.py
Open: http://localhost:5555
"""

import os
import sys
import json
import time
import uuid
import shutil
import zipfile
import subprocess
import threading
import socketserver
from http.server import HTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, unquote
from pathlib import Path

PORT = 5555
BASE_DIR = Path(__file__).resolve().parent
SAVE_DIR = BASE_DIR / "clones"
SAVE_DIR.mkdir(exist_ok=True)

# ── JOB TRACKER ──────────────────────────────────────────────────────────────
jobs = {}
jobs_lock = threading.Lock()

# ── WGET BUILDER ────────────────────────────────────────────────────────────
def build_wget_cmd(url, dest, opts):
    cmd = [
        "wget",
        "--recursive",
        "--no-clobber",
        "--page-requisites",
        "--html-extension",
        "--convert-links",
        "--restrict-file-names=windows",
        "--no-parent",
        "-P", str(dest),
        "-e", "robots=off",
        "--wait=0.5",
        "--random-wait",
        "-U", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    ]

    depth = opts.get("depth", 3)
    if depth > 0:
        cmd += ["--level", str(depth)]

    # Accept/reject rules
    if not opts.get("css", True):
        cmd.append("--reject=*.css")
    if not opts.get("js", True):
        cmd.append("--reject=*.js")
    if not opts.get("images", True):
        cmd += ["--reject=*.png,*.jpg,*.jpeg,*.gif,*.svg,*.webp,*.ico"]
    if not opts.get("fonts", True):
        cmd += ["--reject=*.woff,*.woff2,*.ttf,*.eot"]
    if not opts.get("videos", False):
        cmd += ["--reject=*.mp4,*.webm,*.avi,*.mov,*.mkv"]
    # Python files — always include .py unless explicitly rejected
    if not opts.get("python", True):
        cmd.append("--reject=*.py")

    cmd.append(url)
    return cmd

# ── CLONE WORKER ────────────────────────────────────────────────────────────
def run_clone(job_id, url, name, opts):
    dest = SAVE_DIR / name
    dest.mkdir(exist_ok=True)
    cmd = build_wget_cmd(url, dest, opts)

    with jobs_lock:
        jobs[job_id]["status"] = "running"
        jobs[job_id]["progress"] = 5

    try:
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1,
        )
        with jobs_lock:
            jobs[job_id]["process"] = proc

        start_time = time.time()
        file_count = 0

        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            if "%" in line:
                try:
                    pct = int(line.split("%")[0].split()[-1])
                    with jobs_lock:
                        jobs[job_id]["progress"] = min(pct, 99)
                except (ValueError, IndexError):
                    pass
            if "saved" in line.lower():
                file_count += 1
                elapsed = max(time.time() - start_time, 1)
                with jobs_lock:
                    jobs[job_id]["files"] = file_count
                    jobs[job_id]["speed"] = f"{file_count/elapsed:.1f} files/s"

        proc.wait()

        total_size = sum(f.stat().st_size for f in dest.rglob("*") if f.is_file())
        total_files = sum(1 for _ in dest.rglob("*") if _.is_file())

        with jobs_lock:
            jobs[job_id]["status"] = "done" if proc.returncode == 0 else "error"
            jobs[job_id]["progress"] = 100
            jobs[job_id]["size"] = total_size
            jobs[job_id]["files"] = total_files
            jobs[job_id]["path"] = str(dest)
            jobs[job_id]["speed"] = ""
            if proc.returncode != 0:
                jobs[job_id]["error"] = f"wget exit code {proc.returncode}"

    except Exception as e:
        with jobs_lock:
            jobs[job_id]["status"] = "error"
            jobs[job_id]["error"] = str(e)

# ── ZIP CREATOR ─────────────────────────────────────────────────────────────
def make_zip(source_path):
    """Create a zip of a directory and return the bytes."""
    source = Path(source_path)
    zip_path = source.parent / (source.name + ".zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in source.rglob("*"):
            if f.is_file():
                zf.write(f, f.relative_to(source.parent))
    data = zip_path.read_bytes()
    zip_path.unlink()  # Clean up temp zip
    return data

# ── HTTP HANDLER ────────────────────────────────────────────────────────────
class Handler(SimpleHTTPRequestHandler):

    def log_message(self, fmt, *args):
        pass

    def send_json(self, data, code=200):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def send_bytes(self, data, content_type, filename=None, code=200):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        qs = parse_qs(parsed.query)

        if path == "/" or path == "/index.html":
            index = BASE_DIR / "index.html"
            if index.exists():
                self.send_bytes(index.read_bytes(), "text/html; charset=utf-8")
            else:
                self.send_json({"error": "index.html not found"}, 404)
            return

        if path == "/health":
            self.send_json({"status": "ok", "jobs": len(jobs), "clones": len(list(SAVE_DIR.iterdir()))})
            return

        if path == "/jobs":
            with jobs_lock:
                job_list = [
                    {k: v for k, v in j.items() if k not in ("process", "thread")}
                    for j in jobs.values()
                ]
            self.send_json(job_list)
            return

        if path == "/files":
            items = []
            for p in sorted(SAVE_DIR.iterdir()):
                if p.is_dir():
                    count = sum(1 for _ in p.rglob("*") if _.is_file())
                    size = sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
                    items.append({"name": p.name, "path": str(p), "isDir": True, "count": count, "size": size})
                else:
                    items.append({"name": p.name, "path": str(p), "isDir": False, "size": p.stat().st_size})
            self.send_json(items)
            return

        if path == "/browse":
            dir_path = unquote(qs.get("path", [""])[0])
            if not dir_path:
                self.send_json({"error": "No path"}, 400)
                return
            target = Path(dir_path)
            if not target.is_dir():
                self.send_json({"error": "Not a directory"}, 400)
                return
            index_file = target / "index.html"
            if not index_file.exists():
                html_files = list(target.rglob("*.html"))
                if html_files:
                    index_file = html_files[0]
                else:
                    self.send_json({"error": "No HTML file found"}, 404)
                    return
            self.send_bytes(index_file.read_bytes(), "text/html; charset=utf-8")
            return

        # ── Download single file ──────────────────────────────────────────
        if path == "/download":
            file_path = unquote(qs.get("path", [""])[0])
            target = Path(file_path)
            if not target.exists() or not target.is_file():
                self.send_json({"error": "File not found"}, 404)
                return
            self.send_bytes(target.read_bytes(), "application/octet-stream", target.name)
            return

        # ── Download folder as ZIP ─────────────────────────────────────────
        if path == "/zip":
            dir_path = unquote(qs.get("path", [""])[0])
            target = Path(dir_path)
            if not target.exists() or not target.is_dir():
                self.send_json({"error": "Folder not found"}, 404)
                return
            try:
                zip_data = make_zip(target)
                self.send_bytes(zip_data, "application/zip", target.name + ".zip")
            except Exception as e:
                self.send_json({"error": f"ZIP failed: {e}"}, 500)
            return

        self.send_json({"error": "Not found"}, 404)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")

        if path == "/clone":
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length))

            url = body.get("url", "").strip()
            if not url:
                self.send_json({"error": "No URL provided"}, 400)
                return

            name = body.get("name", "").strip()
            if not name:
                name = urlparse(url).netloc.replace(".", "_")
            name = "".join(c if c.isalnum() or c in "-_" else "_" for c in name)

            job_id = str(uuid.uuid4())[:8]
            opts = {
                "css": body.get("css", True),
                "js": body.get("js", True),
                "images": body.get("images", True),
                "fonts": body.get("fonts", True),
                "videos": body.get("videos", False),
                "python": body.get("python", True),
                "depth": body.get("depth", 3),
            }

            with jobs_lock:
                jobs[job_id] = {
                    "id": job_id, "url": url, "name": name,
                    "status": "queued", "progress": 0, "files": 0,
                    "size": 0, "speed": "", "error": "",
                    "path": str(SAVE_DIR / name),
                    "process": None, "thread": None,
                }

            t = threading.Thread(target=run_clone, args=(job_id, url, name, opts), daemon=True)
            with jobs_lock:
                jobs[job_id]["thread"] = t
            t.start()

            self.send_json({"id": job_id, "name": name, "status": "queued", "path": str(SAVE_DIR / name)})
            return

        self.send_json({"error": "Not found"}, 404)

    def do_DELETE(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")
        qs = parse_qs(parsed.query)

        if path.startswith("/cancel/"):
            job_id = path.split("/")[-1]
            with jobs_lock:
                if job_id in jobs and jobs[job_id].get("process"):
                    jobs[job_id]["process"].terminate()
                    jobs[job_id]["status"] = "cancelled"
                    self.send_json({"ok": True})
                else:
                    self.send_json({"error": "Job not found"}, 404)
            return

        if path == "/cancel-all":
            with jobs_lock:
                for j in jobs.values():
                    if j.get("process") and j["status"] == "running":
                        j["process"].terminate()
                        j["status"] = "cancelled"
            self.send_json({"ok": True})
            return

        if path == "/delete":
            dir_path = unquote(qs.get("path", [""])[0])
            target = Path(dir_path)
            if target.exists():
                if target.is_dir():
                    shutil.rmtree(target)
                else:
                    target.unlink()
                self.send_json({"ok": True})
            else:
                self.send_json({"error": "Not found"}, 404)
            return

        if path == "/delete-all":
            for p in SAVE_DIR.iterdir():
                if p.is_dir():
                    shutil.rmtree(p)
                else:
                    p.unlink()
            self.send_json({"ok": True})
            return

        self.send_json({"error": "Not found"}, 404)

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

# ── MAIN ────────────────────────────────────────────────────────────────────
def main():
    socketserver.TCPServer.allow_reuse_address = True
    server = HTTPServer(("0.0.0.0", PORT), Handler)
    print(f"""
  ╔══════════════════════════════════════════╗
  ║       SITE CLONER SERVER v1.1            ║
  ║                                          ║
  ║  Open: http://localhost:{PORT}             ║
  ║  Clones: {SAVE_DIR}       ║
  ║                                          ║
  ║  Press Ctrl+C to stop                    ║
  ╚══════════════════════════════════════════╝
    """)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
        with jobs_lock:
            for j in jobs.values():
                if j.get("process"):
                    j["process"].terminate()
        server.shutdown()

if __name__ == "__main__":
    main()
