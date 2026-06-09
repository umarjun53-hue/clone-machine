#!/usr/bin/env python3
"""
Clone Machine Backend Server v3.0
Proper source code cloner with raw HTML saving and readable output.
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
from urllib.parse import urlparse, parse_qs, unquote
from pathlib import Path

try:
    import requests
    from bs4 import BeautifulSoup
    HAS_FULL = True
except ImportError:
    HAS_FULL = False

PORT = 5555
BASE_DIR = Path(__file__).resolve().parent
SAVE_DIR = BASE_DIR / "clones"
SAVE_DIR.mkdir(exist_ok=True)

jobs = {}
jobs_lock = threading.Lock()


def fetch_page_source(url):
    """Fetch the raw HTML source code of a page."""
    try:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
        }
        r = requests.get(url, headers=headers, timeout=20, allow_redirects=True)
        return r.text, r.status_code, r.headers.get('content-type', '')
    except Exception as e:
        # Fallback to curl
        try:
            result = subprocess.run(
                ["curl", "-s", "-L", "-A",
                 "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                 url],
                capture_output=True, text=True, timeout=20
            )
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout, 200, 'text/html'
        except Exception:
            pass
        return None, 0, str(e)


def extract_page_info(html, url):
    """Extract useful info from HTML: title, meta, links, scripts, styles."""
    info = {"title": "", "meta": [], "stylesheets": [], "scripts": [], "images": [], "links": [], "forms": []}
    if not html:
        return info
    try:
        soup = BeautifulSoup(html, 'html.parser')

        # Title
        title_tag = soup.find('title')
        if title_tag:
            info["title"] = title_tag.get_text(strip=True)

        # Meta tags
        for meta in soup.find_all('meta'):
            attrs = {}
            for k, v in meta.attrs.items():
                attrs[k] = v if not isinstance(v, list) else ' '.join(v)
            if attrs:
                info["meta"].append(attrs)

        # Stylesheets
        for link in soup.find_all('link', rel='stylesheet'):
            href = link.get('href', '')
            if href:
                info["stylesheets"].append(urljoin(url, href) if not href.startswith('http') else href)

        # Scripts
        for script in soup.find_all('script'):
            src = script.get('src', '')
            if src:
                info["scripts"].append(urljoin(url, src) if not src.startswith('http') else src)
            elif script.string and len(script.string.strip()) > 10:
                info["scripts"].append(f"[inline: {script.string[:80]}...]")

        # Images
        for img in soup.find_all('img'):
            src = img.get('src', '')
            if src:
                info["images"].append(urljoin(url, src) if not src.startswith('http') else src)

        # Links
        for a in soup.find_all('a', href=True):
            href = a['href']
            if href and not href.startswith(('#', 'javascript:', 'mailto:', 'tel:')):
                full = urljoin(url, href) if not href.startswith('http') else href
                if urlparse(full).netloc == urlparse(url).netloc:
                    info["links"].append({"href": full, "text": a.get_text(strip=True)[:60]})

        # Code blocks
        info["code_blocks"] = []
        for tag in soup.find_all(['pre', 'code']):
            text = tag.get_text(strip=True)
            if len(text) > 20:
                info["code_blocks"].append(text[:500])

    except Exception:
        pass
    return info


def save_raw_source(url, dest):
    """Fetch and save the raw HTML source code."""
    html, status, ctype = fetch_page_source(url)
    if html and status == 200:
        # Save as-is (raw original)
        raw_path = dest / "SOURCE_RAW.html"
        raw_path.write_text(html, encoding="utf-8", errors="replace")
        return html
    return None


def create_source_viewer(html, url, dest):
    """Create a beautiful source code viewer page."""
    if not html:
        return

    # Escape HTML for display
    escaped = html.replace('&', '&amp;').replace('<', '&lt;', ).replace('>', '&gt;')

    # Add line numbers
    lines = escaped.split('\n')
    numbered = ''
    for i, line in enumerate(lines, 1):
        numbered += f'<span class="ln">{i:4d}</span>  {line}\n'

    # Extract page info
    info = extract_page_info(html, url)
    title = info.get('title', url)

    # Build info sections
    css_section = ''
    if info['stylesheets']:
        css_items = ''.join(f'<li><a href="{s}" target="_blank">{s[:80]}</a></li>' for s in info['stylesheets'][:30])
        css_section = f'<div class="sec"><h3>🎨 Stylesheets ({len(info["stylesheets"])})</h3><ul>{css_items}</ul></div>'

    js_section = ''
    if info['scripts']:
        js_items = ''.join(f'<li>{s[:100]}</li>' for s in info['scripts'][:30])
        js_section = f'<div class="sec"><h3>⚡ Scripts ({len(info["scripts"])})</h3><ul>{js_items}</ul></div>'

    img_section = ''
    if info['images']:
        img_items = ''.join(f'<li><img src="{s}" style="max-width:100px;max-height:60px"> {s[:80]}</li>' for s in info['images'][:20])
        img_section = f'<div class="sec"><h3>🖼 Images ({len(info["images"])})</h3><ul>{img_items}</ul></div>'

    link_section = ''
    if info['links']:
        link_items = ''.join(f'<li><a href="{l["href"]}" target="_blank">{l["text"] or l["href"][:60]}</a> <span style="color:#555">{l["href"][:80]}</span></li>' for l in info['links'][:40])
        link_section = f'<div class="sec"><h3>🔗 Internal Links ({len(info["links"])})</h3><ul>{link_items}</ul></div>'

    meta_section = ''
    if info['meta']:
        meta_items = ''.join(f'<li><code>{json.dumps(m)[:120]}</code></li>' for m in info['meta'][:15])
        meta_section = f'<div class="sec"><h3>📋 Meta Tags ({len(info["meta"])})</h3><ul>{meta_items}</ul></div>'

    code_section = ''
    if info.get('code_blocks'):
        code_items = ''.join(f'<li><pre style="background:#1a1a2e;padding:8px;border-radius:4px;overflow-x:auto;font-size:0.75rem">{c[:300]}</pre></li>' for c in info['code_blocks'][:10])
        code_section = f'<div class="sec"><h3>💻 Code Blocks ({len(info["code_blocks"])})</h3><ul>{code_items}</ul></div>'

    viewer_html = f'''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Source: {title}</title>
<style>
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
body {{ font-family: 'Segoe UI', system-ui, sans-serif; background: #0a0a0f; color: #e2e8f0; }}
.header {{ background: #12121a; border-bottom: 1px solid #1e1e2e; padding: 16px 24px; display: flex; align-items: center; justify-content: space-between; position: sticky; top: 0; z-index: 10; }}
.header h1 {{ font-size: 1.1rem; color: #7c3aed; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 50vw; }}
.header .url {{ color: #64748b; font-size: 0.8rem; font-family: monospace; }}
.tabs {{ display: flex; gap: 4px; }}
.tab {{ padding: 6px 14px; background: #0a0a0f; border: 1px solid #1e1e2e; border-radius: 6px; cursor: pointer; font-size: 0.8rem; color: #64748b; }}
.tab.active {{ background: #7c3aed; color: #fff; border-color: #7c3aed; }}
.content {{ display: none; padding: 24px; }}
.content.active {{ display: block; }}
/* Source code view */
.source {{ background: #0d0d14; border: 1px solid #1e1e2e; border-radius: 8px; overflow: hidden; }}
.source pre {{ margin: 0; padding: 16px; font-family: 'Fira Code', 'Consolas', monospace; font-size: 0.8rem; line-height: 1.5; overflow-x: auto; white-space: pre-wrap; word-break: break-all; }}
.ln {{ color: #4a5568; user-select: none; display: inline-block; width: 3em; text-align: right; margin-right: 12px; }}
/* Architecture view */
.sec {{ margin-bottom: 24px; background: #12121a; border: 1px solid #1e1e2e; border-radius: 8px; padding: 16px; }}
.sec h3 {{ color: #a855f7; margin-bottom: 12px; font-size: 0.95rem; }}
.sec ul {{ list-style: none; }}
.sec li {{ padding: 6px 0; border-bottom: 1px solid #1e1e2e; font-family: monospace; font-size: 0.8rem; word-break: break-all; }}
.sec li:last-child {{ border-bottom: none; }}
.sec li a {{ color: #7c3aed; text-decoration: none; }}
.sec li a:hover {{ text-decoration: underline; }}
.badges {{ display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 16px; }}
.badge {{ padding: 4px 12px; border-radius: 20px; font-size: 0.75rem; background: #1a2e1a; color: #22c55e; border: 1px solid #22c55e; }}
.badge.info {{ background: #1e1e3a; color: #a855f7; border-color: #a855f7; }}
</style>
</head>
<body>
<div class="header">
  <div>
    <h1>📄 {title}</h1>
    <div class="url">{url}</div>
  </div>
  <div class="tabs">
    <div class="tab active" onclick="showTab('source',this)">📝 Source Code</div>
    <div class="tab" onclick="showTab('arch',this)">🏗 Architecture</div>
  </div>
</div>

<div id="source" class="content active">
  <div class="badges">
    <span class="badge">HTML</span>
    <span class="badge info">{len(html.split(chr(10)))} lines</span>
    <span class="badge info">{len(html):,} chars</span>
  </div>
  <div class="source"><pre>{numbered}</pre></div>
</div>

<div id="arch" class="content">
  {css_section}
  {js_section}
  {img_section}
  {link_section}
  {meta_section}
  {code_section}
</div>

<script>
function showTab(id, el) {{
  document.querySelectorAll('.content').forEach(c => c.classList.remove('active'));
  document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
  document.getElementById(id).classList.add('active');
  el.classList.add('active');
}}
</script>
</body>
</html>'''

    viewer_path = dest / "VIEW_SOURCE.html"
    viewer_path.write_text(viewer_html, encoding="utf-8")


def create_index(dest):
    """Create index page for the clone."""
    files = list(dest.rglob("*"))
    html_files = [f for f in files if f.suffix.lower() in ('.html', '.htm')]

    file_list = ""
    for f in sorted(html_files)[:100]:
        rel = f.relative_to(dest)
        icons = {'VIEW_SOURCE.html':'📝','SOURCE_RAW.html':'📄','INDEX.html':'📑'}
        icon = icons.get(str(rel), '🟩')
        file_list += f'<li><a href="{rel}">{icon} {rel}</a> <span style="color:#555">({f.stat().st_size:,} B)</span></li>\n'

    other = [f for f in files if f.suffix.lower() not in ('.html', '.htm') and f.is_file()]
    exts = {}
    for f in other:
        ext = f.suffix.lower() or '(no ext)'
        exts[ext] = exts.get(ext, 0) + 1
    type_list = ''.join(f'<li><strong>{ext}</strong>: {count} file{"s" if count>1 else ""}</li>' for ext, count in sorted(exts.items(), key=lambda x: -x[1])[:20])

    index_html = f'''<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Index - {dest.name}</title>
<style>
body{{font-family:system-ui,sans-serif;max-width:900px;margin:40px auto;padding:20px;background:#0a0a0f;color:#e2e8f0}}
h1{{color:#7c3aed}}h2{{color:#a855f7;margin-top:24px}}
a{{color:#7c3afd;text-decoration:none}}a:hover{{text-decoration:underline}}
ul{{list-style:none;padding:0}}li{{padding:5px 0;border-bottom:1px solid #1e1e2e;font-size:0.85rem}}
.stats{{background:#12121a;border:1px solid #1e1e2e;border-radius:8px;padding:16px;margin:16px 0}}
.note{{background:#1e1e3a;border:1px solid #7c3aed;border-radius:8px;padding:12px;margin:16px 0;font-size:0.85rem}}
</style></head>
<body>
<h1>⚡ Clone Index — {dest.name}</h1>
<div class="stats">
<strong>Total:</strong> {len(files)} files | <strong>Size:</strong> {fmt_size(sum(f.stat().st_size for f in files if f.is_file()))}
</div>
<div class="note">💡 <strong>VIEW_SOURCE.html</strong> = Full source code viewer with architecture breakdown (click to view)</div>
<h2>📄 Pages ({len(html_files)})</h2>
<ul>{file_list}</ul>
{"<h2>📦 Other File Types</h2><ul>"+type_list+"</ul>" if type_list else ""}
</body></html>'''

    (dest / "INDEX.html").write_text(index_html, encoding="utf-8")


def fmt_size(b):
    if b < 1024: return f"{b} B"
    if b < 1048576: return f"{b/1024:.1f} KB"
    return f"{b/1048576:.1f} MB"


def run_clone(job_id, url, name, opts):
    dest = SAVE_DIR / name
    dest.mkdir(exist_ok=True)

    with jobs_lock:
        jobs[job_id]["status"] = "running"
        jobs[job_id]["progress"] = 10

    try:
        # 1. Fetch raw source
        html = save_raw_source(url, dest)

        with jobs_lock:
            jobs[job_id]["progress"] = 40

        if html:
            # 2. Create source code viewer + architecture
            try:
                from urllib.parse import urljoin as _uj
                create_source_viewer(html, url, dest)
            except ImportError:
                # Without bs4, just save raw
                pass

            with jobs_lock:
                jobs[job_id]["progress"] = 70

            # 3. Also try wget for full asset download
            try:
                parsed = urlparse(url)
                cmd = [
                    "wget", "--mirror", "--no-clobber", "--page-requisites",
                    "--html-extension", "--convert-links",
                    "--restrict-file-names=windows", "--no-parent",
                    "--domains", parsed.netloc,
                    "--level", str(opts.get("depth", 3)),
                    "--wait", "0.3",
                    "-U", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                    "--reject", "*.exe,*.dll,*.bat",
                    "-P", str(dest / "assets"),
                    url,
                ]
                accept = []
                if opts.get("css", True): accept.append("css")
                if opts.get("js", True): accept.append("js")
                if opts.get("images", True): accept += ["png","jpg","jpeg","gif","svg","webp","ico"]
                if opts.get("fonts", True): accept += ["woff","woff2","ttf","eot"]
                if opts.get("python", True): accept.append("py")
                if opts.get("docs", True): accept += ["pdf","doc","docx","txt","md","json","xml","csv"]
                if opts.get("videos", False): accept += ["mp4","webm","avi","mov"]
                if opts.get("php", False): accept.append("php")
                if accept:
                    cmd += ["--accept", ",".join(accept)]

                proc = subprocess.Popen(
                    cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, bufsize=1,
                )
                with jobs_lock:
                    jobs[job_id]["process"] = proc

                file_count = 0
                for line in proc.stdout:
                    line = line.strip()
                    if 'saved' in line.lower():
                        file_count += 1
                        with jobs_lock:
                            jobs[job_id]["files"] = file_count
                            jobs[job_id]["speed"] = f"{file_count} files"

                # Don't wait for wget — it's a background bonus
                # proc.wait()  # Don't block on wget
            except Exception:
                pass

            with jobs_lock:
                jobs[job_id]["progress"] = 90

        else:
            # Failed to fetch
            with jobs_lock:
                jobs[job_id]["status"] = "error"
                jobs[job_id]["error"] = f"Could not fetch {url}"
                return

        # 4. Create index
        create_index(dest)

        # Calculate results
        # Move assets files up to main dest
        assets_dir = dest / "assets"
        if assets_dir.exists():
            for f in assets_dir.rglob("*"):
                if f.is_file():
                    target = dest / f.relative_to(assets_dir)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if not target.exists():
                        shutil.copy2(f, target)
            shutil.rmtree(assets_dir)

        total_files = sum(1 for _ in dest.rglob("*") if _.is_file())
        total_size = sum(f.stat().st_size for f in dest.rglob("*") if f.is_file())

        with jobs_lock:
            jobs[job_id]["status"] = "done"
            jobs[job_id]["progress"] = 100
            jobs[job_id]["files"] = total_files
            jobs[job_id]["size"] = total_size
            jobs[job_id]["path"] = str(dest)
            jobs[job_id]["speed"] = ""

    except Exception as e:
        with jobs_lock:
            jobs[job_id]["status"] = "error"
            jobs[job_id]["error"] = str(e)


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


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args): pass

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

    def send_text(self, text, content_type="text/html; charset=utf-8", code=200):
        self.send_bytes(text.encode("utf-8", errors="replace"), content_type, code=code)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        qs = parse_qs(parsed.query)

        if path in ("/", "/index.html"):
            idx = BASE_DIR / "index.html"
            if idx.exists(): self.send_bytes(idx.read_bytes(), "text/html; charset=utf-8")
            else: self.send_json({"error": "index.html not found"}, 404)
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
            if not target.is_dir(): self.send_json({"error": "Not found"}, 404); return
            for candidate in ["INDEX.html", "VIEW_SOURCE.html", "index.html"]:
                f = target / candidate
                if f.exists():
                    self.send_bytes(f.read_bytes(), "text/html; charset=utf-8")
                    return
            html_files = list(target.rglob("*.html"))
            if html_files: self.send_bytes(html_files[0].read_bytes(), "text/html; charset=utf-8")
            else: self.send_json({"error": "No HTML found"}, 404)
            return

        if path == "/download":
            fp = unquote(qs.get("path", [""])[0])
            t = Path(fp)
            if not t.exists() or not t.is_file(): self.send_json({"error": "Not found"}, 404); return
            self.send_bytes(t.read_bytes(), "application/octet-stream", t.name)
            return

        if path == "/zip":
            dp = unquote(qs.get("path", [""])[0])
            t = Path(dp)
            if not t.exists() or not t.is_dir(): self.send_json({"error": "Not found"}, 404); return
            try:
                self.send_bytes(make_zip(t), "application/zip", t.name + ".zip")
            except Exception as e:
                self.send_json({"error": str(e)}, 500)
            return

        self.send_json({"error": "Not found"}, 404)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")

        if path == "/clone":
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length))
            url = body.get("url", "").strip()
            if not url: self.send_json({"error": "No URL"}, 400); return
            if not url.startswith("http"): url = "https://" + url
            name = body.get("name", "").strip()
            if not name: name = urlparse(url).netloc.replace(".", "_").replace(":", "_")
            name = "".join(c if c.isalnum() or c in "-_" else "_" for c in name)
            # Avoid double .html
            if name.endswith(".html") or name.endswith(".htm"):
                name = name.rsplit(".", 1)[0]

            job_id = str(uuid.uuid4())[:8]
            opts = {k: body.get(k, d) for k, d in {
                "css": True, "js": True, "images": True, "fonts": True,
                "videos": False, "python": True, "docs": True, "php": False,
                "other": False, "depth": 3,
            }.items()}

            with jobs_lock:
                jobs[job_id] = {
                    "id": job_id, "url": url, "name": name,
                    "status": "queued", "progress": 0, "files": 0,
                    "size": 0, "speed": "", "error": "",
                    "path": str(SAVE_DIR / name),
                    "process": None, "thread": None,
                }

            t = threading.Thread(target=run_clone, args=(job_id, url, name, opts), daemon=True)
            with jobs_lock: jobs[job_id]["thread"] = t
            t.start()
            self.send_json({"id": job_id, "name": name, "status": "queued", "path": str(SAVE_DIR / name)})
            return

        self.send_json({"error": "Not found"}, 404)

    def do_DELETE(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")
        qs = parse_qs(parsed.query)

        if path.startswith("/cancel/"):
            jid = path.split("/")[-1]
            with jobs_lock:
                if jid in jobs and jobs[jid].get("process"):
                    jobs[jid]["process"].terminate(); jobs[jid]["status"] = "cancelled"
            self.send_json({"ok": True}); return

        if path == "/cancel-all":
            with jobs_lock:
                for j in jobs.values():
                    if j.get("process") and j["status"] == "running":
                        j["process"].terminate(); j["status"] = "cancelled"
            self.send_json({"ok": True}); return

        if path == "/delete":
            t = Path(unquote(qs.get("path", [""])[0]))
            if t.exists():
                if t.is_dir(): shutil.rmtree(t)
                else: t.unlink()
            self.send_json({"ok": True}); return

        if path == "/delete-all":
            for p in SAVE_DIR.iterdir():
                if p.is_dir(): shutil.rmtree(p)
                else: p.unlink()
            self.send_json({"ok": True}); return

        self.send_json({"error": "Not found"}, 404)

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()


def main():
    socketserver.TCPServer.allow_reuse_address = True
    lib = "full (requests+bs4)" if HAS_FULL else "basic (curl only)"
    print(f"""
  ╔══════════════════════════════════════════╗
  ║      CLONE MACHINE SERVER v3.0           ║
  ║                                          ║
  ║  Open:  http://localhost:{PORT}            ║
  ║  Clones: {SAVE_DIR}
  ║  Mode:  {lib}
  ║                                          ║
  ║  Ctrl+C to stop                          ║
  ╚══════════════════════════════════════════╝
    """)
    server = HTTPServer(("0.0.0.0", PORT), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
        with jobs_lock:
            for j in jobs.values():
                if j.get("process"): j["process"].terminate()
        server.shutdown()


if __name__ == "__main__":
    main()
