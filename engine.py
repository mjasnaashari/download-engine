#!/usr/bin/env python3
"""
engine.py — Unified download router for YouTube (yt-dlp) and Spotify (spotdl)

Usage:
  python engine.py -u "https://youtu.be/VIDEO_ID" -q 1080p --browser brave
  python engine.py -u "https://www.youtube.com/playlist?list=PL..." -q 720p
  python engine.py -u "https://open.spotify.com/playlist/..." --check-dir ~/Music
  python engine.py -i tracks.txt -o ~/Music --check-dir ~/Music
  python engine.py -u "Sting - Shape Of My Heart" --dry-run
"""

import argparse
import os
import shlex
import signal
import subprocess
import sys
from urllib.parse import parse_qs, urlparse

from spotify.sp_download import collect_targets, is_spotify_url

YT_DOWNLOAD = "youtube/yt_download.py"
YT_PLAYLIST = "youtube/yt_playlist.py"
YT_LIST = "youtube/yt_list.py"
SP_DOWNLOAD = "spotify/sp_download.py"


def _handle_exit(sig, frame):
    print("\n\n  ✖  Cancelled.\n")
    sys.exit(0)


signal.signal(signal.SIGINT, _handle_exit)
signal.signal(signal.SIGTERM, _handle_exit)


def _parse_url(target: str):
    raw = target.strip()
    if "://" not in raw and not raw.startswith("spotify:"):
        raw = f"https://{raw}"
    return urlparse(raw)


def is_youtube_target(target: str) -> bool:
    if is_spotify_url(target) or " " in target.strip():
        return False
    host = _parse_url(target).netloc.lower().split(":")[0]
    return host == "youtu.be" or host.endswith(".youtu.be") or host == "youtube.com" or host.endswith(".youtube.com")


def resolve_youtube_script(url: str, playlist_flag: bool, list_flag: bool, has_auth: bool) -> str:
    if list_flag:
        return YT_PLAYLIST if has_auth else YT_LIST
    parsed = _parse_url(url)
    host = parsed.netloc.lower().split(":")[0]
    qs = parse_qs(parsed.query)
    has_video_id = (host == "youtu.be" and bool(parsed.path.strip("/"))) or ("v" in qs) or any(
        seg in parsed.path for seg in ("/shorts/", "/live/")
    )
    if "/playlist" in parsed.path or ("list" in qs and (not has_video_id or playlist_flag)):
        return YT_PLAYLIST
    return YT_DOWNLOAD


def _build_args(script_name: str, args: argparse.Namespace, extra: list[str], override_url: str | None = None) -> list[str]:
    forwarded: list[str] = []
    url_val = override_url if override_url is not None else args.url
    if url_val is not None:
        forwarded.extend(["-u", url_val])

    if script_name == SP_DOWNLOAD:
        if args.input_file is not None and override_url is None:
            forwarded.extend(["-i", args.input_file])
        flag_pairs = [
            ("-o", args.output),
            ("-f", args.format),
            ("-b", args.bitrate),
            ("--check-dir", args.check_dir),
            ("--cookies", args.cookies),
        ]
        for flag, val in flag_pairs:
            if val is not None:
                forwarded.extend([flag, val])
        if args.dry_run:
            forwarded.append("--dry-run")
        if args.lrc:
            forwarded.append("--lrc")
        return [*forwarded, *extra]

    if script_name == YT_LIST:
        if args.output is not None:
            forwarded.extend(["-o", args.output])
        return forwarded

    flag_pairs = [
        ("-o", args.output),
        ("-q", args.quality),
        ("--cookies", args.cookies),
        ("--browser", args.browser),
    ]
    if script_name == YT_DOWNLOAD and args.format is not None:
        flag_pairs.append(("-f", args.format))
    for flag, val in flag_pairs:
        if val is not None:
            forwarded.extend([flag, val])

    if script_name == YT_DOWNLOAD and args.playlist:
        forwarded.append("--playlist")
    if script_name == YT_PLAYLIST and args.list:
        forwarded.append("--list")
    return [*forwarded, *extra]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="engine",
        description="Unified router for YouTube (yt-dlp) and Spotify (spotdl) downloads.",
        epilog="Additional script-specific flags (e.g. -N, --subs, --start, --threads) are forwarded automatically.",
    )
    parser.add_argument("-u", "--url", default=None, help="YouTube/Spotify URL or 'Artist - Title' query")
    parser.add_argument("-i", "--input-file", default=None, help="Path to .txt list of URLs or track queries")
    parser.add_argument("-o", "--output", default=None, help="Output folder (or file for youtube/yt_list.py)")
    parser.add_argument("-q", "--quality", default=None, help="YouTube quality preset (best, 1080p, audio, ...)")
    parser.add_argument("-f", "--format", default=None, help="Spotify audio format (mp3/flac/...) or yt-dlp -f")
    parser.add_argument("-b", "--bitrate", default=None, help="Spotify audio bitrate (320k, 256k, ...)")
    parser.add_argument("--check-dir", default=None, help="Skip Spotify/query tracks already found locally")
    parser.add_argument("--cookies", default=None, help="Path to cookies.txt")
    parser.add_argument("--browser", default=None, help="Browser for YouTube cookies (brave, firefox, ...)")
    parser.add_argument("--dry-run", action="store_true", help="Preview command without downloading")
    parser.add_argument("--lrc", action="store_true", help="Generate synced .lrc lyric files for Spotify downloads")
    parser.add_argument("--playlist", action="store_true", help="Force YouTube playlist download")
    parser.add_argument("--list", action="store_true", help="List YouTube playlist items without downloading")
    return parser


def _dispatch(script_dir: str, script_name: str, forwarded: list[str], dry_run: bool = False) -> int:
    cmd = [sys.executable, os.path.join(script_dir, script_name), *forwarded]
    if dry_run and script_name != SP_DOWNLOAD:
        print(f"  [dry-run] Command:\n    {shlex.join(cmd)}\n")
        return 0
    return subprocess.run(cmd).returncode


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args, extra = parser.parse_known_args(argv)

    if not args.url and not args.input_file:
        parser.error("Provide -u/--url or -i/--input-file.")

    try:
        entries = collect_targets(args.url or "", args.input_file or "")
    except FileNotFoundError as exc:
        parser.error(str(exc))

    if not entries:
        print("No valid URLs or track queries found.")
        return 0

    script_dir = os.path.dirname(os.path.abspath(__file__))

    # Keep Spotify-only batch files intact so sp_download handles --check-dir & spotdl in one run.
    if not any(is_youtube_target(item) for item in entries):
        return _dispatch(script_dir, SP_DOWNLOAD, _build_args(SP_DOWNLOAD, args, extra))

    has_auth = bool(args.browser or args.cookies)
    for item in entries:
        if is_youtube_target(item):
            script = resolve_youtube_script(item, args.playlist, args.list, has_auth)
            rc = _dispatch(script_dir, script, _build_args(script, args, extra, override_url=item), dry_run=args.dry_run)
        else:
            rc = _dispatch(script_dir, SP_DOWNLOAD, _build_args(SP_DOWNLOAD, args, extra, override_url=item))
        if rc != 0:
            return rc
    return 0


if __name__ == "__main__":
    sys.exit(main())
