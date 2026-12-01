#!/usr/bin/env python3
"""
spotify/sp_download.py — Spotify track/album/playlist downloader powered by spotdl

Usage:
  python spotify/sp_download.py -u "https://open.spotify.com/track/..."
  python spotify/sp_download.py -u "Artist - Title" --dry-run
  python spotify/sp_download.py -i missing.txt -o ~/Music
  python spotify/sp_download.py -u "https://open.spotify.com/playlist/..." --check-dir ~/Music
"""

import argparse
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from spotify.sp_dedup import filter_tracks_with_keys, load_owned_keys


def _handle_exit(sig, frame):
    print("\n\n  ✖  Cancelled.\n")
    sys.exit(0)


signal.signal(signal.SIGINT, _handle_exit)
signal.signal(signal.SIGTERM, _handle_exit)


def resolve_spotdl_bin(repo_root: str | None = None) -> str:
    """Resolve the spotdl executable from SPOTDL_BIN, .venv-spotdl, or PATH."""
    env_bin = os.environ.get("SPOTDL_BIN", "").strip()
    if env_bin:
        resolved = shutil.which(env_bin) or (env_bin if os.path.isfile(env_bin) and os.access(env_bin, os.X_OK) else None)
        if resolved:
            return resolved
        print(f"SPOTDL_BIN is set to '{env_bin}', which is not executable.", file=sys.stderr)
        sys.exit(1)

    root = repo_root or _REPO_ROOT
    venv_bin = os.path.join(root, ".venv-spotdl", "bin", "spotdl")
    if os.path.isfile(venv_bin) and os.access(venv_bin, os.X_OK):
        return venv_bin

    path_bin = shutil.which("spotdl")
    if path_bin:
        return path_bin

    print("spotdl is not installed. Run ./setup.sh to install it into .venv-spotdl or via pipx.", file=sys.stderr)
    sys.exit(1)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sp_download",
        description="Download Spotify tracks, playlists, or search queries via spotdl.",
    )
    parser.add_argument("-u", "--url", default="", help="Spotify URL or 'Artist - Title' query")
    parser.add_argument("-i", "--input-file", default="", help="Path to .txt list of Spotify URLs or queries")
    parser.add_argument("-o", "--output", default="./downloads", help="Output directory (default: ./downloads)")
    parser.add_argument("-f", "--format", default="mp3", choices=["mp3", "m4a", "opus", "flac"],
                        help="Output audio format (default: mp3)")
    parser.add_argument("-b", "--bitrate", default="320k",
                        choices=["320k", "256k", "192k", "128k", "auto", "disable"],
                        help="Audio bitrate (default: 320k)")
    parser.add_argument("--template", default="{title} - {artist}.{output-ext}",
                        help="Output filename template (default: {title} - {artist}.{output-ext})")
    parser.add_argument("--check-dir", default="", help="Skip tracks already found in this local music folder")
    parser.add_argument("--dry-run", action="store_true", help="Print resolved tracks/command without downloading")
    parser.add_argument("--cookies", default="", help="Path to cookies.txt for spotdl --cookie-file")
    parser.add_argument("--threads", type=int, default=4, help="Concurrent download threads (default: 4)")
    parser.add_argument("--overwrite", default="skip", choices=["skip", "force", "metadata"],
                        help="Overwrite policy (default: skip)")
    parser.add_argument("--lrc", action="store_true", help="Generate synced .lrc lyric files alongside audio")
    return parser


def collect_targets(url: str = "", input_file: str = "") -> list[str]:
    """Build query/URL targets from -u and/or -i, skipping blank lines and # comments."""
    targets: list[str] = []
    if url.strip():
        targets.append(url.strip())
    if input_file.strip():
        if not os.path.isfile(input_file):
            raise FileNotFoundError(f"Input file not found: {input_file}")
        with open(input_file, encoding="utf-8") as f:
            for line in f:
                entry = line.strip()
                if entry and not entry.startswith("#"):
                    targets.append(entry)
    return targets


def is_spotify_url(target: str) -> bool:
    low = target.strip().lower()
    return "open.spotify.com" in low or low.startswith("spotify:")


