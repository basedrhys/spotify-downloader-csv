#!/usr/bin/env python3
"""
Export Spotify playlists to Chosic-format CSV files, so the downloader can read them.

Usage:
    uv run --frozen python scripts/export_playlists.py --list
    uv run --frozen python scripts/export_playlists.py --out-dir DIR [playlist-key ...]

`--list` prints your playlists with their IDs. `--out-dir` writes one CSV per playlist in
`scripts/playlists.tsv` (or just the keys given), named as Chosic would name it, so
`scripts/download-playlists.zsh` picks it up unchanged.

Setup, once:
- Create an app at https://developer.spotify.com/dashboard with the redirect URI
  `http://127.0.0.1:9900/`.
- Put its client ID in `~/.spotdl/spotify.json` as `{"client_id": "..."}`.

The first run opens a Spotify login in the browser (PKCE, so no client secret). The token
is cached in `~/.spotdl/spotify-token.json` and refreshed silently after that.

Columns written: the five the CSV parser requires (Song, Artist, Duration, Spotify Track
Id, ISRC) plus #, Added At, Album, Album Date and Explicit. Chosic's other columns (BPM,
Energy, Key, Popularity, Genres, ...) are left out: Spotify no longer serves that data to
personal (development mode) apps, and the downloader does not need it.
"""

import argparse
import base64
import csv
import hashlib
import json
import secrets
import sys
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Dict, List, Optional

import requests

REPO = Path(__file__).resolve().parent.parent
PLAYLISTS_TSV = REPO / "scripts" / "playlists.tsv"
CONFIG_DIR = Path.home() / ".spotdl"
CLIENT_FILE = CONFIG_DIR / "spotify.json"
TOKEN_FILE = CONFIG_DIR / "spotify-token.json"

ACCOUNTS = "https://accounts.spotify.com"
API = "https://api.spotify.com/v1"
# Must match the app's redirect URI exactly, trailing slash included.
REDIRECT_HOST, REDIRECT_PORT = "127.0.0.1", 9900
REDIRECT_URI = f"http://{REDIRECT_HOST}:{REDIRECT_PORT}/"
SCOPES = "playlist-read-private playlist-read-collaborative"
LOGIN_TIMEOUT_S = 300

COLUMNS = [
    "#",
    "Song",
    "Artist",
    "Added At",
    "Duration",
    "Album",
    "Album Date",
    "Spotify Track Id",
    "ISRC",
    "Explicit",
]
# Spotify's 2026 API puts each playlist entry under "item"; the old /tracks endpoint, which
# used "track", returns 403 for personal apps.
ITEM_FIELDS = (
    "next,items(added_at,is_local,item(type,id,name,duration_ms,explicit,"
    "external_ids(isrc),artists(name),album(name,release_date)))"
)


def read_playlists() -> List[Dict[str, str]]:
    """
    Read folder key, CSV filename and Spotify playlist ID from playlists.tsv.

    ### Returns
    - One dict per playlist with keys `key`, `csv` and `id`.
    """

    playlists = []
    for line in PLAYLISTS_TSV.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        key, csv_name, playlist_id = line.split("\t")
        playlists.append({"key": key, "csv": csv_name, "id": playlist_id})

    return playlists


def client_id() -> str:
    """
    Read the Spotify app's client ID from ~/.spotdl/spotify.json.

    ### Returns
    - The client ID.
    """

    if not CLIENT_FILE.exists():
        sys.exit(
            f'Missing {CLIENT_FILE}; create it with {{"client_id": "<your app\'s ID>"}}'
        )

    return json.loads(CLIENT_FILE.read_text(encoding="utf-8"))["client_id"]


def save_token(token: dict) -> dict:
    """
    Stamp a token response with its expiry time and cache it, readable only by you.

    ### Args
    - token: The JSON body from Spotify's token endpoint.

    ### Returns
    - The stamped token.
    """

    token["expires_at"] = time.time() + token["expires_in"] - 60
    TOKEN_FILE.write_text(json.dumps(token), encoding="utf-8")
    TOKEN_FILE.chmod(0o600)

    return token


