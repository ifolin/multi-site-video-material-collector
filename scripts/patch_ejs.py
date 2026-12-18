#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Fix for yt-dlp/ejs issue #79 (addOnDisposeCallback is not a function).

yt-dlp-ejs 0.8.0's preprocessor strips ALL top-level ExpressionStatements
that are not assignments/literals, including prototype-inheritance calls
like `g.z(Sub, Base)`. On certain YouTube players this leaves classes without
inherited methods, so the n-challenge solver throws and downloads fail with
"The downloaded file is empty" / "No video formats found".

This patch makes the filter ALSO keep top-level CallExpression statements
whose callee is a MemberExpression (the shape of `g.z(...)`). Verified working
on player b485e332 (2026-11-29).

Run this AFTER any `pip install --upgrade yt-dlp[default]` / yt-dlp-ejs,
since reinstalling overwrites core.min.js. The backend's ydl_base_opts()
sets `youtube-ejs:dev=true` so yt-dlp skips the hash check and uses the patch.

Usage:
    python patch_ejs.py
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

OLD = 't.body=t.body.filter(e=>"ExpressionStatement"!==e.type||("AssignmentExpression"===e.expression.type||"Literal"===e.expression.type))'
NEW = 't.body=t.body.filter(e=>"ExpressionStatement"!==e.type||("AssignmentExpression"===e.expression.type||"Literal"===e.expression.type||("CallExpression"===e.expression.type&&"MemberExpression"===e.expression.callee.type)))'


def main() -> int:
    try:
        import yt_dlp_ejs
    except ImportError:
        print("[ERROR] yt-dlp-ejs not installed. Run: pip install yt-dlp[default]")
        return 1

    core = Path(yt_dlp_ejs.__file__).parent / "yt" / "solver" / "core.min.js"
    if not core.is_file():
        print(f"[ERROR] core.min.js not found at {core}")
        return 1

    src = core.read_text(encoding="utf-8")

    if NEW in src:
        print(f"[OK] Patch already applied: {core}")
        return 0

    if OLD not in src:
        print("[WARN] Expected filter not found — yt-dlp-ejs version may have changed.")
        print(f"       Please re-check issue https://github.com/yt-dlp/ejs/issues/79")
        print(f"       File: {core}")
        return 2

    backup = core.with_suffix(core.suffix + ".bak")
    if not backup.exists():
        shutil.copy2(core, backup)
        print(f"[OK] Backup saved: {backup}")

    core.write_text(src.replace(OLD, NEW), encoding="utf-8")
    print(f"[OK] Patched: {core}")
    print("[OK] Restart the backend to pick up the change.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
