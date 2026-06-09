# Site Cloner — Offline Website Cloning Tool

A web-based tool to clone any website for offline browsing and learning. Built with a Python backend (wget-powered) and a dark-themed vanilla JS frontend.

![Python](https://img.shields.io/badge/python-3.8+-blue?style=flat-square)
![License](https://img.shields.io/badge/license-MIT-green?style=flat-square)
![No Framework](https://img.shields.io/badge/frontend-vanilla_JS-orange?style=flat-square)

## Features

- **Clone any website** — Enter a URL and download the entire site for offline use
- **Smart crawling** — wget recursive download with automatic link conversion for offline browsing
- **Selective download** — Choose what to include: CSS, JS, images, fonts, videos, Python files
- **Depth control** — Single page, shallow, deep, or unlimited (whole site)
- **Batch mode** — Paste multiple URLs and clone them all in sequence
- **File manager** — Browse, preview, copy path, download ZIP, delete your saved clones
- **Real-time progress** — Live progress bar, file count, and download speed
- **Download as ZIP** — Download any cloned site as a ZIP file to your local machine
- **Copy file path** — One-click copy of the full filesystem path to clipboard
- **Offline-ready** — All links rewritten to work locally with no internet needed

## Quick Start

```bash
git clone https://github.com/YOUR_USERNAME/site-cloner.git
cd site-cloner
python3 server.py
# Open http://localhost:5555
```

## How It Works

1. Enter a target URL in the web UI
2. Choose download options (CSS, JS, images, depth, etc.)
3. Click **Start Clone** — spawns wget in the background
4. Watch real-time progress in the Jobs panel
5. Once done, browse in Files tab — preview, copy path, or download ZIP

## API

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/` | Web UI |
| GET | `/health` | Server status |
| GET | `/jobs` | List all jobs |
| GET | `/files` | List saved clones |
| GET | `/browse?path=...` | View cloned site HTML |
| GET | `/download?path=...` | Download single file |
| GET | `/zip?path=...` | Download folder as ZIP |
| POST | `/clone` | Start clone job |
| DELETE | `/cancel/:id` | Cancel a job |
| DELETE | `/cancel-all` | Cancel all jobs |
| DELETE | `/delete?path=...` | Delete a clone |
| DELETE | `/delete-all` | Delete all clones |

### POST /clone body:

```json
{
  "url": "https://example.com",
  "name": "example_com",
  "css": true,
  "js": true,
  "images": true,
  "fonts": true,
  "videos": false,
  "python": true,
  "depth": 3
}
```

## Tech Stack

- **Backend:** Python 3 + http.server + wget
- **Frontend:** Vanilla HTML5 + CSS3 + JavaScript
- **Dependencies:** Only wget (everything else is stdlib)

## License

MIT
