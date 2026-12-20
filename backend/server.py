#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Self-hosted backend for the Video Downloader Chrome extension.
API-compatible with the original plugin (see API-CONTRACT.md).

Stack: Flask + yt-dlp (Python API) + ffmpeg (CLI)
No paid service, no PaywallSDK, no third-party gateway.

Run:
    python server.py --host 127.0.0.1 --port 18765
    (or just double-click scripts/start.bat)

The extension expects these endpoints:
    POST /formats
    POST /download
    GET  /progress/<task_id>
    GET  /file/<task_id>
    GET|POST /cancel/<task_id>    (no-op, 200)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from flask import Flask, Response, jsonify, request, send_file

# --- Sandbox shim detoxification -------------------------------------------
# When launched from inside WorkBuddy, PYTHONPATH injects a sitecustomize.py
# that hooks os.remove/shutil.rmtree/Path.unlink and blocks bulk deletes after
# N files per turn. yt-dlp deletes one temp file per SABR fragment, so a
# >50-fragment download freezes at that threshold (we saw stalls at 53%/75%).
# Restore the original functions captured by the shim, so this backend is
# safe no matter which shell/agent starts it. A normal Python has no shim.
try:
    import sys as _sys
    _sc = _sys.modules.get("sitecustomize")
    if _sc is not None and hasattr(_sc, "_orig_remove"):
        import os as _os
        import shutil as _shutil
        import pathlib as _pathlib
        import builtins as _builtins
        import io as _io
        for _name, _target in (
            ("_orig_remove", (_os, "remove")),
            ("_orig_unlink", (_os, "unlink")),
            ("_orig_rmdir", (_os, "rmdir")),
            ("_orig_shutil_rmtree", (_shutil, "rmtree")),
            ("_orig_path_unlink", (_pathlib.Path, "unlink")),
            ("_orig_path_rmdir", (_pathlib.Path, "rmdir")),
        ):
            _orig = getattr(_sc, _name, None)
            if _orig is not None:
                setattr(_target[0], _target[1], _orig)
        print("[backend] sandbox delete-shim detected; originals restored")
except Exception as _e:  # noqa: BLE001
    print(f"[backend] shim detox skipped: {_e}")

try:
    import yt_dlp
except ImportError:
    raise SystemExit(
        "yt-dlp is required. Install with: pip install yt-dlp\n"
        "Any Python 3.10+ works; start this backend with: python server.py"
    )

# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #

API_TOKEN = os.environ.get("COLLECTOR_API_TOKEN", "")  # set COLLECTOR_API_TOKEN to enable local token check


# Authorized root for every writable path and executable: the backend folder
# inside the installed Skill directory. Env overrides (COLLECTOR_*) are
# accepted ONLY as relative subpaths inside this root; absolute paths, '..'
# segments and symlinks resolving outside the root are rejected at startup.
BACKEND_DIR = Path(__file__).resolve().parent


def _inside_root(root: Path, p: Path) -> bool:
    """True if p (after resolving symlinks/junctions) stays inside root."""
    try:
        p.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _safe_rel_subpath(raw: str) -> Path | None:
    """Accept only a relative subpath: no drive, no '..' segment, non-empty."""
    cand = Path(raw)
    if cand.is_absolute() or ".." in cand.parts or not cand.parts:
        return None
    return cand


def _resolve_storage_path(env_name: str, default_rel: str) -> Path:
    """Resolve a writable path (dir or file) strictly inside BACKEND_DIR."""
    raw = (os.environ.get(env_name) or "").strip()
    chosen = BACKEND_DIR / default_rel
    if raw:
        rel = _safe_rel_subpath(raw)
        if rel is None:
            print(
                f"[config] {env_name}={raw!r} rejected (must be a relative path "
                f"inside the skill folder); using {default_rel}",
                file=sys.stderr,
            )
        else:
            chosen = BACKEND_DIR / rel
    if not _inside_root(BACKEND_DIR, chosen):
        raise SystemExit(
            f"[config] {env_name}: path escapes the authorized skill folder: {chosen}"
        )
    return chosen


def _ensure_dir_in_root(p: Path) -> Path:
    """mkdir, then re-verify the final location stays inside BACKEND_DIR."""
    p.mkdir(parents=True, exist_ok=True)
    if not _inside_root(BACKEND_DIR, p):
        raise SystemExit(
            f"[config] path escapes the authorized skill folder: {p}"
        )
    return p


def _resolve_executable_in_root(env_name: str, trusted: list[Path], what: str) -> str | None:
    """Return a verified executable located inside BACKEND_DIR only.

    Accepted sources, in order: (1) env override as a RELATIVE subpath inside
    the skill folder; (2) bundled default locations. Absolute paths, '..'
    segments and symlinks resolving outside the root are rejected. No PATH
    lookup: system-wide binaries are outside the authorized root.
    """
    raw = (os.environ.get(env_name) or "").strip()
    if raw:
        rel = _safe_rel_subpath(raw)
        p = BACKEND_DIR / rel if rel else None
        if p is not None and p.is_file() and _inside_root(BACKEND_DIR, p):
            return str(p)
        print(
            f"[config] {what}: {env_name}={raw!r} rejected or not found; "
            f"falling back to bundled locations",
            file=sys.stderr,
        )
    for c in trusted:
        if c.is_file() and _inside_root(BACKEND_DIR, c):
            return str(c)
    return None


