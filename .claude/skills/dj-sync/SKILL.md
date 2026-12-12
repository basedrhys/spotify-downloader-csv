---
name: dj-sync
description: Sync Rhys's DJ playlists from Spotify into his iCloud "DJ Music/spotdl" folders — export fresh playlist CSVs straight from Spotify, download only the new songs, retry failures once, and report what's still missing. Use for "sync my DJ playlists", "pull down my new songs", "download the latest from Spotify", "update heavy EDM", or /dj-sync.
---

# DJ playlist sync

Run everything from this repo's root (a CSV fork of spotDL). One script does both halves:

- `scripts/export_playlists.py` reads each playlist from the Spotify Web API (Rhys's own app, PKCE login cached in `~/.spotdl/spotify-token.json`) and writes Chosic-format CSVs into `.spotdl-exports/`.
- `scripts/download-playlists.zsh` runs the export, then `spotdl download` per playlist into `~/Library/Mobile Documents/com~apple~CloudDocs/Documents/DJ Music/spotdl/<folder key>`. Songs whose file already exists are skipped, so only new ones download.

The synced playlists are in `scripts/playlists.tsv` (folder key, CSV filename, Spotify playlist ID; tab-separated).

## Steps

1. Run the sync in the background, all playlists or the keys Rhys named:

   ```bash
   ./scripts/download-playlists.zsh [key ...] > /tmp/dj-sync.log 2>&1
   ```

   Wait for the completion notification; don't poll.
2. Read the `Summary` block at the end of `/tmp/dj-sync.log`, then for each playlist with error lines, grep `.spotdl-logs/<key>.log` for `Error|LookupError` (the failing URL is on the line after `AudioProviderError`).
3. If any playlist had errors, retry just those keys once, reusing this run's CSVs:

   ```bash
   SPOTDL_CSV_DIR=.spotdl-exports ./scripts/download-playlists.zsh <key ...> > /tmp/dj-sync-retry.log 2>&1
   ```

   `YT-DLP download error` is often transient and clears on a retry. `LookupError: No results found` means YouTube Music has no match; retrying won't help, so report it rather than retrying again.
4. Report to Rhys: a table per playlist (new songs, total files, still failing), the downloaded song names (`Downloaded "..."` lines in the logs), and each song still missing with its reason.

## When something breaks

- **Export asks for a login or fails with 400/401:** the cached token was revoked. Run `uv run --frozen python scripts/export_playlists.py --list` in the background; it opens a Spotify page in the browser. Tell Rhys to click Agree; the app's redirect URI is `http://127.0.0.1:9900/`.
- **403 from a Spotify endpoint:** Spotify changed the API again (in 2026 it moved `/playlists/{id}/tracks` to `/items` and stopped serving genres and popularity to personal apps). Probe the endpoints with the cached token before changing code.
- **Spotify hosts refused (curl code 000):** the Apple Claude Code network sandbox needs `api.spotify.com` and `accounts.spotify.com`. Rhys adds them in the ACC Dashboard's Domains tab; don't edit the allowlist yourself.
- **Downloads keep failing (every new song, not one or two):** read `docs/youtube-download-findings.md` first, newest section last. The usual fix is a yt-dlp bump: `UV_DEFAULT_INDEX= UV_INDEX_URL= uv lock --upgrade-package yt-dlp --upgrade-package yt-dlp-ejs && UV_DEFAULT_INDEX= UV_INDEX_URL= uv sync --frozen` (clearing those variables keeps the lock on public PyPI; the fork is public). Then probe clients with `yt-dlp -f bestaudio -g`, default included.
- **Adding a playlist:** find its ID with `uv run --frozen python scripts/export_playlists.py --list`, add a tab-separated line to `scripts/playlists.tsv`. The folder key is the iCloud folder name; the CSV filename only matters for the Chosic fallback.
- **Using Chosic exports instead:** `SPOTDL_CSV_DIR=~/Downloads ./scripts/download-playlists.zsh` skips the Spotify export and reads CSVs named as in `playlists.tsv`.
