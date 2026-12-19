#!/usr/bin/env python3
"""Lightweight CLI for the local Video Material Collector backend.

Designed to be called by an AI assistant from a chat session. All output is
JSON on stdout; progress messages go to stderr so stdout stays parseable.
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_SERVER = os.environ.get("COLLECTOR_SERVER") or "http://127.0.0.1:18765"
DEFAULT_TOKEN = os.environ.get("COLLECTOR_API_TOKEN") or ""
TIMEOUT = 30

# The CLI only ever talks to the local backend. This is the same whitelist the
# browser extension enforces: plain http to 127.0.0.1 / localhost / [::1] only
# (port may vary). Everything else — remote hosts, https, userinfo tricks — is
# rejected before any request is made, so cookie content can never be sent
# off-machine via --server or COLLECTOR_SERVER.
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


def loopback_server_url(raw):
    """Return a normalized loopback base URL, or None if rejected."""
    try:
        u = urllib.parse.urlparse(str(raw or "").strip())
    except ValueError:
        return None
    if u.scheme.lower() != "http":
        return None
    if "@" in (u.netloc or ""):
        return None
    host = (u.hostname or "").lower()
    if host not in LOOPBACK_HOSTS:
        return None
    return f"http://{u.netloc}"


def emit(obj, code=0):
    print(json.dumps(obj, ensure_ascii=False, indent=2))
    raise SystemExit(code)


def request(method, path, payload=None, server=DEFAULT_SERVER, token=DEFAULT_TOKEN, timeout=TIMEOUT):
    base = loopback_server_url(server)
    if not base:
        emit({
            "ok": False,
            "error": f"backend address rejected: {server}",
            "hint": "the CLI only talks to the local backend (http://127.0.0.1, http://localhost "
                    "or http://[::1]; port may vary); non-loopback addresses are refused before any "
                    "read or send, including cookie imports",
        }, 1)
    url = base.rstrip("/") + path
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["X-API-Token"] = token
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read()
            ctype = resp.headers.get("Content-Type", "")
            if "application/json" in ctype or path == "/health":
                return json.loads(raw.decode("utf-8", "replace"))
            return raw
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        try:
            detail = json.loads(body).get("detail", body)
        except ValueError:
            detail = body
        emit({"ok": False, "status": exc.code, "error": detail}, 1)
    except urllib.error.URLError as exc:
        emit({
            "ok": False,
            "error": f"cannot reach local backend at {base}: {exc.reason}",
            "hint": "start scripts/start.bat first, then check http://127.0.0.1:18765/health",
        }, 1)


def netscape_from_json(text):
    """Convert a JSON cookie array (common browser export) to Netscape text."""
    try:
        rows = json.loads(text)
    except ValueError:
        return None
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
        return None
    lines = ["# Netscape HTTP Cookie File"]
    for row in rows:
        domain = str(row.get("domain") or "").strip()
        name = str(row.get("name") or "").strip()
        value = str(row.get("value") or "").strip()
        if not domain or not name:
            continue
        path = str(row.get("path") or "/")
        secure = "TRUE" if row.get("secure") else "FALSE"
        exp = row.get("expirationDate") or row.get("expires") or 2000000000
        try:
            exp = int(float(exp))
        except (TypeError, ValueError):
            exp = 2000000000
        lines.append("\t".join([
            domain if domain.startswith(".") else "." + domain.lstrip("."),
            "TRUE" if domain.startswith(".") else "FALSE",
            path,
            secure,
            str(exp),
            name,
            value,
        ]))
    return "\n".join(lines) + "\n" if len(lines) > 1 else None


def resolve_out_path(raw, base_dir):
    """Constrain --out to a safe, non-overwriting path inside base_dir.

    Only relative paths are accepted (they resolve inside the backend's
    download directory). Absolute paths, ".." escapes and symlinked targets
    are rejected; an existing file is never overwritten — a numbered sibling
    is used instead.
    """
    p = Path(raw)
    if p.is_absolute():
        emit({
            "ok": False,
            "error": "--out must be a relative path inside the backend download directory",
            "hint": f"e.g. --out \"clips/clip.mp4\" (resolves under {base_dir}); "
                    "to move the file elsewhere, copy it after downloading",
        }, 1)
    root = Path(base_dir).resolve()
    target = (root / p).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        emit({
            "ok": False,
            "error": "--out escapes the backend download directory (\"..\" or a symlink)",
        }, 1)
    if target.exists():
        stem, suffix = target.stem, target.suffix
        i = 1
        while True:
            cand = target.with_name(f"{stem}({i}){suffix}")
            if not cand.exists():
                target = cand
                break
            i += 1
    return target


def resolve_input_path(raw, base_dir):
    """Constrain an input file to a safe relative path inside base_dir.

    Only relative paths are accepted: they resolve inside the backend's
    controlled cookie-import folder. Absolute paths, ".." escapes and
    symlinked targets resolving outside the folder are rejected, so the
    import step can never be used to read arbitrary local files.
    """
    p = Path(raw)
    if p.is_absolute():
        emit({
            "ok": False,
            "error": "cookie file must be a relative path inside the backend cookie-import folder",
            "hint": f"save the exported cookies.txt into {base_dir} and pass its file name, e.g. cookies.txt",
        }, 1)
    root = Path(base_dir).resolve()
    target = (root / p).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        emit({
            "ok": False,
            "error": "cookie file escapes the backend cookie-import folder (\"..\" or a symlink)",
        }, 1)
    if not target.is_file():
        emit({
            "ok": False,
            "error": f"cookie file not found: {target}",
            "hint": f"save the exported cookies.txt into {base_dir} first, then import it by file name",
        }, 1)
    return target


def cmd_health(args):
    emit(request("GET", "/health", server=args.server, token=args.token))


def cmd_formats(args):
    emit(request("POST", "/formats", {"url": args.url}, server=args.server, token=args.token))


def cmd_download(args):
    payload = {
        "url": args.url,
        "format_id": args.format_id,
        "ext": args.ext or "",
        "title": args.title or "Video",
    }
    if args.audio_quality:
        payload["audio_quality"] = args.audio_quality
    if args.start is not None:
        payload["start"] = args.start
    if args.end is not None:
        payload["end"] = args.end
    result = request("POST", "/download", payload, server=args.server, token=args.token)
    tid = result["task_id"]
    if not args.wait:
        emit(result)

    backend = request("GET", "/health", server=args.server, token=args.token)
    base_dir = Path(backend["cookie_file"]).parent
    deadline = time.time() + args.timeout
    last = -1
    while time.time() < deadline:
        p = request("GET", "/progress/" + tid, server=args.server, token=args.token)
        cur = int(p.get("progress") or 0)
        if cur != last and cur % 10 < 3:
            print(f"[{p.get('status')}] {cur}% {p.get('phase') or ''}", file=sys.stderr)
            last = cur
        if p.get("status") in ("done", "error"):
            if p["status"] == "error":
                emit({"ok": False, "task_id": tid, "error": p.get("error")}, 1)
            name = p.get("download_name") or ""
            local_path = str(base_dir / "downloads" / name) if name else ""
            out = {
                "ok": True,
                "task_id": tid,
                "status": "done",
                "download_name": name,
                "file_path": local_path,
                "backend_url": args.server,
            }
            if args.out:
                blob = request("GET", "/file/" + tid, server=args.server, token=args.token, timeout=600)
                out_path = resolve_out_path(args.out, base_dir / "downloads")
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_bytes(blob)
                out["saved_to"] = str(out_path)
            emit(out)
        time.sleep(1)
    emit({"ok": False, "task_id": tid, "error": "timed out waiting for download", "timeout": args.timeout}, 1)


def cmd_progress(args):
    emit(request("GET", "/progress/" + args.task_id, server=args.server, token=args.token))


def cmd_file(args):
    blob = request("GET", "/file/" + args.task_id, server=args.server, token=args.token, timeout=600)
    h = request("GET", "/health", server=args.server, token=args.token)
    base_dir = Path(h.get("cookie_file") or "").parent
    downloads = base_dir / "downloads"
    if args.out:
        out = resolve_out_path(args.out, downloads)
    else:
        out = resolve_out_path("download.bin", downloads)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(blob)
    emit({"ok": True, "saved_to": str(out.resolve()), "bytes": len(blob)})


def cmd_cookies_import(args):
    h = request("GET", "/health", server=args.server, token=args.token)
    cookie_file = h.get("cookie_file") or ""
    if not cookie_file:
        emit({
            "ok": False,
            "error": "backend did not report its cookie directory; start the backend first",
            "hint": "run scripts/start.bat, then retry",
        }, 1)
    base_dir = Path(cookie_file).parent / "cookie-imports"
    path = resolve_input_path(args.cookie_file, base_dir)
    raw = path.read_text(encoding="utf-8", errors="replace").strip()
    if not raw:
        emit({"ok": False, "error": "empty cookie file"}, 1)
    if "Netscape HTTP Cookie File" not in raw and raw.lstrip().startswith("["):
        converted = netscape_from_json(raw)
        if converted:
            raw = converted
    if "Netscape HTTP Cookie File" not in raw:
        emit({
            "ok": False,
            "error": "unrecognized cookie format",
            "hint": "export cookies in Netscape cookies.txt format (e.g. Get cookies.txt LOCALLY), or JSON cookie array",
        }, 1)
    result = request("POST", "/cookies", {"content": raw}, server=args.server, token=args.token)
    emit(result)


def cmd_cookies_delete(args):
    if args.all:
        payload = {"all": True}
    elif args.site:
        payload = {"site": args.site}
    else:
        emit({
            "ok": False,
            "error": "specify a site domain (see cookies-check) or --all",
            "hint": 'e.g. cookies-delete "bilibili.com", or cookies-delete --all to wipe every stored credential',
        }, 1)
    emit(request("POST", "/cookies/delete", payload, server=args.server, token=args.token))


def cmd_cookies_check(args):
    h = request("GET", "/health", server=args.server, token=args.token)
    emit({
        "ok": True,
        "cookies_loaded": h.get("cookies_loaded"),
        "cookie_sites": h.get("cookie_sites", []),
        "cookie_file": h.get("cookie_file"),
    })


def main():
    p = argparse.ArgumentParser(description="Video Material Collector local backend CLI")
    p.add_argument("--server", default=DEFAULT_SERVER, help="backend base URL — loopback only (http://127.0.0.1, http://localhost or http://[::1]; port may vary; default: %(default)s)")
    p.add_argument("--token", default=DEFAULT_TOKEN, help="COLLECTOR_API_TOKEN if enabled on the backend")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("health", help="check backend health").set_defaults(func=cmd_health)

    f = sub.add_parser("formats", help="list available formats for a URL")
    f.add_argument("url")
    f.set_defaults(func=cmd_formats)

    d = sub.add_parser("download", help="create a download task")
    d.add_argument("url")
    d.add_argument("--format-id", required=True, help="format_id from formats, or 'bestaudio' for MP3")
    d.add_argument("--ext", default="", help="mp4 / webm / mp3 / m4a ...")
    d.add_argument("--title", default="Video")
    d.add_argument("--audio-quality", default="", help="128 / 192 / 256 / 320 for audio mode")
    d.add_argument("--start", type=float, help="clip start in seconds")
    d.add_argument("--end", type=float, help="clip end in seconds")
    d.add_argument("--wait", action="store_true", help="poll until finished")
    d.add_argument("--timeout", type=int, default=900, help="wait timeout in seconds")
    d.add_argument("--out", default="", help="relative path inside the backend download dir (e.g. clips/clip.mp4); existing files are never overwritten")
    d.set_defaults(func=cmd_download)

    pr = sub.add_parser("progress", help="poll a task")
    pr.add_argument("task_id")
    pr.set_defaults(func=cmd_progress)

    fi = sub.add_parser("file", help="fetch a finished task file")
    fi.add_argument("task_id")
    fi.add_argument("--out", default="", help="relative path inside the backend download dir; existing files are never overwritten")
    fi.set_defaults(func=cmd_file)

    ci = sub.add_parser("cookies-import", help="import an exported cookie file from the backend cookie-import folder")
    ci.add_argument("cookie_file", help="file name inside backend/cookie-imports/ (relative paths only)")
    ci.set_defaults(func=cmd_cookies_import)

    cd_ = sub.add_parser("cookies-delete", help="delete stored cookie credentials (one site or all)")
    cd_.add_argument("site", nargs="?", default="", help="registrable domain shown by cookies-check, e.g. bilibili.com")
    cd_.add_argument("--all", action="store_true", help="delete every stored cookie file and the merged cookies.txt")
    cd_.set_defaults(func=cmd_cookies_delete)

    cc = sub.add_parser("cookies-check", help="show synced cookie domains")
    cc.set_defaults(func=cmd_cookies_check)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