def _track_label(track: dict) -> str:
    name = track.get("name", "")
    artist = track.get("artist") or ", ".join(track.get("artists") or [])
    return f"{artist} - {name}".strip(" -")


def _filter_spotify_url(
    spotdl_bin: str,
    url: str,
    owned_keys: set[str],
    tmp_dir: str,
    index: int,
) -> tuple[str | None, int]:
    """Resolve Spotify URL metadata via `spotdl save` and drop tracks already owned locally."""
    save_path = os.path.join(tmp_dir, f"batch_{index}.spotdl")
    proc = subprocess.run([spotdl_bin, "save", url, "--save-file", save_path])
    if proc.returncode != 0:
        return None, proc.returncode

    with open(save_path, encoding="utf-8") as f:
        tracks = json.load(f)

    missing_tracks, _ = filter_tracks_with_keys(
        tracks, owned_keys, label_fn=_track_label, header=f"Spotify URL  : {url}"
    )
    if not missing_tracks:
        return None, 0

    with open(save_path, "w", encoding="utf-8") as f:
        json.dump(missing_tracks, f)
    return save_path, 0


def build_spotdl_command(spotdl_bin: str, targets: list[str], args: argparse.Namespace) -> list[str]:
    cmd = [
        spotdl_bin,
        "download",
        *targets,
        "--format", args.format,
        "--bitrate", args.bitrate,
        "--output", os.path.join(args.output, args.template),
        "--threads", str(args.threads),
        "--overwrite", args.overwrite,
    ]
    if args.lrc:
        cmd.append("--generate-lrc")
    if args.cookies:
        cmd.extend(["--cookie-file", args.cookies])
    return cmd


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.url.strip() and not args.input_file.strip():
        parser.error("Provide -u/--url or -i/--input-file.")
    if args.threads < 1:
        parser.error("--threads must be at least 1.")
    if args.cookies and not os.path.isfile(args.cookies):
        parser.error(f"Cookies file not found: {args.cookies}")
    if args.check_dir and not os.path.isdir(args.check_dir):
        parser.error(f"Check directory not found: {args.check_dir}")

    try:
        targets = collect_targets(args.url, args.input_file)
    except FileNotFoundError as exc:
        parser.error(str(exc))

    if not targets:
        print("No valid tracks or URLs to download.")
        return 0

    spotdl_bin = resolve_spotdl_bin()

    with tempfile.TemporaryDirectory() as tmp_dir:
        if args.check_dir:
            owned_keys, file_count = load_owned_keys(args.check_dir)
            text_targets = [t for t in targets if not is_spotify_url(t)]
            url_targets = [t for t in targets if is_spotify_url(t)]

            filtered_targets: list[str] = []
            if text_targets:
                header = f"Library scan : {os.path.abspath(args.check_dir)} ({file_count} audio files)"
                missing_text, _ = filter_tracks_with_keys(text_targets, owned_keys, header=header)
                filtered_targets.extend(missing_text)

            for idx, url in enumerate(url_targets):
                save_file, rc = _filter_spotify_url(spotdl_bin, url, owned_keys, tmp_dir, idx)
                if rc != 0:
                    return rc
                if save_file:
                    filtered_targets.append(save_file)
            targets = filtered_targets

        if not targets:
            print("  ✔  All tracks are already present locally. Nothing to download.\n")
            return 0

        cmd = build_spotdl_command(spotdl_bin, targets, args)

        print(f"\n  spotdl  : {spotdl_bin}")
        print(f"  Targets : {len(targets)}")
        print(f"  Format  : {args.format} ({args.bitrate})")
        print(f"  Output  : {os.path.abspath(args.output)}\n")

        if args.dry_run:
            print("  [dry-run] Resolved targets:")
            for item in targets:
                print(f"    - {item}")
            print(f"\n  [dry-run] Command:\n    {shlex.join(cmd)}\n")
            return 0

        os.makedirs(args.output, exist_ok=True)
        result = subprocess.run(cmd)
        return result.returncode


if __name__ == "__main__":
    sys.exit(main())
