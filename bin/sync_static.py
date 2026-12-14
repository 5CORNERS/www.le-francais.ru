# -*- coding: utf-8 -*-
"""Fail-closed Render pre-deploy static asset sync to Tier-1 & Tier-2 Nginx proxies."""

import base64
import binascii
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time


DEFAULT_SOURCE_DIR = "/app/staticfiles"
MANIFEST_DIR_NAME = ".deploy-manifests"
PRECOMPRESSED_SUFFIXES = (".gz", ".br")
RETRY_BACKOFF_SECONDS = (5, 10)
MAX_ATTEMPTS = 3


def decode_b64_text_with_newline(raw_b64, label):
    cleaned = "".join((raw_b64 or "").split())
    if not cleaned:
        raise ValueError("Missing required base64 environment variable: %s" % label)
    try:
        decoded_bytes = base64.b64decode(cleaned.encode("ascii"), validate=True)
        text = decoded_bytes.decode("utf-8")
    except (ValueError, binascii.Error, UnicodeDecodeError) as exc:
        raise ValueError("Invalid base64 payload for %s: %s" % (label, exc))
    if not text.endswith("\n"):
        text = text + "\n"
    return text


def align_precompressed_mtimes(source_dir):
    aligned = 0
    for dirpath, dirnames, filenames in os.walk(source_dir):
        if os.path.basename(dirpath) == MANIFEST_DIR_NAME:
            dirnames[:] = []
            continue
        file_set = set(filenames)
        for name in filenames:
            for suffix in PRECOMPRESSED_SUFFIXES:
                if name.endswith(suffix):
                    base_name = name[:-len(suffix)]
                    if base_name in file_set:
                        base_path = os.path.join(dirpath, base_name)
                        comp_path = os.path.join(dirpath, name)
                        base_stat = os.stat(base_path)
                        comp_stat = os.stat(comp_path)
                        if int(comp_stat.st_mtime) != int(base_stat.st_mtime):
                            os.utime(comp_path, (base_stat.st_atime, base_stat.st_mtime))
                            aligned += 1
                    break
    return aligned


def write_deploy_manifest(source_dir, commit_sha, now_ts):
    rel_paths = []
    for dirpath, dirnames, filenames in os.walk(source_dir):
        dirnames[:] = sorted(d for d in dirnames if d != MANIFEST_DIR_NAME)
        for name in sorted(filenames):
            full_path = os.path.join(dirpath, name)
            rel_path = os.path.relpath(full_path, source_dir).replace("\\", "/")
            rel_paths.append(rel_path)

    rel_paths.sort()
    manifest_dir = os.path.join(source_dir, MANIFEST_DIR_NAME)
    if not os.path.isdir(manifest_dir):
        os.makedirs(manifest_dir)

    short_sha = (commit_sha or "manual").strip()[:12] or "manual"
    safe_sha = "".join(ch for ch in short_sha if ch.isalnum() or ch in ("-", "_")) or "manual"
    manifest_name = "%d-%s.txt" % (int(now_ts), safe_sha)
    manifest_path = os.path.join(manifest_dir, manifest_name)
    content = "\n".join(rel_paths) + ("\n" if rel_paths else "")
    with open(manifest_path, "wb") as handle:
        handle.write(content.encode("utf-8"))
    try:
        os.chmod(manifest_path, 0o644)
    except OSError:
        pass
    return manifest_path


def _create_ephemeral_ssh_files(key_text, known_hosts_text):
    base_tmp = "/dev/shm" if os.path.isdir("/dev/shm") and os.access("/dev/shm", os.W_OK) else None
    tmp_dir = tempfile.mkdtemp(prefix="static-sync-", dir=base_tmp)
    try:
        os.chmod(tmp_dir, 0o700)
    except OSError:
        pass
    key_path = os.path.join(tmp_dir, "id_ed25519")
    known_hosts_path = os.path.join(tmp_dir, "known_hosts")

    with open(key_path, "wb") as handle:
        handle.write(key_text.encode("utf-8"))
    with open(known_hosts_path, "wb") as handle:
        handle.write(known_hosts_text.encode("utf-8"))

    for path in (key_path, known_hosts_path):
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    return tmp_dir, key_path, known_hosts_path


