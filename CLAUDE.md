# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

spotDL is a Python CLI tool and library that downloads songs by finding them on YouTube Music and embedding metadata (album art, lyrics, etc.). Song metadata comes from Chosic-format CSV playlist files; the downloader itself makes no Spotify API calls. The CSVs come from Chosic's web exporter or from `scripts/export_playlists.py`, which reads playlists through the Spotify Web API with a personal app. Built with Python 3.13+, uses Hatchling as build backend and `uv` as package manager.

## Common Commands

```bash
# Install dependencies
uv sync

# Run the tool (CSV file as input)
uv run spotdl download playlist.csv --cookie-file cookies.txt

# Run all tests (uses VCR cassettes by default)
uv run pytest

# Run a single test file
uv run pytest tests/test_matching.py -vvv

# Run tests with real network calls
uv run pytest --disable-vcr

# Linting (all must pass in CI)
uv run pylint --fail-under 10 --limit-inference-results 0 --disable=R0917 ./spotdl
uv run mypy --ignore-missing-imports --follow-imports silent --install-types --non-interactive ./spotdl
uv run black --check ./spotdl
uv run isort --check --diff ./spotdl

# Auto-fix formatting
uv run black ./spotdl
uv run isort ./spotdl

# Build standalone executable
uv run python ./scripts/build.py
```

In Claude Code sessions on Rhys's Mac, `UV_DEFAULT_INDEX` and `UV_INDEX_URL` point at an internal mirror, so a plain `uv run`, `uv sync` or `uv lock` silently rewrites every `uv.lock` source onto it. The fork is public and must resolve from public PyPI: use `uv run --frozen`, and to update the lock clear the variables (`UV_DEFAULT_INDEX= UV_INDEX_URL= uv lock --upgrade-package <pkg>`). Afterwards `grep -oE 'https?://[^/"]+' uv.lock | sort -u` must print only `pypi.org` and `files.pythonhosted.org`.

FFmpeg and Deno are required at runtime. Install FFmpeg via `brew install ffmpeg` or run `spotdl --download-ffmpeg`. Install Deno via `brew install deno` (needed by yt-dlp for YouTube signature solving).

## Architecture

**Entry point:** `spotdl/console/entry_point.py` → `console_entry_point()` (CLI via `spotdl` command or `python -m spotdl`)

**Public API:** The `Spotdl` class in `spotdl/__init__.py` is the programmatic interface.

**Key packages:**

- `spotdl/console/` — CLI operation handlers: `download`, `save`, `sync`, `meta`, `url`, `web`
- `spotdl/download/downloader.py` — Core `Downloader` class orchestrating search → download → convert → embed metadata. Injects YouTube thumbnails as cover art when `cover_url` is None.
- `spotdl/providers/audio/` — Audio source backends (YouTube, YouTubeMusic, SoundCloud, BandCamp, Piped)
- `spotdl/providers/lyrics/` — Lyrics source backends (Genius, AzLyrics, MusixMatch, Synced)
- `spotdl/types/` — Data models: `Song`, `Album`, `Artist`, `Playlist`, `Saved`. Album/Artist/Playlist/Saved types are stubbed (raise `NotImplementedError`).
- `spotdl/utils/` — Shared utilities (CSV parser, search/matching, metadata embedding, FFmpeg, config, formatters)
- `spotdl/utils/csv.py` — Parses Chosic-format CSV files into `Song` objects
- `spotdl/utils/spotify.py` — Stub module (Spotify API removed). `SpotifyClient` raises `RuntimeError`.

**Data flow:** CLI args → `parse_query()` routes `.csv` files to `parse_csv()` which creates `Song` objects → `Downloader` searches audio providers for YouTube matches (using ISRC codes) → downloads via `yt-dlp` (with optional `--delay` between requests) → converts with FFmpeg → embeds metadata via `utils/metadata.py`

**Web mode:** `spotdl web` starts a FastAPI/Uvicorn server with a web UI. Spotify-dependent API routes return HTTP 410.

## CSV Input Format

