#!/usr/bin/env python3
"""
Clone Machine Backend Server v2.0
Properly clones websites with full source code preservation.
Uses wget mirror mode + raw source fetching for effective offline learning.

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
import re
from http.server import HTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, unquote, urljoin
from pathlib import Path

try:
    import requests
    HAS_REQUESTS = True
except ImportError:
    HAS_REQUESTS = False

PORT = 5555
BASE_DIR = Path(__file__).resolve().parent
SAVE_DIR = BASE_DIR / "clones"
SAVE_DIR.mkdir(exist_ok=True)

jobs = {}
jobs_lock = threading.Lock()

# ── SOURCE CODE FETCHER ─────────────────────────────────────────────────────
def fetch_source(url, dest, opts):
    """
    Fetch the actual source code of pages and assets.
    wget --mirror gets the structure, then we use requests/curl to get raw source.
    """
    parsed = urlparse(url)
    base_domain = parsed.netloc

    # Build wget command for full mirror
    cmd = [
        "wget",
        "--mirror",                          # mirror mode = recursive + timestamps
        "--no-clobber",
        "--page-requisites",
        "--html-extension",
        "--convert-links",
        "--restrict-file-names=windows",
        "--no-parent",
        "--domains", base_domain,            # only this domain
        "-P", str(dest),
        "-e", "robots=off",
        "--wait=0.3",
        "-U", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    ]

    depth = opts.get("depth", 3)
    if depth > 0:
        cmd += ["--level", str(depth)]

    # Accept rules — only include what user wants
    accept = []
    if opts.get("html", True):
        accept += ["html", "htm", "xhtml"]
    if opts.get("css", True):
        accept += ["css"]
    if opts.get("js", True):
        accept += ["js"]
    if opts.get("images", True):
        accept += ["png", "jpg", "jpeg", "gif", "svg", "webp", "ico", "bmp"]
    if opts.get("fonts", True):
        accept += ["woff", "woff2", "ttf", "eot", "otf"]
    if opts.get("videos", False):
        accept += ["mp4", "webm", "avi", "mov", "mkv"]
    if opts.get("python", True):
        accept += ["py"]
    if opts.get("docs", True):
        accept += ["pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt", "md", "json", "xml", "csv"]
    if opts.get("php", False):
        accept += ["php"]
    if opts.get("other", False):
        accept += ["zip", "rar", "7z", "gz", "tar", "exe", "dmg", "deb", "rpm"]

    if accept:
        cmd += ["--accept", ",".join(accept)]

    # Reject things we never want
    cmd += ["--reject", "*.exe,*.dll,*.bat,*.sh,*.msi"]

    return cmd


def save_raw_source(url, dest):
    """Save the raw HTML source of the original URL as source.html for reference."""
    try:
        if HAS_REQUESTS:
            r = requests.get(url, headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
            }, timeout=15)
            source_path = dest / "SOURCE_ORIGINAL.html"
            source_path.write_text(r.text, encoding="utf-8", errors="replace")
        else:
            result = subprocess.run(
                ["curl", "-s", "-L", "-A",
                 "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                 url],
                capture_output=True, text=True, timeout=15
            )
            if result.returncode == 0 and result.stdout.strip():
                source_path = dest / "SOURCE_ORIGINAL.html"
                source_path.write_text(result.stdout, encoding="utf-8", errors="replace")
    except Exception:
        pass  # Non-critical — source save is a bonus


# ── CLONE WORKER ────────────────────────────────────────────────────────────
def run_clone(job_id, url, name, opts):
    dest = SAVE_DIR / name
    dest.mkdir(exist_ok=True)

    # Save raw source first (shows original unmodified HTML)
    save_raw_source(url, dest)

    cmd = fetch_source(url, dest, opts)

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
            # wget progress parsing
            pct_match = re.search(r'(\d+)%', line)
            if pct_match and 'saved' not in line.lower():
                try:
                    pct = int(pct_match.group(1))
                    with jobs_lock:
                        jobs[job_id]["progress"] = min(pct, 99)
                except ValueError:
                    pass
            if 'saved' in line.lower() or 'saved' in line:
                file_count += 1
                elapsed = max(time.time() - start_time, 1)
                with jobs_lock:
                    jobs[job_id]["files"] = file_count
                    jobs[job_id]["speed"] = f"{file_count/elapsed:.1f} files/s"

        proc.wait()

        # Count results (exclude the source.html helper)
        total_size = sum(f.stat().st_size for f in dest.rglob("*") if f.is_file())
        total_files = sum(1 for _ in dest.rglob("*") if _.is_file())

        # Create index file for easy navigation
        create_index(dest)

        with jobs_lock:
            jobs[job_id]["status"] = "done" if proc.returncode in (0, 4, 8) else "error"
            jobs[job_id]["progress"] = 100
            jobs[job_id]["size"] = total_size
            jobs[job_id]["files"] = total_files
            jobs[job_id]["path"] = str(dest)
            jobs[job_id]["speed"] = ""
            if proc.returncode not in (0, 4, 8):
                jobs[job_id]["error"] = f"wget exit code {proc.returncode}"

    except Exception as e:
        with jobs_lock:
            jobs[job_id]["status"] = "error"
            jobs[job_id]["error"] = str(e)


def create_index(dest):
    """Create a nice index.html for browsing the cloned site locally."""
    files = list(dest.rglob("*"))
    html_files = [f for f in files if f.suffix.lower() in ('.html', '.htm')]
    other_files = [f for f in files if f.suffix.lower() not in ('.html', '.htm') and f.is_file()]

    html_list = ""
    for f in sorted(html_files)[:200]:
        rel = f.relative_to(dest)
        html_list += f'<li><a href="{rel}">{rel}</a> <span style="color:#666">({fmt_size(f.stat().st_size)})</span></li>\n'

    other_list = ""
    exts = {}
    for f in other_files:
        ext = f.suffix.lower() or '(no ext)'
        exts[ext] = exts.get(ext, 0) + 1

    for ext, count in sorted(exts.items(), key=lambda x: -x[1])[:30]:
        other_list += f'<li>{ext}: {count} files</li>\n'

    source_link = ""
    if (dest / "SOURCE_ORIGINAL.html").exists():
        source_link = '<p style="margin-top:12px"><a href="SOURCE_ORIGINAL.html" style="color:#7c3aed">📄 View Original Raw Source Code</a></p>'

    index_html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Index - {dest.name}</title>
<style>
body{{font-family:system-ui,sans-serif;max-width:900px;margin:40px auto;padding:20px;background:#0a0a0f;color:#e2e8f0}}
h1{{color:#7c3aed}} h2{{color:#a855f7;margin-top:24px}}
a{{color:#7c3afd;text-decoration:none}} a:hover{{text-decoration:underline}}
ul{{list-style:none;padding:0}} li{{padding:4px 0;border-bottom:1px solid #1e1e2e}}
.stats{{background:#12121a;border:1px solid #1e1e2e;border-radius:8px;padding:16px;margin:16px 0}}
</style></head>
<body>
<h1>🔗 Clone Index — {dest.name}</h1>
<div class="stats">
<strong>Total files:</strong> {len(files)} | <strong>HTML pages:</strong> {len(html_files)} | <strong>Other files:</strong> {len(other_files)}
</div>
<h2>📄 HTML Pages ({len(html_files)})</h2>
<ul>{html_list}</ul>
<h2>📦 Other Files by Type</h2>
<ul>{other_list}</ul>
{source_link}
</body></html>"""

    (dest / "INDEX.html").write_text(index_html, encoding="utf-8")