def sync_one_target(target, source_dir, key_path, known_hosts_path, runner, sleep_fn, max_attempts=MAX_ATTEMPTS):
    ssh_cmd = (
        "ssh -i %s -o %s -o StrictHostKeyChecking=yes "
        "-o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=10"
    ) % (shlex.quote(key_path), shlex.quote("UserKnownHostsFile=%s" % known_hosts_path))
    src_with_slash = source_dir.rstrip("/\\") + "/"
    cmd = [
        "rsync",
        "-rtz",
        "--chmod=Du=rwx,Dgo=rx,Fu=rw,Fgo=r",
        "--timeout=60",
        "-e",
        ssh_cmd,
        src_with_slash,
        "%s:" % target,
    ]

    last_error = ""
    for attempt in range(1, max_attempts + 1):
        try:
            proc = runner(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        except Exception as exc:
            last_error = "exception on attempt %d: %s" % (attempt, exc)
            proc = None

        if proc is not None and proc.returncode == 0:
            return (target, True, "synced on attempt %d" % attempt)

        if proc is not None:
            err_msg = (proc.stderr or proc.stdout or "").strip()
            last_error = "exit %d on attempt %d: %s" % (proc.returncode, attempt, err_msg)

        if attempt < max_attempts:
            backoff = RETRY_BACKOFF_SECONDS[min(attempt - 1, len(RETRY_BACKOFF_SECONDS) - 1)]
            sys.stderr.write("[static-sync] %s failed (%s); retrying in %ds...\n" % (target, last_error, backoff))
            sleep_fn(backoff)

    return (target, False, last_error)


def run_sync(environ=None, runner=None, sleep_fn=time.sleep, now_fn=time.time):
    env = os.environ if environ is None else environ
    exec_runner = subprocess.run if runner is None else runner

    if (env.get("IS_PULL_REQUEST") or "").strip().lower() == "true":
        sys.stdout.write("[static-sync] Skipping static sync on Render pull-request preview.\n")
        return 0

    allowed_service_id = (env.get("STATIC_SYNC_ALLOWED_SERVICE_ID") or "").strip()
    current_service_id = (env.get("RENDER_SERVICE_ID") or "").strip()
    force_sync = (env.get("STATIC_SYNC_FORCE") or "").strip() == "1"

    if current_service_id and allowed_service_id and current_service_id != allowed_service_id:
        sys.stdout.write(
            "[static-sync] Skipping static sync on non-production Render service (%s != %s).\n"
            % (current_service_id, allowed_service_id)
        )
        return 0

    if not force_sync:
        if not allowed_service_id:
            sys.stderr.write("[static-sync] ERROR: STATIC_SYNC_ALLOWED_SERVICE_ID is not set.\n")
            return 1
        if current_service_id != allowed_service_id:
            sys.stderr.write(
                "[static-sync] ERROR: RENDER_SERVICE_ID is unset or mismatched (expected %s; set STATIC_SYNC_FORCE=1 to override).\n"
                % allowed_service_id
            )
            return 1

    raw_targets = env.get("STATIC_SYNC_TARGETS") or ""
    targets = [item.strip() for item in raw_targets.split(",") if item.strip()]
    if not targets:
        sys.stderr.write("[static-sync] ERROR: STATIC_SYNC_TARGETS is empty.\n")
        return 1

    source_dir = (env.get("STATIC_SYNC_SOURCE_DIR") or DEFAULT_SOURCE_DIR).strip()
    manifest_json = os.path.join(source_dir, "staticfiles.json")
    if not os.path.isdir(source_dir) or not os.path.isfile(manifest_json):
        sys.stderr.write("[static-sync] ERROR: %s is missing or lacks staticfiles.json.\n" % source_dir)
        return 1

    try:
        key_text = decode_b64_text_with_newline(env.get("STATIC_SYNC_SSH_KEY_B64"), "STATIC_SYNC_SSH_KEY_B64")
        known_hosts_text = decode_b64_text_with_newline(
            env.get("STATIC_SYNC_KNOWN_HOSTS_B64"), "STATIC_SYNC_KNOWN_HOSTS_B64"
        )
    except ValueError as exc:
        sys.stderr.write("[static-sync] ERROR: %s\n" % exc)
        return 1

    aligned_count = align_precompressed_mtimes(source_dir)
    manifest_path = write_deploy_manifest(source_dir, env.get("RENDER_GIT_COMMIT") or "", now_fn())
    sys.stdout.write(
        "[static-sync] Prepared manifest %s (aligned %d precompressed timestamps); syncing to %d target(s)...\n"
        % (os.path.basename(manifest_path), aligned_count, len(targets))
    )

    tmp_dir = None
    failures = []
    try:
        tmp_dir, key_path, known_hosts_path = _create_ephemeral_ssh_files(key_text, known_hosts_text)
        with ThreadPoolExecutor(max_workers=len(targets)) as pool:
            future_map = {
                pool.submit(
                    sync_one_target,
                    target,
                    source_dir,
                    key_path,
                    known_hosts_path,
                    exec_runner,
                    sleep_fn,
                ): target
                for target in targets
            }
            for future in as_completed(future_map):
                target, ok, detail = future.result()
                if ok:
                    sys.stdout.write("[static-sync] OK %s (%s)\n" % (target, detail))
                else:
                    sys.stderr.write("[static-sync] FAIL %s (%s)\n" % (target, detail))
                    failures.append((target, detail))
    finally:
        if tmp_dir and os.path.isdir(tmp_dir):
            shutil.rmtree(tmp_dir, ignore_errors=True)

    if failures:
        sys.stderr.write("[static-sync] ERROR: Fail-closed abort (%d/%d target(s) failed).\n" % (len(failures), len(targets)))
        return 1

    sys.stdout.write("[static-sync] All %d target(s) synced successfully.\n" % len(targets))
    return 0


if __name__ == "__main__":
    sys.exit(run_sync())
