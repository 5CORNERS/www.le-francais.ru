#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Prune orphaned static assets outside the latest N deploy manifests."""

import os
import sys
import time


DEFAULT_APP_DIRS = (
    "/var/www/static/courses",
    "/var/www/static/le-francais",
)
MANIFEST_DIR_NAME = ".deploy-manifests"
DEFAULT_KEEP_MANIFESTS = 10
DEFAULT_GRACE_SECONDS = 86400


def _sanitize_relative_path(raw_line):
    line = raw_line.strip().replace("\\", "/")
    if not line or line.startswith("/"):
        return None
    normalized = os.path.normpath(line).replace("\\", "/")
    if normalized in ("", ".") or normalized.startswith("../") or normalized == ".." or "/../" in normalized:
        return None
    return normalized


def prune_app_dir(app_dir, keep_manifests=DEFAULT_KEEP_MANIFESTS, grace_seconds=DEFAULT_GRACE_SECONDS, now_fn=time.time):
    summary = {"kept_manifests": 0, "deleted_files": 0, "deleted_manifests": 0}
    if not os.path.isdir(app_dir):
        return summary

    manifest_dir = os.path.join(app_dir, MANIFEST_DIR_NAME)
    if not os.path.isdir(manifest_dir):
        return summary

    manifest_names = sorted(
        (
            name
            for name in os.listdir(manifest_dir)
            if name.endswith(".txt") and os.path.isfile(os.path.join(manifest_dir, name))
        ),
        reverse=True,
    )
    if len(manifest_names) <= keep_manifests:
        summary["kept_manifests"] = len(manifest_names)
        return summary

    kept_names = manifest_names[:keep_manifests]
    dropped_names = manifest_names[keep_manifests:]
    summary["kept_manifests"] = len(kept_names)

    protected_rel_paths = set()
    for mname in kept_names:
        protected_rel_paths.add("%s/%s" % (MANIFEST_DIR_NAME, mname))
        mpath = os.path.join(manifest_dir, mname)
        with open(mpath, "r", encoding="utf-8") as handle:
            for raw_line in handle:
                clean = _sanitize_relative_path(raw_line)
                if clean is not None:
                    protected_rel_paths.add(clean)

    if len(protected_rel_paths) <= len(kept_names):
        sys.stderr.write(
            "[static-prune] WARN: %s retained manifests protect 0 asset paths; aborting prune safely.\n" % app_dir
        )
        return summary

    now_ts = float(now_fn())
    dropped_rel_set = set("%s/%s" % (MANIFEST_DIR_NAME, name) for name in dropped_names)

    for dirpath, dirnames, filenames in os.walk(app_dir):
        for fname in filenames:
            full_path = os.path.join(dirpath, fname)
            rel_path = os.path.relpath(full_path, app_dir).replace("\\", "/")
            if rel_path in protected_rel_paths:
                continue
            try:
                st = os.lstat(full_path)
            except OSError:
                continue
            if (now_ts - st.st_mtime) < grace_seconds:
                continue
            try:
                os.unlink(full_path)
                if rel_path in dropped_rel_set:
                    summary["deleted_manifests"] += 1
                else:
                    summary["deleted_files"] += 1
            except OSError:
                pass

    for dirpath, dirnames, filenames in os.walk(app_dir, topdown=False):
        if os.path.abspath(dirpath) in (os.path.abspath(app_dir), os.path.abspath(manifest_dir)):
            continue
        try:
            if not os.listdir(dirpath):
                os.rmdir(dirpath)
        except OSError:
            pass

    return summary


def main(argv=None):
    dirs = argv[1:] if argv and len(argv) > 1 else list(DEFAULT_APP_DIRS)
    for app_dir in dirs:
        result = prune_app_dir(app_dir)
        sys.stdout.write(
            "[static-prune] %s: kept_manifests=%d deleted_files=%d deleted_manifests=%d\n"
            % (app_dir, result["kept_manifests"], result["deleted_files"], result["deleted_manifests"])
        )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
