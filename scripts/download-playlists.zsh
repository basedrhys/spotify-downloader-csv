#!/usr/bin/env zsh
#
# Download DJ playlists from Spotify into their iCloud folders.
#
# Usage:  ./scripts/download-playlists.zsh [playlist-key ...]
#
# Each run first exports fresh CSVs from Spotify into .spotdl-exports/ with
# scripts/export_playlists.py (one-time setup in its docstring). To use Chosic
# exports instead, point SPOTDL_CSV_DIR at their folder, e.g.
# SPOTDL_CSV_DIR=~/Downloads; the export step is then skipped.
#
# Playlists are listed in scripts/playlists.tsv. With no arguments, every one is
# processed. Pass one or more folder keys to do a subset, e.g.:
#
#     ./scripts/download-playlists.zsh jersey_club misc_dj
#
# Re-running is safe: spotdl skips songs whose output file already exists, so
# only missing tracks are fetched.
#
# If downloads start failing, read docs/youtube-download-findings.md first.

set -u
setopt no_nomatch

REPO="${0:A:h:h}"
cd "$REPO" || { print -u2 "cannot cd to repo: $REPO"; exit 1 }

EXPORT_DIR="$REPO/.spotdl-exports"
CSV_DIR="${SPOTDL_CSV_DIR:-$EXPORT_DIR}"
OUTPUT_ROOT="${SPOTDL_OUTPUT_ROOT:-$HOME/Library/Mobile Documents/com~apple~CloudDocs/Documents/DJ Music/spotdl}"
LOG_DIR="${SPOTDL_LOG_DIR:-$REPO/.spotdl-logs}"

# Extra yt-dlp arguments, such as a player_client override when YouTube breaks
# yt-dlp's default clients. None by default: since 2026-12, yt-dlp's own client
# choice is the one that still gets audio. Keep yt_dlp_args unset in
# ~/.spotdl/config.json too, or it applies whenever this is empty.
typeset -a YTDLP_FLAGS
[[ -n "${SPOTDL_YTDLP_ARGS:-}" ]] && YTDLP_FLAGS=(--yt-dlp-args "$SPOTDL_YTDLP_ARGS")

# folder_key <TAB> csv filename, from playlists.tsv. Its third column, the
# Spotify playlist ID, is read only by the exporter.
typeset -a PLAYLISTS
while IFS=$'\t' read -r key csv _id; do
  [[ -z "$key" || "$key" == \#* ]] && continue
  PLAYLISTS+=("$key	$csv")
done < "$REPO/scripts/playlists.tsv"

count_files() {
  [[ -d "$1" ]] && print -r -- "$(ls -1 "$1" 2>/dev/null | wc -l | tr -d ' ')" || print -r -- 0
}

# Resolve which playlists to run.
typeset -a SELECTED
if (( $# )); then
  for want in "$@"; do
    local matched=0
    for entry in "${PLAYLISTS[@]}"; do
      [[ "${entry%%$'\t'*}" == "$want" ]] && { SELECTED+=("$entry"); matched=1 }
    done
    (( matched )) || { print -u2 "unknown playlist key: $want"; exit 2 }
  done
else
  SELECTED=("${PLAYLISTS[@]}")
fi

# --frozen on every uv run: use uv.lock as committed, never re-resolve it.
command -v uv >/dev/null || { print -u2 "uv not found on PATH"; exit 1 }
command -v ffmpeg >/dev/null || print -u2 "warning: ffmpeg not on PATH; spotdl may fail to convert"
command -v deno >/dev/null || print -u2 "warning: deno not on PATH; yt-dlp cannot solve JS challenges"

mkdir -p "$LOG_DIR"

if [[ -z "${SPOTDL_CSV_DIR:-}" ]]; then
  print -r -- "Exporting playlists from Spotify into $EXPORT_DIR"
  mkdir -p "$EXPORT_DIR"
  rm -f "$EXPORT_DIR"/*.csv
  uv run --frozen python scripts/export_playlists.py --out-dir "$EXPORT_DIR" "${SELECTED[@]%%$'\t'*}" \
    || print -u2 "warning: Spotify export failed for some playlists; they will be skipped"
fi

typeset -a SUMMARY
overall=0

for entry in "${SELECTED[@]}"; do
  key="${entry%%$'\t'*}"
  csv="${entry#*$'\t'}"
  csv_path="$CSV_DIR/$csv"
  out_dir="$OUTPUT_ROOT/$key"
  log="$LOG_DIR/$key.log"

  print -r -- ""
  print -r -- "=============================================================="
  print -r -- "  $key"
  print -r -- "  csv: $csv_path"
  print -r -- "  out: $out_dir"
  print -r -- "=============================================================="

  if [[ ! -f "$csv_path" ]]; then
    print -u2 -r -- "  SKIP: CSV not found"
    SUMMARY+=("$key	SKIPPED (no CSV)	-")
    overall=1
    continue
  fi

  before=$(count_files "$out_dir")

  if [[ -n "${SPOTDL_DRY_RUN:-}" ]]; then
    print -r -- "  DRY RUN, would execute:"
    print -r -- "    uv run --frozen spotdl download ${(q)csv_path} --output ${(q)out_dir} ${(q)YTDLP_FLAGS[@]}"
    SUMMARY+=("$key	dry-run	$before files already present")
    continue
  fi

  mkdir -p "$out_dir"

  uv run --frozen spotdl download "$csv_path" \
    --output "$out_dir" \
    "${YTDLP_FLAGS[@]}" 2>&1 | tee "$log"
  rc=${pipestatus[1]}

  after=$(count_files "$out_dir")
  added=$(( after - before ))
  errors=$(grep -c 'Error\|error -' "$log" 2>/dev/null | tr -d ' ')

  if (( rc == 0 )); then
    SUMMARY+=("$key	ok	+$added new, $after total, $errors error lines")
  else
    SUMMARY+=("$key	EXIT $rc	+$added new, $after total, $errors error lines")
    overall=1
  fi
done

print -r -- ""
print -r -- "=============================================================="
print -r -- "  Summary"
print -r -- "=============================================================="
printf '%s\n' "${SUMMARY[@]}" | column -t -s $'\t'
print -r -- ""
print -r -- "Logs: $LOG_DIR"
(( overall )) && print -r -- "One or more playlists reported problems; check the logs above."

exit $overall