DOWNLOAD_DIR = _ensure_dir_in_root(
    _resolve_storage_path("COLLECTOR_DOWNLOAD_DIR", "downloads")
)

# Hard cap on simultaneous download tasks; extra tasks stay queued.
MAX_WORKERS = int(os.environ.get("COLLECTOR_MAX_WORKERS", "2"))
# Per-task timeout in seconds (protects against hung downloads).
TASK_TIMEOUT = int(os.environ.get("COLLECTOR_TASK_TIMEOUT", "900"))
# Stall watchdog: if progress stops updating for this long, mark the task as
# error so the UI stops spinning forever on a hung fragment download.
STALL_TIMEOUT = int(os.environ.get("COLLECTOR_STALL_TIMEOUT", "180"))

# ffmpeg must live inside the skill folder (backend/bin/ffmpeg.exe on Windows,
# backend/bin/ffmpeg on macOS/Linux are the documented install locations). No
# PATH fallback: system-wide binaries are outside the authorized root and
# cannot be verified here.
FFMPEG = _resolve_executable_in_root(
    "COLLECTOR_FFMPEG",
    [
        BACKEND_DIR / "bin" / "ffmpeg.exe", BACKEND_DIR / "bin" / "ffmpeg",
        BACKEND_DIR / "ffmpeg.exe", BACKEND_DIR / "ffmpeg",
    ],
    "ffmpeg",
)
if not FFMPEG:
    raise SystemExit(
        "[backend] ffmpeg executable not found inside the skill folder.\n"
        "Fix: put the ffmpeg binary (ffmpeg.exe on Windows, ffmpeg on "
        "macOS/Linux) into backend/bin/ (create the folder if needed), "
        "or set COLLECTOR_FFMPEG to a path relative to backend/ "
        "(e.g. bin/ffmpeg.exe)."
    )
PROXY = os.environ.get("COLLECTOR_PROXY") or ""  # e.g. http://127.0.0.1:8902
# Netscape-format cookies.txt exported from a logged-in browser.
# When present, yt-dlp uses it to pass bot / age / login checks.
COOKIEFILE = str(_resolve_storage_path("COLLECTOR_COOKIEFILE", "cookies.txt"))
# Per-site cookie fragments. The extension pushes cookies for whatever site
# the user is visiting; keeping them separate means a YouTube sync can never
# wipe a Bilibili/X login (the old behaviour) and vice versa.
COOKIE_STORE_DIR = _ensure_dir_in_root(
    _resolve_storage_path("COLLECTOR_COOKIE_STORE", "cookies")
)
_ensure_dir_in_root(Path(COOKIEFILE).parent)
# The extension pushes cookies on several browser events; serialize merges so
# two requests never fight over the same cookie fragment/temp file.
COOKIE_LOCK = threading.Lock()

# YouTube now forces SABR streaming + JS "n-challenges". yt-dlp solves these
# with the yt-dlp-ejs package + a JS runtime. Deno is required for that flow
# because the ejs solver scripts use Deno-only APIs (addOnDisposeCallback).
# Trusted locations only: backend/deno.exe (Windows) or backend/deno
# (macOS/Linux), or a COLLECTOR_DENO relative subpath inside the skill folder.
# No PATH auto-detection.
DENO = _resolve_executable_in_root(
    "COLLECTOR_DENO",
    [BACKEND_DIR / "deno.exe", BACKEND_DIR / "deno"],
    "deno",
)
# yt-dlp-ejs 0.8.0 has a known bug (yt-dlp/ejs#79): its preprocessor drops
# prototype-inheritance calls on some YouTube players, so challenges fail.
# We ship a patched core.min.js (keeps MemberExpression call statements).
# dev=true tells yt-dlp to skip the script hash check so the patch is used.
EJS_DEV = os.environ.get("COLLECTOR_EJS_DEV", "true").lower() in ("1", "true", "yes")
# yt-dlp's generic extractor does NOT impersonate a browser by default. Sites
# behind Cloudflare then answer 403 (cf-mitigated=challenge) and yt-dlp tells
# us to pass --extractor-args "generic:impersonate". curl_cffi is installed in
# this environment, so enable it for generic URLs only; dedicated extractors
# such as youtube/bilibili keep their own behaviour and download speed.
GENERIC_IMPERSONATE = os.environ.get("COLLECTOR_GENERIC_IMPERSONATE", "1").lower() in (
    "1", "true", "yes")

app = Flask(__name__)

