"""Local audio library scanning and fuzzy track-name deduplication."""

import os
import re

AUDIO_EXTENSIONS = (".mp3", ".flac", ".m4a", ".opus", ".wav", ".ogg")

_EXT_RE = re.compile(
    r"\.(?:" + "|".join(ext.lstrip(".") for ext in AUDIO_EXTENSIONS) + r")$",
    re.IGNORECASE,
)
_TAG_NOISE_RE = re.compile(
    r"\b(?:single version|radio edit|remastered|remaster|original|acoustic|remix|live|edit)\b"
)
_NOISE_RE = re.compile(
    r"\b(?:"
    r"single version|radio edit|remastered|remaster|original|acoustic|remix|live|edit|"
    r"(?:19|20)\d{2}"
    r")\b"
)
_BRACKET_RE = re.compile(r"\([^)]*\)|\[[^\]]*\]")
_PUNCT_RE = re.compile(r"['\"’“”()\[\]{},.]")
_DASH_SPLIT_RE = re.compile(r"(?:^|\s)-(?=\s|$)")


def _clean_part(part: str) -> str:
    # Strip years/tags inside brackets first so single-word year titles like "1999 (2019 Remaster)" stay intact.
    cleaned = _BRACKET_RE.sub(lambda m: _NOISE_RE.sub(" ", m.group(0)), part)
    cleaned = _PUNCT_RE.sub("", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    noise_re = _NOISE_RE if " " in cleaned else _TAG_NOISE_RE
    cleaned = noise_re.sub(" ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def normalize_track_key(text: str) -> set[str]:
    """Return canonical track keys so Artist-Title, Title-Artist, and remasters match."""
    cleaned = _EXT_RE.sub("", text.strip()).lower().replace("_", "?")
    parts = [p for raw in _DASH_SPLIT_RE.split(cleaned) if (p := _clean_part(raw))]
    if not parts:
        return set()
    if len(parts) == 1:
        return {parts[0]}

    keys: set[str] = set()
    for i in range(1, len(parts)):
        left = " - ".join(parts[:i])
        right = " - ".join(parts[i:])
        keys.add(f"{left} - {right}")
        keys.add(f"{right} - {left}")
    return keys


def scan_local_library(directory: str) -> list[dict]:
    """Recursively scan directory for audio files and return normalized key dicts."""
    if not os.path.isdir(directory):
        raise FileNotFoundError(f"Check directory not found: {directory}")

    library: list[dict] = []
    for root, _, files in os.walk(directory):
        for name in sorted(files):
            if name.lower().endswith(AUDIO_EXTENSIONS):
                library.append({
                    "path": os.path.join(root, name),
                    "name": name,
                    "keys": normalize_track_key(name),
                })
    return library


def load_owned_keys(local_dir: str) -> tuple[set[str], int]:
    """Return (all_normalized_keys, audio_file_count) for local_dir."""
    library = scan_local_library(local_dir)
    return {key for item in library for key in item["keys"]}, len(library)


def filter_tracks_with_keys(
    items: list,
    owned_keys: set[str],
    label_fn=str,
    header: str = "",
) -> tuple[list, list]:
    """Partition items into (missing, owned) against owned_keys and print summary."""
    missing, owned = [], []
    missing_labels, owned_labels = [], []
    for item in items:
        label = label_fn(item)
        if normalize_track_key(label) & owned_keys:
            owned.append(item)
            owned_labels.append(label)
        else:
            missing.append(item)
            missing_labels.append(label)

    if header:
        print(f"\n  {header}")
    print(f"  Checked      : {len(items)}  |  Already owned: {len(owned)}  |  Missing: {len(missing)}")
    for label in owned_labels:
        print(f"    [skip] {label}")
    for label in missing_labels:
        print(f"    [need] {label}")
    print()
    return missing, owned


def filter_missing_entries(entries: list[str], local_dir: str) -> tuple[list[str], list[str]]:
    """Split track queries into (missing_entries, already_owned_entries) and print summary."""
    owned_keys, file_count = load_owned_keys(local_dir)
    header = f"Library scan : {os.path.abspath(local_dir)} ({file_count} audio files)"
    return filter_tracks_with_keys(entries, owned_keys, header=header)
