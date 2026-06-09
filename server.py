#!/usr/bin/env python3
"""
Site Cloner Backend Server
Clones any website for offline learning use.
Uses wget under the hood with a web API wrapper.

Run: python3 server.py
Then open: http://localhost:5555
"""

import os
import sys
import json
import time
import uuid
import shutil
import subprocess
import threading
from http.server import HTTPServer, SimpleHTTPRequestHandler
import socketserver
from urllib.parse import urlparse, parse_qs, unquote
from pathlib import Path

PORT = 5555
BASE_DIR = Path(__file__).resolve().parent
SAVE_DIR = BASE_DIR / "clones"
SAVE_DIR.mkdir(exist_ok=True)

# ── JOB TRACKER ──────────────────────────────────────────────────────────────
jobs = {}       # id -> {id, url, name, status, progress, files, size, speed, error, process, thread}
jobs_lock = threading.Lock()

# ── WGET BUILDER ────────────────────────────────────────────────────────────
def build_wget_cmd(url: str, dest: Path, opts: dict) -> list:
    """Build wget command from options."""
    cmd = [
        "wget",
        "--recursive",                    # follow links
        "--no-clobber",                   # don't overwrite existing
        "--page-requisites",              # CSS, JS, images for each page
        "--html-extension",               # save as .html
        "--convert-links",                # make links work offline
        "--restrict-file-names=windows",  # safe filenames
        "--no-parent",                    # don't go above start URL
        "-P", str(dest),                  # destination directory
        "-e", "robots=off",               # ignore robots.txt (learning use)
    ]

    depth = opts.get("depth", 3)
    if depth > 0:
        cmd += ["--level", str(depth)]

    concurrent = opts.get("concurrent", 3)
    cmd += ["--wait=0.5", f"--random-wait"]

    # Selective downloading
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
    if not opts.get("docs", False):
        cmd += ["--reject=*.pdf,*.doc,*.docx,*.xls,*.xlsx"]

    # User agent
    cmd += ["-U", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"]

    cmd.append(url)
    return cmd

# ── CLONE WORKER ────────────────────────────────────────────────────────────
def run_clone(job_id: str, url: str, name: str, opts: dict):
    """Run wget in background and track progress."""
    dest = SAVE_DIR / name
    dest.mkdir(exist_ok=True)

    cmd = build_wget_cmd(url, dest, opts)

    with jobs_lock:
        jobs[job_id]["status"] = "running"
        jobs[job_id]["progress"] = 5

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )

        with jobs_lock:
            jobs[job_id]["process"] = proc

        start_time = time.time()
        file_count = 0

        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue

            # Parse wget output for progress
            if "%" in line:
                try:
                    pct = int(line.split("%")[0].split()[-1])
                    with jobs_lock:
                        jobs[job_id]["progress"] = min(pct, 99)
                except (ValueError, IndexError):
                    pass

            if "saved" in line.lower() or "saved" in line:
                file_count += 1
                elapsed = max(time.time() - start_time, 1)
                speed = f"{file_count/elapsed:.1f} files/s"
                with jobs_lock:
                    jobs[job_id]["files"] = file_count
                    jobs[job_id]["speed"] = speed

        proc.wait()

        # Calculate final size
        total_size = sum(f.stat().st_size for f in dest.rglob("*") if f.is_file())
        total_files = sum(1 for _ in dest.rglob("*") if _.is_file())

        with jobs_lock:
            jobs[job_id]["status"] = "done" if proc.returncode == 0 else "error"
            jobs[job_id]["progress"] = 100
            jobs[job_id]["size"] = total_size
            jobs[job_id]["files"] = total_files
            jobs[job_id]["speed"] = ""
            if proc.returncode != 0:
                jobs[job_id]["error"] = f"wget exited with code {proc.returncode}"

    except Exception as e:
        with jobs_lock:
            jobs[job_id]["status"] = "error"
            jobs[job_id]["error"] = str(e)