def login(cid: str) -> dict:
    """
    Run the browser login (authorization code with PKCE) and cache the token.

    ### Args
    - cid: The Spotify app's client ID.

    ### Returns
    - The token.
    """

    verifier = secrets.token_urlsafe(64)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .rstrip(b"=")
        .decode()
    )
    state = secrets.token_urlsafe(16)
    url = f"{ACCOUNTS}/authorize?" + urllib.parse.urlencode(
        {
            "client_id": cid,
            "response_type": "code",
            "redirect_uri": REDIRECT_URI,
            "scope": SCOPES,
            "state": state,
            "code_challenge_method": "S256",
            "code_challenge": challenge,
        }
    )

    result: Dict[str, str] = {}

    class Callback(BaseHTTPRequestHandler):
        """Catch Spotify's redirect back to the local callback URL."""

        def do_GET(self):  # pylint: disable=invalid-name
            """Record the query parameters and tell the browser it can close."""

            parsed = urllib.parse.urlparse(self.path)
            if parsed.path != "/":
                self.send_response(404)
                self.end_headers()
                return
            result.update(
                {k: v[0] for k, v in urllib.parse.parse_qs(parsed.query).items()}
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"Spotify login done. You can close this tab.")

        def log_message(self, *args):  # pylint: disable=arguments-differ
            """Keep the request log out of the terminal."""

    server = HTTPServer((REDIRECT_HOST, REDIRECT_PORT), Callback)
    server.timeout = 5
    print(
        f"Opening Spotify login in your browser. If it doesn't open, visit:\n{url}",
        flush=True,
    )
    webbrowser.open(url)
    deadline = time.time() + LOGIN_TIMEOUT_S
    while not result and time.time() < deadline:
        server.handle_request()
    server.server_close()

    if not result:
        sys.exit(f"Spotify login timed out after {LOGIN_TIMEOUT_S} s")
    if result.get("state") != state or "code" not in result:
        sys.exit(f"Spotify login failed: {result.get('error', 'state mismatch')}")

    response = requests.post(
        f"{ACCOUNTS}/api/token",
        data={
            "grant_type": "authorization_code",
            "code": result["code"],
            "redirect_uri": REDIRECT_URI,
            "client_id": cid,
            "code_verifier": verifier,
        },
        timeout=30,
    )
    response.raise_for_status()

    return save_token(response.json())


def access_token(force_refresh: bool = False) -> str:
    """
    Return a valid access token: cached, refreshed, or from a fresh browser login.

    ### Args
    - force_refresh: Refresh even if the cached token has not expired yet.

    ### Returns
    - The access token.
    """

    cid = client_id()
    token = (
        json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
        if TOKEN_FILE.exists()
        else None
    )

    if token and not force_refresh and token["expires_at"] > time.time():
        return token["access_token"]

    if token and token.get("refresh_token"):
        response = requests.post(
            f"{ACCOUNTS}/api/token",
            data={
                "grant_type": "refresh_token",
                "refresh_token": token["refresh_token"],
                "client_id": cid,
            },
            timeout=30,
        )
        if response.ok:
            refreshed = response.json()
            # Spotify only sometimes rotates the refresh token.
            refreshed.setdefault("refresh_token", token["refresh_token"])
            return save_token(refreshed)["access_token"]

    return login(cid)["access_token"]


def api_get(url: str, params: Optional[dict] = None) -> dict:
    """
    GET a Spotify Web API URL, refreshing an expired token and waiting out rate limits.

    ### Args
    - url: A full API URL, or a path relative to /v1.
    - params: Query parameters.

    ### Returns
    - The JSON body.
    """

    if not url.startswith("https://"):
        url = f"{API}/{url.lstrip('/')}"

    refreshed = False
    while True:
        response = requests.get(
            url,
            params=params,
            headers={
                "Authorization": f"Bearer {access_token(force_refresh=refreshed)}"
            },
            timeout=30,
        )
        if response.status_code == 401 and not refreshed:
            refreshed = True
            continue
        if response.status_code == 429:
            wait = int(response.headers.get("Retry-After", "5"))
            print(f"  rate limited, waiting {wait} s", flush=True)
            time.sleep(wait)
            continue
        if not response.ok:
            raise RuntimeError(
                f"{response.status_code} from {url}: {response.text[:300]}"
            )

        return response.json()