Songs are imported from Chosic-format CSV files, exported by [Chosic](https://www.chosic.com/spotify-playlist-exporter/) or by `scripts/export_playlists.py`. Required columns: `Song`, `Artist`, `Duration`, `Spotify Track Id`, `ISRC`. Optional: `Album`, `Album Date`, `Genres`, `Popularity`, `#`. The exporter leaves out `Genres` and `Popularity`: since 2026, Spotify no longer serves them (or audio features such as BPM) to personal apps.

## DJ playlist sync

Rhys's own workflow, outside the `spotdl` package. The project skill `.claude/skills/dj-sync/` (`/dj-sync`) drives it:

- `scripts/playlists.tsv`: the synced playlists, one per line, tab-separated: folder key (the folder under `~/Library/Mobile Documents/com~apple~CloudDocs/Documents/DJ Music/spotdl/`), CSV filename (only used with Chosic exports), Spotify playlist ID. `uv run --frozen python scripts/export_playlists.py --list` prints every playlist ID.
- `scripts/export_playlists.py`: writes one CSV per playlist. One-time setup: a Spotify app with redirect URI `http://127.0.0.1:9900/`, its client ID in `~/.spotdl/spotify.json` (`{"client_id": "..."}`). The first run opens a browser login (PKCE); the token is cached in `~/.spotdl/spotify-token.json` and refreshed after that. It reads `/playlists/{id}/items`; the old `/tracks` endpoint returns 403 for personal apps.
- `scripts/download-playlists.zsh [key ...]`: exports into `.spotdl-exports/`, then runs `spotdl download` per playlist and prints a summary; per-playlist logs go to `.spotdl-logs/`. Existing files are skipped by filename, so a Spotify rename (title or artist list) downloads a second copy. Rename the old file to the new name before syncing. `SPOTDL_CSV_DIR=<dir>` skips the export and reads Chosic CSVs from that folder instead.
- In Claude Code sessions, the network proxy must allow `api.spotify.com`, `accounts.spotify.com`, `music.youtube.com`, `www.youtube.com`, `googlevideo.com` and `ytimg.com` (all allowlisted as of 2026-12-11).

## Code Style

- **Formatter:** black, **Import sorting:** isort (profile=black)
- **Line length:** 100 characters, **Indent:** 4 spaces
- **Docstrings:** One-liner summary, then `### Args`, `### Returns`, `### Errors`, `### Notes` sections
- **Pylint** must score 10/10. Globally disabled: R0902, R0913, R0915, R0912, R0801, R0903, R0914, W0703, W0640

## Testing

- Tests use `vcrpy` to record/replay HTTP interactions (cassettes in `tests/*/cassettes/`)
- `conftest.py` patches `subprocess.Popen` (FFmpeg) and mocks download methods
- Uses `pytest-asyncio` with `asyncio_mode = "auto"`
- Some tests are excluded in CI (require live network): `test_ffmpeg.py`, `test_metadata.py`, `test_youtube.py`, `test_entry_point.py`, `test_init.py`

## Key Dependencies

- `yt-dlp` + `yt-dlp-ejs` — YouTube downloading with JS challenge solving (requires Deno runtime)
- `ytmusicapi` — YouTube Music search and matching
- `mutagen` — Audio metadata embedding
- `rapidfuzz` — Fuzzy string matching for song matching
- `fastapi` + `uvicorn` — Web UI server

## Known Issues

`docs/youtube-download-findings.md` records every YouTube download failure diagnosed so far (2026-08-21 to 2026-12-11), newest last. Read it before re-diagnosing a "YT-DLP download error" or "blocked by YouTube Music":

- A false-positive "blocked by YouTube Music" preflight check — fixed; the check searched unfiltered while downloads filter by `songs`/`videos`.
- An unfixed `pytube` `KeyError: 'webCommandMetadata'` in the `youtube` provider (~4/310 songs) — left as-is, since `youtube-music` is the better provider and supports ISRC matching.
- YouTube's GVS PO Token / SABR experiments, which silently drop all https audio formats for a client. They reached `web_music` (worked around with `web_embedded`, sections 3–4), then `web_embedded` too (section 5). Since 2026-12-11 no client is forced: yt-dlp 2026.12.6's default choice is the one that still returns audio, so `~/.spotdl/config.json` has `"yt_dlp_args": null` and the playlist script passes nothing unless `SPOTDL_YTDLP_ARGS` is set.
- yt-dlp's JS challenge solver (yt-dlp-ejs, run by Deno) breaks when YouTube ships a new player: `Signature solving failed` then `Only images are available for download` (section 5).

When every new track fails, the fix so far has always been: update yt-dlp and yt-dlp-ejs in `uv.lock` first, then probe every client, default included, with `yt-dlp -f bestaudio -g`. A single song that fails with `Sign in to confirm your age` was matched to an age-restricted music video: search YouTube Music's `songs` results for the audio-only release and download that instead.

The doc also lists dead ends already ruled out (throttling, video-specific formats, stale partials) and two diagnostic techniques: run `yt-dlp` directly with `-v` to see the real error (spotdl suppresses it via `no_warnings`), and call `extract_info(url, download=False)` to separate metadata extraction from the byte-transfer stage.