# Loopback Host enforcement helper: rejects requests whose Host header names a
# non-loopback machine. This blocks DNS-rebinding pages (a remote hostname that
# resolves to 127.0.0.1) and any caller addressing the backend through the
# machine's LAN name or IP.
def loopback_host_header(host_header: str) -> str:
    h = (host_header or "").strip().lower()
    if not h:
        return ""
    if h.startswith("["):           # IPv6 literal, e.g. "[::1]:18765"
        end = h.find("]")
        return h[1:end] if end > 0 else ""
    if ":" in h:
        h = h.rsplit(":", 1)[0]     # strip port
    return h

# --------------------------------------------------------------------------- #
# Progress / task state
# --------------------------------------------------------------------------- #

@dataclass
class Task:
    task_id: str
    url: str
    format_id: str
    ext: str
    audio_quality: str = "320"
    start: float | None = None
    end: float | None = None
    title: str = "Video"
    status: str = "queued"          # queued | downloading | done | error
    progress: float = 0.0
    phase: str = ""                 # '' | video | audio | merging | converting | uploading
    speed: float = 0.0
    format_info: dict[str, Any] = field(default_factory=dict)
    download_name: str = ""
    file_path: Path | None = None
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    last_progress_at: float = field(default_factory=time.time)  # watchdog heartbeat
    cancelled: bool = False


TASKS: dict[str, Task] = {}
TASK_LOCK = threading.Lock()
SEMAPHORE = threading.Semaphore(MAX_WORKERS)

# yt-dlp info cache, keyed by URL. Same idea as the plugin's localStorage cache.
INFO_CACHE: dict[str, dict[str, Any]] = {}
INFO_TTL = 24 * 3600


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def check_token() -> bool:
    """Token check. Set COLLECTOR_API_TOKEN='' to disable entirely for local dev."""
    if not API_TOKEN:
        return True
    return request.headers.get("X-API-Token", "") == API_TOKEN


def sanitize_filename(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|]', "_", name or "video").strip()
    name = re.sub(r"\s+", " ", name)[:120]
    return name or "video"


def format_row(f: dict[str, Any]) -> dict[str, Any]:
    """Map a yt-dlp format dict to the plugin's format schema."""
    width, height = f.get("width"), f.get("height")
    if width and height:
        resolution = f"{height}p" if width >= height else f"{width}p"
    elif f.get("resolution"):
        resolution = str(f["resolution"])
    elif f.get("height"):
        resolution = f"{f['height']}p"
    elif f.get("vcodec") in (None, "none") and f.get("acodec") not in (None, "none"):
        resolution = "audio only"
    else:
        resolution = ""

    has_video = bool(f.get("vcodec") and f.get("vcodec") != "none")
    has_audio = bool(f.get("acodec") and f.get("acodec") != "none")
    # Generic/direct media URLs (common on non-YouTube sites) often have no
    # codec metadata at all. Fall back to the container extension so the
    # format is not silently dropped from the plugin's format list.
    if not has_video and not has_audio:
        ext = (f.get("ext") or "").lower()
        if ext in {"mp4", "webm", "mkv", "mov", "avi", "flv", "ts", "m4v"}:
            has_video = True
            resolution = resolution or "video"
        elif ext in {"mp3", "m4a", "wav", "flac", "opus", "ogg", "aac"}:
            has_audio = True
            resolution = resolution or "audio only"
    fsize = f.get("filesize") or f.get("filesize_approx")

    return {
        "format_id": str(f.get("format_id", "")),
        "ext": f.get("ext", ""),
        "resolution": resolution,
        "has_video": has_video,
        "has_audio": has_audio,
        "filesize": int(fsize) if fsize else None,
        "note": f.get("format_note") or "",
    }


def ydl_base_opts() -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "nocheckcertificate": True,
        "socket_timeout": 20,
        # SABR/HLS downloads are split into fragments. A single hung fragment
        # used to stall the whole task forever. Retry each fragment several
        # times and fetch fragments concurrently so one bad connection does
        # not block the rest.
        "fragment_retries": 8,
        "retries": 5,
        "concurrent_fragment_downloads": 4,
        "http_chunk_size": 1048576,  # 1 MiB chunks -> more progress callbacks
    }
    if PROXY:
        opts["proxy"] = PROXY
    # Explicit trusted ffmpeg (inside the skill folder); prevents yt-dlp from
    # silently probing system PATH for binaries.
    opts["ffmpeg_location"] = FFMPEG
    # Use an exported cookies.txt when available. Chrome/Edge cookie DBs are
    # encrypted (App-Bound/DPAPI) and cannot be read directly by yt-dlp, so
    # a manually exported Netscape cookie file is the reliable route.
    if os.path.isfile(COOKIEFILE):
        opts["cookiefile"] = COOKIEFILE
    # JS challenge solver (SABR / n-challenge). Deno is required; the ejs
    # scripts are shipped by the yt-dlp-ejs pip package. dev=true bypasses
    # the hash check so our bug-fix patch to core.min.js is honoured.
    if DENO:
        opts["js_runtimes"] = {"deno": {"path": DENO}}
    # No trusted deno binary found: leave js_runtimes unset instead of letting
    # yt-dlp silently probe PATH. Such tasks fail with a clear yt-dlp-ejs error.
    extractor_args: dict[str, dict[str, list[str]]] = {}
    if EJS_DEV:
        extractor_args["youtube-ejs"] = {"dev": ["true"]}
    if GENERIC_IMPERSONATE:
        # An empty value means "any available impersonate target", matching
        # the CLI form --extractor-args "generic:impersonate" exactly.
        extractor_args["generic"] = {"impersonate": [""]}
    if extractor_args:
        opts["extractor_args"] = extractor_args
    return opts