def list_playlists() -> None:
    """
    Print every playlist in your library with its ID, owner and track count.
    """

    page = api_get("me/playlists", {"limit": 50})
    while True:
        for playlist in page["items"]:
            if playlist is None:
                continue
            tracks = (playlist.get("tracks") or playlist.get("items") or {}).get(
                "total", "?"
            )
            owner = playlist["owner"].get("display_name") or playlist["owner"]["id"]
            print(f"{playlist['id']}\t{tracks}\t{owner}\t{playlist['name']}")
        if not page.get("next"):
            break
        page = api_get(page["next"])


def format_duration(duration_ms: int) -> str:
    """
    Format milliseconds as MM:SS, or H:MM:SS past an hour, like Chosic.

    ### Args
    - duration_ms: Track length in milliseconds.

    ### Returns
    - The formatted duration.
    """

    minutes, seconds = divmod(duration_ms // 1000, 60)
    if minutes < 60:
        return f"{minutes:02d}:{seconds:02d}"
    hours, minutes = divmod(minutes, 60)

    return f"{hours}:{minutes:02d}:{seconds:02d}"


def export_playlist(playlist_id: str, out_path: Path) -> int:
    """
    Write one playlist's tracks to a Chosic-format CSV.

    ### Args
    - playlist_id: Spotify playlist ID.
    - out_path: CSV file to write.

    ### Returns
    - The number of tracks written.
    """

    items = []
    page = api_get(
        f"playlists/{playlist_id}/items", {"limit": 100, "fields": ITEM_FIELDS}
    )
    while True:
        items.extend(page["items"])
        if not page.get("next"):
            break
        page = api_get(page["next"])

    # Local files, podcast episodes and removed tracks have no Spotify track to match.
    tracks = [
        (entry["added_at"], entry["item"])
        for entry in items
        if entry.get("item")
        and not entry.get("is_local")
        and entry["item"].get("type") == "track"
        and entry["item"].get("id")
    ]
    skipped = len(items) - len(tracks)

    rows = []
    for position, (added_at, track) in enumerate(tracks, start=1):
        rows.append(
            {
                "#": position,
                "Song": track["name"],
                "Artist": ",".join(a["name"] for a in track["artists"]),
                "Added At": (added_at or "")[:10],
                "Duration": format_duration(track["duration_ms"]),
                "Album": track["album"]["name"],
                "Album Date": track["album"].get("release_date") or "",
                "Spotify Track Id": track["id"],
                "ISRC": (track.get("external_ids") or {}).get("isrc", ""),
                "Explicit": "yes" if track.get("explicit") else "no",
            }
        )

    tmp_path = out_path.with_suffix(".csv.tmp")
    with open(tmp_path, "w", encoding="utf-8", newline="") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    tmp_path.replace(out_path)

    missing_isrc = sum(1 for row in rows if not row["ISRC"])
    notes = [f"{skipped} local/unavailable skipped"] if skipped else []
    if missing_isrc:
        notes.append(f"{missing_isrc} without ISRC")
    print(
        f"  {len(rows)} tracks -> {out_path}"
        + (f" ({', '.join(notes)})" if notes else "")
    )

    return len(rows)


def main() -> None:
    """
    Parse arguments and list or export playlists.
    """

    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", maxsplit=1)[0])
    parser.add_argument(
        "--list", action="store_true", help="print your playlists and IDs"
    )
    parser.add_argument("--out-dir", type=Path, help="directory to write the CSVs into")
    parser.add_argument(
        "keys", nargs="*", help="playlist keys from playlists.tsv (default: all)"
    )
    args = parser.parse_args()

    if args.list:
        list_playlists()
        return
    if args.out_dir is None:
        parser.error("--out-dir is required unless --list is given")

    playlists = read_playlists()
    if args.keys:
        unknown = set(args.keys) - {p["key"] for p in playlists}
        if unknown:
            parser.error(f"unknown playlist key(s): {', '.join(sorted(unknown))}")
        playlists = [p for p in playlists if p["key"] in args.keys]

    args.out_dir.mkdir(parents=True, exist_ok=True)
    failed = []
    for step, playlist in enumerate(playlists, start=1):
        print(f"[{step}/{len(playlists)}] {playlist['key']}", flush=True)
        try:
            export_playlist(playlist["id"], args.out_dir / playlist["csv"])
        except RuntimeError as error:
            print(f"  FAILED: {error}", flush=True)
            failed.append(playlist["key"])

    if failed:
        sys.exit(f"Export failed for: {', '.join(failed)}")


if __name__ == "__main__":
    main()