def fmt_size(b):
    if b < 1024: return f"{b} B"
    if b < 1048576: return f"{b/1024:.1f} KB"
    return f"{b/1048576:.1f} MB"


# ── ZIP CREATOR ─────────────────────────────────────────────────────────────
def make_zip(source_path):
    source = Path(source_path)
    zip_path = source.parent / (source.name + ".zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in source.rglob("*"):
            if f.is_file():
                zf.write(f, f.relative_to(source.parent))
    data = zip_path.read_bytes()
    zip_path.unlink()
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

        if path in ("/", "/index.html"):
            idx = BASE_DIR / "index.html"
            if idx.exists():
                self.send_bytes(idx.read_bytes(), "text/html; charset=utf-8")
            else:
                self.send_json({"error": "index.html not found"}, 404)
            return

        if path == "/health":
            self.send_json({"status": "ok", "jobs": len(jobs), "clones": len(list(SAVE_DIR.iterdir()))})
            return

        if path == "/jobs":
            with jobs_lock:
                job_list = [{k: v for k, v in j.items() if k not in ("process", "thread")} for j in jobs.values()]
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
            target = Path(dir_path)
            if not target.is_dir():
                self.send_json({"error": "Not found"}, 404)
                return
            # Try INDEX.html first, then index.html, then any html
            for candidate in ["INDEX.html", "index.html", "Index.html"]:
                f = target / candidate
                if f.exists():
                    self.send_bytes(f.read_bytes(), "text/html; charset=utf-8")
                    return
            html_files = list(target.rglob("*.html"))
            if html_files:
                self.send_bytes(html_files[0].read_bytes(), "text/html; charset=utf-8")
                return
            self.send_json({"error": "No HTML file found"}, 404)
            return

        if path == "/download":
            file_path = unquote(qs.get("path", [""])[0])
            target = Path(file_path)
            if not target.exists() or not target.is_file():
                self.send_json({"error": "File not found"}, 404)
                return
            self.send_bytes(target.read_bytes(), "application/octet-stream", target.name)
            return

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
                self.send_json({"error": "No URL"}, 400)
                return
            if not url.startswith("http"):
                url = "https://" + url

            name = body.get("name", "").strip()
            if not name:
                name = urlparse(url).netloc.replace(".", "_").replace(":", "_")
            name = "".join(c if c.isalnum() or c in "-_" else "_" for c in name)

            job_id = str(uuid.uuid4())[:8]
            opts = {
                "html": body.get("html", True),
                "css": body.get("css", True),
                "js": body.get("js", True),
                "images": body.get("images", True),
                "fonts": body.get("fonts", True),
                "videos": body.get("videos", False),
                "python": body.get("python", True),
                "docs": body.get("docs", True),
                "php": body.get("php", False),
                "other": body.get("other", False),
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
            target = Path(unquote(qs.get("path", [""])[0]))
            if target.exists():
                if target.is_dir(): shutil.rmtree(target)
                else: target.unlink()
            self.send_json({"ok": True})
            return

        if path == "/delete-all":
            for p in SAVE_DIR.iterdir():
                if p.is_dir(): shutil.rmtree(p)
                else: p.unlink()
            self.send_json({"ok": True})
            return

        self.send_json({"error": "Not found"}, 404)

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()


def main():
    socketserver.TCPServer.allow_reuse_address = True
    server = HTTPServer(("0.0.0.0", PORT), Handler)
    req_lib = "requests" if HAS_REQUESTS else "curl"
    print(f"""
  ╔══════════════════════════════════════════╗
  ║       CLONE MACHINE SERVER v2.0          ║
  ║                                          ║
  ║  Open:  http://localhost:{PORT}            ║
  ║  Clones: {SAVE_DIR}
  ║  Source fetcher: {req_lib}
  ║                                          ║
  ║  Ctrl+C to stop                          ║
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