# ── HTTP HANDLER ────────────────────────────────────────────────────────────
class Handler(SimpleHTTPRequestHandler):

    def log_message(self, format, *args):
        pass  # Suppress default logging

    def send_json(self, data, code=200):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def send_html(self, html, code=200):
        body = html.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        qs = parse_qs(parsed.query)

        # ── Static files (index.html) ──────────────────────────────────────
        if path == "/" or path == "/index.html":
            index = BASE_DIR / "index.html"
            if index.exists():
                self.send_html(index.read_text())
            else:
                self.send_json({"error": "index.html not found"}, 404)
            return

        # ── Health check ──────────────────────────────────────────────────
        if path == "/health":
            self.send_json({"status": "ok", "jobs": len(jobs), "clones": len(list(SAVE_DIR.iterdir()))})
            return

        # ── List jobs ─────────────────────────────────────────────────────
        if path == "/jobs":
            with jobs_lock:
                job_list = [
                    {k: v for k, v in j.items() if k not in ("process", "thread")}
                    for j in jobs.values()
                ]
            self.send_json(job_list)
            return

        # ── List saved files ──────────────────────────────────────────────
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

        # ── Browse a cloned site ──────────────────────────────────────────
        if path == "/browse":
            dir_path = unquote(qs.get("path", [""])[0])
            if not dir_path:
                self.send_json({"error": "No path"}, 400)
                return
            target = Path(dir_path)
            if not target.is_dir():
                self.send_json({"error": "Not a directory"}, 400)
                return
            # Find index.html
            index_file = target / "index.html"
            if not index_file.exists():
                # Try to find any html file
                html_files = list(target.rglob("*.html"))
                if html_files:
                    index_file = html_files[0]
                else:
                    self.send_json({"error": "No HTML file found"}, 404)
                    return
            self.send_html(index_file.read_text())
            return

        # ── Download a file ───────────────────────────────────────────────
        if path == "/download":
            file_path = unquote(qs.get("path", [""])[0])
            target = Path(file_path)
            if not target.exists() or not target.is_file():
                self.send_json({"error": "File not found"}, 404)
                return
            body = target.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Disposition", f'attachment; filename="{target.name}"')
            self.end_headers()
            self.wfile.write(body)
            return

        # ── 404 ───────────────────────────────────────────────────────────
        self.send_json({"error": "Not found"}, 404)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")

        # ── Start clone ───────────────────────────────────────────────────
        if path == "/clone":
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length))

            url = body.get("url", "").strip()
            if not url:
                self.send_json({"error": "No URL provided"}, 400)
                return

            name = body.get("name", "").strip()
            if not name:
                parsed_url = urlparse(url)
                name = parsed_url.netloc.replace(".", "_")

            # Sanitize name
            name = "".join(c if c.isalnum() or c in "-_" else "_" for c in name)

            job_id = str(uuid.uuid4())[:8]
            opts = {
                "css": body.get("css", True),
                "js": body.get("js", True),
                "images": body.get("images", True),
                "fonts": body.get("fonts", True),
                "videos": body.get("videos", False),
                "docs": body.get("docs", False),
                "depth": body.get("depth", 3),
                "concurrent": body.get("concurrent", 3),
            }

            with jobs_lock:
                jobs[job_id] = {
                    "id": job_id,
                    "url": url,
                    "name": name,
                    "status": "queued",
                    "progress": 0,
                    "files": 0,
                    "size": 0,
                    "speed": "",
                    "error": "",
                    "process": None,
                    "thread": None,
                }

            t = threading.Thread(target=run_clone, args=(job_id, url, name, opts), daemon=True)
            with jobs_lock:
                jobs[job_id]["thread"] = t
            t.start()

            self.send_json({"id": job_id, "name": name, "status": "queued"})
            return

        self.send_json({"error": "Not found"}, 404)

    def do_DELETE(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")
        qs = parse_qs(parsed.query)

        # ── Cancel a job ──────────────────────────────────────────────────
        if path.startswith("/cancel/"):
            job_id = path.split("/")[-1]
            with jobs_lock:
                if job_id in jobs and jobs[job_id].get("process"):
                    jobs[job_id]["process"].terminate()
                    jobs[job_id]["status"] = "cancelled"
                    self.send_json({"ok": True})
                else:
                    self.send_json({"error": "Job not found or not running"}, 404)
            return

        # ── Cancel all jobs ───────────────────────────────────────────────
        if path == "/cancel-all":
            with jobs_lock:
                for j in jobs.values():
                    if j.get("process") and j["status"] == "running":
                        j["process"].terminate()
                        j["status"] = "cancelled"
            self.send_json({"ok": True})
            return

        # ── Delete a file/folder ──────────────────────────────────────────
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

        # ── Delete all clones ─────────────────────────────────────────────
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
    # Allow port reuse
    socketserver.TCPServer.allow_reuse_address = True
    server = HTTPServer(("0.0.0.0", PORT), Handler)
    print(f"""
  ╔══════════════════════════════════════════╗
  ║        SITE CLONER SERVER v1.0           ║
  ║                                          ║
  ║  Open: http://localhost:{PORT}             ║
  ║  Clones saved to: {SAVE_DIR}    ║
  ║                                          ║
  ║  Press Ctrl+C to stop                    ║
  ╚══════════════════════════════════════════╝
    """)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
        # Kill any running wget processes
        with jobs_lock:
            for j in jobs.values():
                if j.get("process"):
                    j["process"].terminate()
        server.shutdown()

if __name__ == "__main__":
    main()