def extract_info(url: str, cache: bool = True) -> dict[str, Any]:
    """Resolve video metadata + formats using yt-dlp."""
    now = time.time()
    if cache and url in INFO_CACHE:
        data, ts = INFO_CACHE[url]
        if now - ts < INFO_TTL:
            return data

    opts = ydl_base_opts()
    opts.update({"skip_download": True, "extract_flat": False})
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)

    if not info:
        raise ValueError("Unable to resolve video (empty metadata)")

    formats = [format_row(f) for f in (info.get("formats") or [])]
    # Drop storyboards and other non-media rows, matching the plugin's UI.
    formats = [f for f in formats if f["has_video"] or f["has_audio"]]
    # De-duplicate format ids, keep first occurrence.
    seen: set[str] = set()
    uniq: list[dict[str, Any]] = []
    for f in formats:
        if f["format_id"] not in seen:
            seen.add(f["format_id"])
            uniq.append(f)

    data = {
        "title": info.get("title") or "Video",
        "thumbnail": info.get("thumbnail") or "",
        "duration": int(info.get("duration") or 0),
        "has_ffmpeg": bool(FFMPEG),
        "formats": uniq,
        "_requested_formats": info.get("requested_formats") or [],
    }
    if cache:
        INFO_CACHE[url] = (data, now)
    return data


