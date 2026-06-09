# Site Cloner — Offline Website Cloning Tool

A web-based tool to clone any website for offline browsing and learning. Built with a Python backend (wget-powered) and a dark-themed vanilla JS frontend.

![Python](https://img.shields.io/badge/python-3.8+-blue?style=flat-square)
![License](https://img.shields.io/badge/license-MIT-green?style=flat-square)
![No Framework](https://img.shields.io/badge/frontend-vanilla_JS-orange?style=flat-square)

## Features

- **Clone any website** — Enter a URL and download the entire site for offline use
- **Smart crawling** — wget recursive download with automatic link conversion for offline browsing
- **Selective download** — Choose what to include: CSS, JavaScript, images, fonts, videos, PDFs
- **Depth control** — Single page, shallow, deep, or unlimited (whole site)
- **Batch mode** — Paste multiple URLs and clone them all in sequence
- **File manager** — Browser, preview, download, and delete your saved clones
- **Real-time progress** — Live progress bar, file count, and download speed
- **Offline-ready** — All links are rewritten to work locally with no internet needed

## Screenshots

Dashboard with job queue, file manager, and live preview panel.

## Requirements

- Python 3.8+
- wget (usually pre-installed on Linux)

## Quick Start

```bash
# Clone the repo
git clone https://github.com/YOUR_USERNAME/site-cloner.git
cd site-cloner

# Start the server
python3 server.py

# Open in browser
# http://localhost:5555
```

## How It Works

1. Enter a target URL in the web UI
2. Choose download options (CSS, JS, images, depth, etc.)
3. Click **Start Clone** — the server spawns a wget process in the background
4. Watch real-time progress in the Jobs panel
5. Once done, browse your saved site in the Files tab or preview directly

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/` | Serve the web UI |
| GET | `/health` | Server status |
| GET | `/jobs` | List all clone jobs |
| GET | `/files` | List saved clones |
| GET | `/browse?path=...` | View a cloned site |
| GET | `/download?path=...` | Download a file |
| POST | `/clone` | Start a new clone job |
| DELETE | `/cancel/:id` | Cancel a running job |
| DELETE | `/cancel-all` | Cancel all jobs |
| DELETE | `/delete?path=...` | Delete a saved clone |
| DELETE | `/delete-all` | Delete all saved clones |

### Start Clone (POST /clone)

```json
{
  "url": "https://example.com",
  "name": "example_com",
  "css": true,
  "js": true,
  "images": true,
  "fonts": true,
  "videos": false,
  "docs": false,
  "depth": 3,
  "concurrent": 3
}
```

## Options

| Option | Default | Description |
|--------|---------|-------------|
| CSS | on | Download stylesheets |
| JS | on | Download JavaScript files |
| Images | on | Download images (PNG, JPG, SVG, etc.) |
| Fonts | on | Download web fonts |
| Videos | off | Download video files |
| Docs | off | Download PDFs and documents |
| Depth | 3 | How many levels deep to crawl (0 = unlimited) |
| Concurrent | 3 | Download speed/aggressiveness |

## Tech Stack

- **Backend:** Python 3 + http.server + wget
- **Frontend:** Vanilla HTML5 + CSS3 + JavaScript
- **Dependencies:** Only wget (everything else is stdlib)

## Saved Clones

All cloned sites are saved in the `clones/` directory, organized by the name you give them. Each site is fully self-contained with converted links for offline use.

## License

MIT
