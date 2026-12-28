#!/usr/bin/env python3
"""Download one TikTok or Instagram clip into clips/.

    python scripts/download_clip.py <url>
    python scripts/download_clip.py <url> --json          # machine-readable result
    python scripts/download_clip.py <url> --out clips/batch1

The file is saved as <platform>-<creator>-<upload-date>-<id>.mp4, with a
sidecar .json next to it holding the source link, creator and credit note.

What this deliberately does not do: it does not strip or hide watermarks,
it does not hide who made the clip, and it does not download whole
accounts. One link in, one clip out.

Exit codes: 0 saved, 2 not a TikTok/Instagram link, 3 download failed,
4 clip too big to keep in the repo.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

PLATFORMS = {
    "tiktok.com": "tiktok",
    "instagram.com": "instagram",
}

# GitHub refuses files over 100 MB and warns over 50 MB. Stay under the hard cap.
DEFAULT_MAX_MB = 95


def platform_for(url: str) -> str | None:
    host = (urlparse(url).hostname or "").lower()
    if not host:
        return None
    for domain, name in PLATFORMS.items():
        if host == domain or host.endswith("." + domain):
            return name
    return None


def slug(value: str | None, fallback: str) -> str:
    text = re.sub(r"[^A-Za-z0-9._-]+", "-", (value or "").strip().lstrip("@")).strip("-.")
    return text[:40].lower() or fallback


def creator_handle(info: dict, url: str) -> str:
    """The creator's handle, so the file name says who made the clip.

    TikTok reports a numeric user id as uploader_id, so read the handle out of
    the profile link first (creator_url, or @name in the post link), then fall
    back to a non-numeric id, then to whatever name the site gave.
    """
    candidates = [
        info.get("creator_url"),
        info.get("uploader_url"),
        info.get("channel_url"),
        info.get("webpage_url"),
        url,
    ]
    for candidate in candidates:
        if not candidate:
            continue
        match = re.search(r"@([A-Za-z0-9._]+)", candidate)
        if match:
            return match.group(1)
        host = (urlparse(candidate).hostname or "").lower()
        if host.endswith("instagram.com"):
            parts = [part for part in urlparse(candidate).path.split("/") if part]
            if parts and parts[0] not in {"reel", "reels", "p", "tv", "share"}:
                return parts[0]
    for key in ("uploader_id", "channel", "uploader", "creator"):
        value = info.get(key)
        if value and not str(value).isdigit():
            return str(value)
    return "unknown"


def clean_error(exc: Exception) -> str:
    text = str(exc)
    text = re.sub(r"^ERROR:\s*", "", text).strip()
    return text.splitlines()[0][:300] if text else exc.__class__.__name__


def hint_for(message: str) -> str:
    low = message.lower()
    if "login" in low or "sign in" in low or "cookies" in low or "empty media" in low:
        return (
            "The site wants a signed-in session. This downloader uses no account, so "
            "Instagram in particular fails most of the time. Download that clip on your "
            "phone and upload it to the repo by hand instead."
        )
    if "not a tiktok or instagram link" in low:
        return "Paste the link to one video or reel, copied from the post's share button."
    if "unsupported url" in low:
        return "That link is not a single post. Paste the link to one video or reel."
    if "unexpected response" in low:
        return (
            "The site answered a server with something it does not send a phone. That is a "
            "block on this machine, not a broken link: try again later, or download the clip "
            "on your phone and upload it to clips/ by hand."
        )
    if "429" in low or "too many requests" in low or "rate" in low:
        return "The site is rate-limiting this server. Wait a while and run it again."
    if "403" in low or "forbidden" in low or "blocked" in low or "captcha" in low:
        return (
            "The site blocked the download from a server. This happens a lot on TikTok "
            "and Instagram; try again later, or download on the phone."
        )
    if "ffmpeg" in low:
        return (
            "ffmpeg is missing on this machine, so separate video and audio cannot be joined. "
            "The workflow installs it; on your own computer install it too (apt install ffmpeg, "
            "or brew install ffmpeg). Until then only sites that serve one ready-made file work."
        )
    if "unable to extract" in low or "no video formats" in low:
        return (
            "yt-dlp could not read the page, usually because the site changed or served "
            "a bot check. Update the pinned yt-dlp version and try again."
        )
    if "404" in low or "not found" in low or "unavailable" in low:
        return "The post is gone, private, or the link is wrong."
    return "Try again; if it keeps failing, the site is probably blocking this server."


def probe(path: Path) -> dict | None:
    """True duration and size from the file itself, when ffprobe is around."""
    if not shutil.which("ffprobe"):
        return None
    try:
        out = subprocess.run(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height:format=duration",
                "-of", "json", str(path),
            ],
            capture_output=True, text=True, timeout=60, check=True,
        ).stdout
        data = json.loads(out)
        stream = (data.get("streams") or [{}])[0]
        duration = float((data.get("format") or {}).get("duration") or 0) or None
        return {
            "width": stream.get("width"),
            "height": stream.get("height"),
            "duration_seconds": round(duration, 2) if duration else None,
            "source": "ffprobe",
        }
    except Exception:
        return None


def mmss(seconds: float | None) -> str:
    if not seconds:
        return "unknown"
    total = int(round(seconds))
    return f"{total // 60}:{total % 60:02d}"


def fail(code: int, message: str, url: str, as_json: bool) -> int:
    payload = {
        "ok": False,
        "source_url": url,
        "error": message,
        "hint": hint_for(message),
    }
    if as_json:
        print(json.dumps(payload, indent=2))
    print(f"FAILED: {message}", file=sys.stderr)
    print(f"what to do: {payload['hint']}", file=sys.stderr)
    return code


def run(url: str, out_dir: Path, max_mb: int, as_json: bool) -> int:
    try:
        import yt_dlp
    except ImportError:
        return fail(3, "yt-dlp is not installed (pip install -r requirements.txt)", url, as_json)

    platform = platform_for(url)
    if platform is None:
        return fail(2, f"not a TikTok or Instagram link: {url}", url, as_json)

    out_dir.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".incoming-", dir=out_dir))

    has_ffmpeg = shutil.which("ffmpeg") is not None
    if not has_ffmpeg:
        print(
            "ffmpeg not found: saving the best single-file version instead of merging "
            "video and audio. Install ffmpeg for the best quality.",
            file=sys.stderr,
        )

    options = {
        # best video + best audio merged when ffmpeg is there, else the best ready-made file
        "format": "bv*+ba/b" if has_ffmpeg else "b",
        "merge_output_format": "mp4",
        "outtmpl": str(staging / "%(id)s.%(ext)s"),
        "noplaylist": True,            # one link, one clip
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "socket_timeout": 30,
        "retries": 3,
        "fragment_retries": 3,
        "concurrent_fragment_downloads": 4,
    }

    print(f"downloading {url}", file=sys.stderr)
    info = None
    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=True)
    except Exception as exc:  # DownloadError and everything under it
        shutil.rmtree(staging, ignore_errors=True)
        return fail(3, clean_error(exc), url, as_json)

    if not info:
        shutil.rmtree(staging, ignore_errors=True)
        return fail(3, "yt-dlp returned nothing for this link", url, as_json)

    files = sorted((p for p in staging.iterdir() if p.is_file()), key=lambda p: p.stat().st_size)
    if not files:
        shutil.rmtree(staging, ignore_errors=True)
        return fail(3, "the download produced no file", url, as_json)
    downloaded = files[-1]

    size_bytes = downloaded.stat().st_size
    if size_bytes > max_mb * 1024 * 1024:
        shutil.rmtree(staging, ignore_errors=True)
        return fail(
            4,
            f"clip is {size_bytes / 1048576:.1f} MB, over the {max_mb} MB limit for the repo",
            url,
            as_json,
        )

    creator = creator_handle(info, url)
    raw_date = (info.get("upload_date") or "").strip()
    if re.fullmatch(r"\d{8}", raw_date):
        upload_date = f"{raw_date[:4]}-{raw_date[4:6]}-{raw_date[6:]}"
    else:
        upload_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    clip_id = slug(str(info.get("id") or "clip"), "clip")
    stem = f"{platform}-{slug(str(creator), 'creator')}-{upload_date}-{clip_id}"
    target = out_dir / f"{stem}{downloaded.suffix or '.mp4'}"
    if target.exists():
        # Same post downloaded again: replace the old copy, do not pile up duplicates.
        target.unlink()
    shutil.move(str(downloaded), target)
    shutil.rmtree(staging, ignore_errors=True)

    measured = probe(target) or {}
    duration = measured.get("duration_seconds") or info.get("duration")
    width = measured.get("width") or info.get("width")
    height = measured.get("height") or info.get("height")
    resolution = f"{width}x{height}" if width and height else "unknown"

    sidecar = target.with_suffix(".json")
    sidecar.write_text(
        json.dumps(
            {
                "file": str(target),
                "source_url": url,
                "platform": platform,
                "creator": str(creator),
                "creator_url": info.get("uploader_url") or info.get("channel_url"),
                "title": info.get("title"),
                "upload_date": upload_date,
                "duration_seconds": round(duration, 2) if duration else None,
                "resolution": resolution,
                "filesize_bytes": size_bytes,
                "downloaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "credit": (
                    f"Clip by {creator}. Use it only with their permission or with credit; "
                    "posting someone else's video without permission can get the account flagged."
                ),
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )

    result = {
        "ok": True,
        "file": str(target),
        "metadata_file": str(sidecar),
        "duration": mmss(duration),
        "duration_seconds": round(duration, 2) if duration else None,
        "resolution": resolution,
        "width": width,
        "height": height,
        "filesize_mb": round(size_bytes / 1048576, 2),
        "platform": platform,
        "creator": str(creator),
        "upload_date": upload_date,
        "source_url": url,
        "measured_with": measured.get("source", "yt-dlp metadata"),
        "video_audio_merged": has_ffmpeg,
    }
    if as_json:
        print(json.dumps(result, indent=2))
    print(f"saved {target}", file=sys.stderr)
    print(f"{result['duration']}  {resolution}  {result['filesize_mb']} MB  by {creator}", file=sys.stderr)
    print("credit the creator; use only with permission.", file=sys.stderr)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Download one TikTok or Instagram clip into the repo.")
    parser.add_argument("url", help="link to a single TikTok video or Instagram reel")
    parser.add_argument("--out", default="clips", help="folder to save into (default: clips)")
    parser.add_argument("--max-mb", type=int, default=DEFAULT_MAX_MB, help=f"size limit in MB (default {DEFAULT_MAX_MB})")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args()
    return run(args.url.strip(), Path(args.out), args.max_mb, args.json)


if __name__ == "__main__":
    sys.exit(main())