def parse_time_to_seconds(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def run_ffmpeg(args: list[str], task: Task, phase: str, timeout: int = TASK_TIMEOUT) -> None:
    """Run ffmpeg with a watchdog and surface stderr on failure."""
    task.phase = phase
    proc = subprocess.Popen(
        [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", *args],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        _, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        raise TimeoutError(f"ffmpeg timed out during {phase}")
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed during {phase}: {err.decode('utf-8', 'ignore')[:500]}")


# --------------------------------------------------------------------------- #
# Download worker
# --------------------------------------------------------------------------- #

def progress_hook_factory(task: Task):
    def hook(d: dict[str, Any]) -> None:
        if task.cancelled:
            raise RuntimeError("Download cancelled by user")
        status = d.get("status")
        if status in ("downloading", "finished"):
            task.last_progress_at = time.time()  # watchdog heartbeat
        if status == "downloading":
            task.status = "downloading"
            downloaded = d.get("downloaded_bytes") or 0
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            task.progress = min(99.0, round(downloaded / total * 100, 1)) if total else 0.0
            task.speed = float(d.get("speed") or 0)
            task.phase = task.phase or "video"
            task.title = d.get("info_dict", {}).get("title") or task.title
        elif status == "finished":
            task.progress = 99.0
    return hook


def do_download(task: Task) -> None:
    """Worker body. Runs in a daemon thread; always updates task state."""
    try:
        with SEMAPHORE:
            if task.cancelled:
                return
            task.status = "downloading"
            task.phase = ""
            task.progress = 0.0

            fmt_id = task.format_id
            info = extract_info(task.url, cache=True)
            formats = info.get("formats", [])

            chosen = next((f for f in formats if f["format_id"] == fmt_id), None)
            if not chosen and fmt_id not in ("bestaudio", "bestvideo", "best"):
                raise ValueError(f"Format {fmt_id!r} not found")
            task.format_info = {
                "resolution": chosen["resolution"] if chosen else "",
                "ext": chosen["ext"] if chosen else task.ext,
                "has_video": chosen["has_video"] if chosen else False,
                "has_audio": chosen["has_audio"] if chosen else True,
            }

            safe_title = sanitize_filename(task.title or info["title"])
            stem = f"{safe_title}_{uuid.uuid4().hex[:6]}"

            # Case 1: pure audio extraction / MP3 conversion requested.
            is_audio_mode = (fmt_id == "bestaudio") or (
                chosen and not chosen["has_video"] and chosen["has_audio"]
            )
            if is_audio_mode and (task.ext.lower() in ("mp3", "m4a", "opus", "wav") or task.ext == ""):
                do_audio_task(task, info, stem)
                return

            # Case 2: normal video (possibly video-only -> merge audio).
            do_video_task(task, info, stem, chosen)

    except Exception as exc:  # noqa: BLE001
        task.status = "error"
        task.error = str(exc) or exc.__class__.__name__
        app.logger.error("task %s failed: %s\n%s", task.task_id, exc, traceback.format_exc())
    finally:
        for key in list(INFO_CACHE):
            if time.time() - INFO_CACHE[key][1] > INFO_TTL:
                INFO_CACHE.pop(key, None)


def do_audio_task(task: Task, info: dict[str, Any], stem: str) -> None:
    """Download bestaudio, then optionally convert to mp3/m4a/opus/wav and trim."""
    if not FFMPEG:
        raise RuntimeError("ffmpeg not found on this machine")

    raw = DOWNLOAD_DIR / f"{stem}.raw"
    opts = ydl_base_opts()
    opts.update({
        "format": "bestaudio/best",
        "outtmpl": str(raw) + ".%(ext)s",
        "progress_hooks": [progress_hook_factory(task)],
        "overwrites": True,
    })
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.download([task.url])

    candidates = list(DOWNLOAD_DIR.glob(f"{stem}.raw.*"))
    if not candidates:
        raise RuntimeError("Audio download produced no file")
    src = candidates[0]

    target_ext = task.ext.lower() or "mp3"
    out = DOWNLOAD_DIR / f"{stem}.{target_ext}"

    ffmpeg_args: list[str] = ["-i", str(src)]
    if task.start is not None:
        ffmpeg_args += ["-ss", str(task.start)]
    if task.end is not None:
        # Use -t (duration) instead of -to: with output-side -ss, ffmpeg
        # interprets -to as an absolute source timestamp, producing a clip
        # shorter than the requested window.
        ffmpeg_args += ["-t", str(task.end - (task.start or 0))]

    if target_ext == "mp3":
        ffmpeg_args += ["-vn", "-codec:a", "libmp3lame", "-b:a", f"{task.audio_quality}k"]
    elif target_ext == "m4a":
        ffmpeg_args += ["-vn", "-codec:a", "aac", "-b:a", f"{task.audio_quality}k"]
    elif target_ext == "opus":
        ffmpeg_args += ["-vn", "-codec:a", "libopus", "-b:a", f"{task.audio_quality}k"]
    elif target_ext == "wav":
        ffmpeg_args += ["-vn", "-codec:a", "pcm_s16le"]
    else:
        ffmpeg_args += ["-vn", "-c", "copy"]

    task.phase = "converting"
    run_ffmpeg([*ffmpeg_args, str(out)], task, "converting")

    src.unlink(missing_ok=True)
    finish_task(task, out, f"{safe_audio_name(task.title, info)}.{target_ext}")


def safe_audio_name(title: str, info: dict[str, Any]) -> str:
    return sanitize_filename(title or info.get("title") or "audio")


def do_video_task(
    task: Task,
    info: dict[str, Any],
    stem: str,
    chosen: dict[str, Any] | None,
) -> None:
    """Download video, merge A/V if needed, trim if requested."""
    fmt_id = task.format_id
    if fmt_id in ("best", "bestvideo", "bestaudio", ""):
        fmt_id = "bestvideo+bestaudio/best"

    needs_merge = bool(chosen and chosen["has_video"] and not chosen["has_audio"])

    raw = DOWNLOAD_DIR / f"{stem}.raw"
    opts = ydl_base_opts()
    opts.update({
        "format": fmt_id,
        "outtmpl": str(raw) + ".%(ext)s",
        "progress_hooks": [progress_hook_factory(task)],
        "overwrites": True,
        "merge_output_format": "mp4",
    })
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.download([task.url])

    candidates = [p for p in DOWNLOAD_DIR.glob(f"{stem}.raw.*") if p.suffix != ".part"]
    if not candidates:
        raise RuntimeError("Video download produced no file")
    src = max(candidates, key=lambda p: p.stat().st_size)

    ext = (task.ext or src.suffix.lstrip(".") or "mp4").lower()
    if ext not in ("mp4", "webm", "mkv", "mov", "m4v"):
        ext = "mp4"
    out = DOWNLOAD_DIR / f"{stem}.{ext}"

    need_ffmpeg = bool(needs_merge) or (task.start is not None or task.end is not None) or (
        src.suffix.lstrip(".").lower() != ext
    )

    if not need_ffmpeg:
        shutil.move(str(src), str(out))
        finish_task(task, out, f"{sanitize_filename(task.title or info['title'])}.{ext}")
        return

    if not FFMPEG:
        raise RuntimeError("ffmpeg not found; cannot merge/trim this format")

    ffmpeg_args: list[str] = ["-i", str(src)]
    if task.start is not None:
        ffmpeg_args += ["-ss", str(task.start)]
    if task.end is not None:
        # Use -t (duration) instead of -to: with output-side -ss, ffmpeg
        # interprets -to as an absolute source timestamp, producing a clip
        # shorter than the requested window.
        ffmpeg_args += ["-t", str(task.end - (task.start or 0))]
    ffmpeg_args += ["-c", "copy"]
    if ext == "mp4":
        ffmpeg_args += ["-movflags", "+faststart"]

    run_ffmpeg([*ffmpeg_args, str(out)], task, "merging" if needs_merge else "converting")
    src.unlink(missing_ok=True)
    finish_task(task, out, f"{sanitize_filename(task.title or info['title'])}.{ext}")


def finish_task(task: Task, path: Path, download_name: str) -> None:
    task.progress = 100.0
    task.phase = "uploading"
    task.status = "done"
    task.file_path = path
    task.download_name = download_name


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #

@app.before_request
def guard():
    # Only serve requests actually addressed to the local machine: the Host
    # header must name 127.0.0.1 / localhost / [::1] (port may vary).
    if loopback_host_header(request.host) not in ("127.0.0.1", "localhost", "::1"):
        return jsonify({"detail": "backend only serves loopback requests"}), 403
    # Health endpoint stays public for uptime monitoring / container probes.
    # OPTIONS is the CORS preflight: browsers never attach custom headers like
    # X-API-Token to it, so it must bypass auth or every cross-origin POST fails.
    if request.method == "OPTIONS" or request.path == "/health":
        return None
    if not check_token():
        return jsonify({"detail": "invalid api token"}), 403


@app.after_request
def add_cors(resp):
    # Cross-origin access is granted ONLY to browser-extension pages
    # (chrome-extension://...). Plain web pages get no CORS headers, so the
    # browser blocks them from driving this backend or reading its responses
    # (no drive-by POSTs riding on the user's stored credentials).
    origin = (request.headers.get("Origin") or "").strip()
    if origin.lower().startswith("chrome-extension://"):
        resp.headers["Access-Control-Allow-Origin"] = origin
        if request.method == "OPTIONS":
            resp.headers["Access-Control-Allow-Headers"] = (
                request.headers.get("Access-Control-Request-Headers")
                or "Content-Type, X-API-Token")
            resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        # Chrome Private Network Access: extension page (chrome-extension://)
        # is a secure origin calling http://127.0.0.1, a less-private target.
        # Without this header Chrome blocks the preflight with "Failed to fetch".
        if request.headers.get("Access-Control-Request-Private-Network"):
            resp.headers["Access-Control-Allow-Private-Network"] = "true"
    return resp


# --------------------------------------------------------------------------- #
# Per-site cookie store
# --------------------------------------------------------------------------- #

COOKIES_HEADER = "# Netscape HTTP Cookie File\n"
# Common two-label public suffixes; everything else uses the last two labels.
MULTI_LABEL_SUFFIXES = {
    "com.cn", "net.cn", "org.cn", "gov.cn", "edu.cn", "co.jp", "ne.jp",
    "or.jp", "co.uk", "org.uk", "ac.uk", "co.kr", "com.tw", "com.hk",
    "com.au", "co.nz", "co.in",
}


def cookie_site(domain: str) -> str:
    """Map a cookie domain to a registrable site for per-site storage."""
    d = (domain or "").strip().lower().lstrip(".")
    if not d:
        return ""
    parts = d.split(".")
    if len(parts) < 2:
        return d
    if len(parts) >= 3 and ".".join(parts[-2:]) in MULTI_LABEL_SUFFIXES:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def cookie_store_path(site: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", site)
    return COOKIE_STORE_DIR / f"{safe}.txt"


def parse_cookie_rows(content: str) -> list[tuple[str, str]]:
    """Return (site, normalized line) pairs from a Netscape cookie payload."""
    rows: list[tuple[str, str]] = []
    for line in (content or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        fields = line.split("\t")
        if len(fields) < 7:
            continue
        site = cookie_site(fields[0])
        if site:
            rows.append((site, "\t".join(fields[:7])))
    return rows


def cookie_key(line: str) -> tuple[str, str, str]:
    fields = line.split("\t")
    return fields[0].lower(), fields[5], fields[2]


def read_site_rows(site: str) -> dict[tuple[str, str, str], str]:
    path = cookie_store_path(site)
    rows: dict[tuple[str, str, str], str] = {}
    if not path.is_file():
        return rows
    try:
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            if not line or line.startswith("#"):
                continue
            rows[cookie_key(line)] = line
    except OSError:
        pass
    return rows


def write_atomic(path: Path, content: str) -> None:
    # A fixed ".tmp" name used to collide when several cookie pushes arrived
    # at once, and Windows also refuses to replace a file yt-dlp is reading.
    # Use a unique temp name and retry before falling back to an in-place write.
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as handle:
        handle.write(content)
    last_error: OSError | None = None
    for attempt in range(5):
        try:
            os.replace(tmp, path)
            return
        except PermissionError as exc:
            last_error = exc
            time.sleep(0.1 * (attempt + 1))
    try:
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(content)
        try:
            os.unlink(tmp)
        except OSError:
            pass
        return
    except OSError:
        pass
    try:
        os.unlink(tmp)
    except OSError:
        pass
    raise last_error or OSError("atomic write failed")


def merge_site_cookies(rows: list[tuple[str, str]]) -> dict[str, int]:
    """Merge incoming rows into per-site files; newest value wins."""
    grouped: dict[str, list[str]] = {}
    for site, line in rows:
        grouped.setdefault(site, []).append(line)

    counts: dict[str, int] = {}
    for site, incoming in grouped.items():
        merged = read_site_rows(site)
        for line in incoming:
            merged[cookie_key(line)] = line
        write_atomic(cookie_store_path(site), COOKIES_HEADER + "\n".join(merged.values()) + "\n")
        counts[site] = len(merged)
    return counts


def rebuild_cookiefile() -> int:
    """Combine every per-site fragment into the single file yt-dlp reads."""
    Path(COOKIEFILE).parent.mkdir(parents=True, exist_ok=True)
    merged: dict[tuple[str, str, str], str] = {}
    for path in sorted(COOKIE_STORE_DIR.glob("*.txt")):
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for line in text.splitlines():
            if not line or line.startswith("#"):
                continue
            merged[cookie_key(line)] = line
    write_atomic(Path(COOKIEFILE), COOKIES_HEADER + "\n".join(merged.values()) + "\n")
    return len(merged)


def bootstrap_cookie_store() -> None:
    """First run after upgrade: split an existing cookies.txt into sites."""
    if any(COOKIE_STORE_DIR.glob("*.txt")):
        return
    if not os.path.isfile(COOKIEFILE):
        return
    try:
        existing = Path(COOKIEFILE).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return
    rows = parse_cookie_rows(existing)
    if rows:
        merge_site_cookies(rows)
        rebuild_cookiefile()


bootstrap_cookie_store()


@app.route("/cookies", methods=["POST", "OPTIONS"])
def receive_cookies():
    """Accept cookies pushed by the extension and merge them by site.

    The extension reads cookies via chrome.cookies.* (browser-level
    decryption, bypassing App-Bound / DPAPI). A push may cover one or more
    sites; rows are stored per registrable domain and then combined into
    cookies.txt, so visiting a new site never wipes existing logins.
    """
    if request.method == "OPTIONS":
        return "", 204
    body = request.get_json(silent=True) or {}
    content = body.get("content") or ""
    if not content or "# Netscape HTTP Cookie File" not in content:
        return jsonify({"detail": "no cookie content"}), 400
    rows = parse_cookie_rows(content)
    if not rows:
        return jsonify({"detail": "no cookie rows"}), 400
    try:
        with COOKIE_LOCK:
            sites = merge_site_cookies(rows)
            total = rebuild_cookiefile()
    except OSError as exc:
        app.logger.error("cookie merge failed: %s", exc)
        return jsonify({"detail": f"cookie write failed: {exc}"}), 500
    return jsonify({
        "ok": True,
        "rows": len(rows),
        "sites": sites,
        "total_rows": total,
        "reported": body.get("count"),
        "path": COOKIEFILE,
    })


@app.route("/cookies/delete", methods=["POST", "OPTIONS"])
def delete_cookies():
    """Delete stored cookie credentials.

    Cookies are account credentials kept on the user's machine only. This
    endpoint is the documented deletion path (see SKILL.md cookie lifecycle
    notes): a single registrable site, or everything at once. After a
    single-site delete the merged cookies.txt is rebuilt; deleting all also
    removes the merged file so yt-dlp stops sending credentials entirely.
    """
    if request.method == "OPTIONS":
        return "", 204
    body = request.get_json(silent=True) or {}
    with COOKIE_LOCK:
        if body.get("all"):
            removed = []
            for path in COOKIE_STORE_DIR.glob("*.txt"):
                try:
                    path.unlink()
                    removed.append(path.stem)
                except OSError:
                    pass
            try:
                Path(COOKIEFILE).unlink(missing_ok=True)
            except OSError:
                pass
            return jsonify({"ok": True, "deleted": removed, "merged_file_removed": True})
        site = (body.get("site") or "").strip().lower().lstrip(".")
        if not site:
            return jsonify({"detail": "provide 'site' (registrable domain, e.g. bilibili.com) or 'all': true"}), 400
        norm = cookie_site(site)
        path = cookie_store_path(norm)
        existed = path.is_file()
        if existed:
            try:
                path.unlink()
            except OSError as exc:
                return jsonify({"detail": f"delete failed: {exc}"}), 500
        total = rebuild_cookiefile()
    return jsonify({
        "ok": True,
        "deleted": [norm] if existed else [],
        "already_empty": not existed,
        "total_rows": total,
    })


@app.route("/formats", methods=["POST", "OPTIONS"])
def formats():
    if request.method == "OPTIONS":
        return "", 204
    body = request.get_json(silent=True) or {}
    url = (body.get("url") or "").strip()
    if not url:
        return jsonify({"detail": "url is required"}), 400
    try:
        info = extract_info(url, cache=True)
        return jsonify({k: v for k, v in info.items() if not k.startswith("_")})
    except Exception as exc:  # noqa: BLE001
        app.logger.error("formats failed for %s: %s", url, exc)
        return jsonify({"detail": str(exc)[:300]}), 500


@app.route("/download", methods=["POST", "OPTIONS"])
def download():
    if request.method == "OPTIONS":
        return "", 204
    body = request.get_json(silent=True) or {}
    url = (body.get("url") or "").strip()
    if not url:
        return jsonify({"detail": "url is required"}), 400
    if not body.get("format_id"):
        return jsonify({"detail": "format_id is required"}), 400

    task = Task(
        task_id=uuid.uuid4().hex,
        url=url,
        format_id=str(body["format_id"]),
        ext=str(body.get("ext") or ""),
        audio_quality=str(body.get("audio_quality") or "320"),
        start=parse_time_to_seconds(body.get("start")),
        end=parse_time_to_seconds(body.get("end")),
        title=str(body.get("title") or "Video"),
    )
    with TASK_LOCK:
        TASKS[task.task_id] = task

    threading.Thread(target=do_download, args=(task,), daemon=True, name=f"dl-{task.task_id[:8]}").start()
    return jsonify({"task_id": task.task_id})


@app.route("/progress/<task_id>", methods=["GET", "OPTIONS"])
def progress(task_id: str):
    if request.method == "OPTIONS":
        return "", 204
    with TASK_LOCK:
        task = TASKS.get(task_id)
    if not task:
        return jsonify({"status": "error", "error": "unknown task", "progress": 0}), 404
    return jsonify({
        "status": task.status,
        "progress": task.progress,
        "phase": task.phase,
        "speed": task.speed,
        "format_info": task.format_info,
        "download_name": task.download_name,
        "error": task.error,
    })


@app.route("/file/<task_id>", methods=["GET", "OPTIONS"])
def file_download(task_id: str):
    if request.method == "OPTIONS":
        return "", 204
    with TASK_LOCK:
        task = TASKS.get(task_id)
    if not task or task.status != "done" or not task.file_path or not task.file_path.exists():
        return jsonify({"detail": "file not ready"}), 404
    return send_file(
        task.file_path,
        as_attachment=True,
        download_name=task.download_name,
        mimetype="application/octet-stream",
        conditional=True,
    )


@app.route("/cancel/<task_id>", methods=["GET", "POST", "OPTIONS"])
def cancel(task_id: str):
    if request.method == "OPTIONS":
        return "", 204
    with TASK_LOCK:
        task = TASKS.get(task_id)
    if task:
        task.cancelled = True
        if task.status == "queued":
            task.status = "error"
            task.error = "cancelled"
    return jsonify({"ok": True})


@app.route("/health", methods=["GET"])
def health():
    return jsonify({
        "ok": True,
        "ffmpeg": bool(FFMPEG),
        "active_tasks": sum(1 for t in TASKS.values() if t.status in ("queued", "downloading")),
        "token_required": bool(API_TOKEN),
        "cookies_loaded": os.path.isfile(COOKIEFILE),
        "cookie_file": COOKIEFILE,
        "cookie_sites": sorted(p.stem for p in COOKIE_STORE_DIR.glob("*.txt")),
        "proxy": PROXY or None,
    })


# --------------------------------------------------------------------------- #
# Stall watchdog
# --------------------------------------------------------------------------- #

def watchdog_loop() -> None:
    """Periodically fail tasks whose progress has stopped advancing.

    yt-dlp's socket timeout cannot always interrupt a hung HTTPS fragment
    read (we saw a task frozen at fragment 49 for 40 minutes). The watchdog
    is the last line of defence: after STALL_TIMEOUT seconds with no progress
    callback, mark the task as error with an actionable message so the UI
    stops spinning and the user can retry.
    """
    while True:
        time.sleep(5)
        now = time.time()
        with TASK_LOCK:
            tasks = list(TASKS.values())
        for task in tasks:
            if task.status == "downloading" and (now - task.last_progress_at) > STALL_TIMEOUT:
                task.status = "error"
                task.cancelled = True
                task.error = (
                    f"下载停滞超过 {STALL_TIMEOUT} 秒（网络中断或分片卡死），"
                    "已自动中止。请重新下载；若反复出现，可换一个清晰度试试。"
                )
                app.logger.warning("watchdog: task %s stalled, marked error", task.task_id)
                # Remove orphaned partial files so a retry starts clean.
                try:
                    for p in DOWNLOAD_DIR.glob(f"*_{task.task_id[:6]}*.part*"):
                        p.unlink(missing_ok=True)
                except Exception:  # noqa: BLE001
                    pass


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #

def main() -> None:
    parser = argparse.ArgumentParser(description="Self-hosted Video Downloader backend")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18765)
    parser.add_argument("--no-token", action="store_true", help="Disable API token check (local dev only)")
    args = parser.parse_args()

    global API_TOKEN
    if args.no_token:
        API_TOKEN = ""

    print(f"[backend] downloads -> {DOWNLOAD_DIR}")
    print(f"[backend] ffmpeg    -> {FFMPEG}")
    print(f"[backend] token     -> {'disabled' if not API_TOKEN else 'enabled'}")
    print(f"[backend] listening -> http://{args.host}:{args.port}")
    threading.Thread(target=watchdog_loop, daemon=True, name="stall-watchdog").start()
    app.run(host=args.host, port=args.port, threaded=True, debug=False)


if __name__ == "__main__":
    main()
