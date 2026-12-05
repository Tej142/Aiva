#!/usr/bin/env python3
"""Publish an AIVA desktop or mobile installer into storage/downloads/ and update latest.json."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
import shutil
import sys


ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOWNLOADS_DIR = os.path.join(ROOT_DIR, "storage", "downloads")
LATEST_JSON_PATH = os.path.join(DOWNLOADS_DIR, "latest.json")

_DEFAULT_PLATFORMS = {
    "windows": {
        "platform": "windows",
        "name": "AIVA for Windows",
        "version": None,
        "filename": "AIVA-Setup.exe",
        "url": None,
        "size_bytes": None,
        "size_human": None,
        "sha256": None,
        "release_date": None,
        "requirements": "Windows 10 and 11",
        "notes": "Voice control, persistent memory, remote laptop access, and WhatsApp bridge.",
    },
    "android": {
        "platform": "android",
        "name": "AIVA for Android",
        "version": None,
        "filename": None,
        "url": None,
        "size_bytes": None,
        "size_human": None,
        "sha256": None,
        "release_date": None,
        "requirements": "Android 8.0 and up",
        "notes": "The Android app is on its way.",
    },
}


def compute_sha256(file_path: str) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def format_size(num_bytes: int) -> str:
    mb = num_bytes / (1024.0 * 1024.0)
    if mb >= 1.0:
        return f"{mb:.1f} MB"
    kb = num_bytes / 1024.0
    return f"{kb:.1f} KB"


def publish_release(
    *,
    platform: str,
    src_file: str,
    version: str,
    filename: str = "",
    release_date: str = "",
    notes: str = "",
    requirements: str = "",
) -> dict:
    plat = platform.strip().lower()
    if plat not in ("windows", "android"):
        raise ValueError(f"Unsupported platform '{platform}'; use 'windows' or 'android'.")

    abs_src = os.path.abspath(src_file)
    if not os.path.isfile(abs_src):
        raise FileNotFoundError(f"Installer not found: {abs_src}")

    os.makedirs(DOWNLOADS_DIR, exist_ok=True)
    default_name = "AIVA-Setup.exe" if plat == "windows" else "AIVA.apk"
    dest_name = (filename or os.path.basename(abs_src) or default_name).strip()
    dest_path = os.path.join(DOWNLOADS_DIR, dest_name)

    if os.path.abspath(dest_path) != abs_src:
        shutil.copy2(abs_src, dest_path)

    size_bytes = os.path.getsize(dest_path)
    sha256_hex = compute_sha256(dest_path)
    size_human = format_size(size_bytes)

    if os.path.isfile(LATEST_JSON_PATH):
        with open(LATEST_JSON_PATH, "r", encoding="utf-8") as fh:
            manifest = json.load(fh)
    else:
        manifest = {"updated_at": "", "platforms": {}}

    platforms = manifest.setdefault("platforms", {})
    for key, template in _DEFAULT_PLATFORMS.items():
        if key not in platforms or not isinstance(platforms[key], dict):
            platforms[key] = dict(template)

    entry = dict(_DEFAULT_PLATFORMS[plat])
    entry.update(platforms.get(plat) or {})
    clean_ver = version.strip()
    entry["platform"] = plat
    entry["name"] = f"AIVA {clean_ver} for Windows" if plat == "windows" else f"AIVA {clean_ver} for Android"
    entry["version"] = clean_ver
    entry["filename"] = dest_name
    entry["url"] = f"/downloads/{dest_name}"
    entry["size_bytes"] = size_bytes
    entry["size_human"] = size_human
    entry["sha256"] = sha256_hex
    entry["release_date"] = release_date.strip() or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if notes.strip():
        entry["notes"] = notes.strip()
    if requirements.strip():
        entry["requirements"] = requirements.strip()

    platforms[plat] = entry
    manifest["updated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    tmp_path = LATEST_JSON_PATH + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
        fh.write("\n")
    os.replace(tmp_path, LATEST_JSON_PATH)
    return entry


def main() -> int:
    parser = argparse.ArgumentParser(description="Publish an AIVA installer release and update latest.json")
    parser.add_argument("--platform", required=True, choices=["windows", "android"])
    parser.add_argument("--file", required=True, help="Path to the .exe or .apk installer file")
    parser.add_argument("--version", required=True, help="Release version string (e.g. 1.0.0)")
    parser.add_argument("--filename", default="", help="Hosted download filename (default: AIVA-Setup.exe / AIVA.apk)")
    parser.add_argument("--date", default="", help="Release date YYYY-MM-DD (default: today UTC)")
    parser.add_argument("--notes", default="", help="Short release notes")
    parser.add_argument("--requirements", default="", help="OS requirements string")
    args = parser.parse_args()

    entry = publish_release(
        platform=args.platform,
        src_file=args.file,
        version=args.version,
        filename=args.filename or ("AIVA-Setup.exe" if args.platform == "windows" else "AIVA.apk"),
        release_date=args.date,
        notes=args.notes,
        requirements=args.requirements,
    )
    print(json.dumps(entry, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
