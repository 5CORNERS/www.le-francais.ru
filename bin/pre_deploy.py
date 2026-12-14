# -*- coding: utf-8 -*-
"""Fail-closed Render pre-deploy orchestrator: Django migrations + edge static sync."""

import importlib.util
import os
import subprocess
import sys


BIN_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.path.dirname(BIN_DIR)
DEFAULT_MANAGE_PY = os.path.join(BASE_DIR, "manage.py")


def _load_default_sync_fn():
    module_path = os.path.join(BIN_DIR, "sync_static.py")
    spec = importlib.util.spec_from_file_location("le_francais_bin_sync_static", module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.run_sync


def run_pre_deploy(
    environ=None,
    runner=None,
    sync_fn=None,
    python_executable=None,
    manage_py_path=None,
):
    env = os.environ if environ is None else environ
    exec_runner = subprocess.run if runner is None else runner

    if (env.get("IS_PULL_REQUEST") or "").strip().lower() == "true":
        sys.stdout.write("[pre-deploy] Skipping pre-deploy on Render pull-request preview.\n")
        return 0

    allowed_service_id = (env.get("STATIC_SYNC_ALLOWED_SERVICE_ID") or "").strip()
    current_service_id = (env.get("RENDER_SERVICE_ID") or "").strip()
    force_run = (
        (env.get("PRE_DEPLOY_FORCE") or "").strip() == "1"
        or (env.get("STATIC_SYNC_FORCE") or "").strip() == "1"
    )

    if current_service_id and allowed_service_id and current_service_id != allowed_service_id:
        sys.stdout.write(
            "[pre-deploy] Skipping pre-deploy on non-production Render service (%s != %s).\n"
            % (current_service_id, allowed_service_id)
        )
        return 0

    if not force_run:
        if not allowed_service_id:
            sys.stderr.write("[pre-deploy] ERROR: STATIC_SYNC_ALLOWED_SERVICE_ID is not set.\n")
            return 1
        if current_service_id != allowed_service_id:
            sys.stderr.write(
                "[pre-deploy] ERROR: RENDER_SERVICE_ID is unset or mismatched (expected %s; set PRE_DEPLOY_FORCE=1 to override).\n"
                % allowed_service_id
            )
            return 1

    python_exe = python_executable or sys.executable
    manage_py = manage_py_path or DEFAULT_MANAGE_PY
    migrate_cmd = [python_exe, manage_py, "migrate", "--noinput"]
    sys.stdout.write("[pre-deploy] Running Django migrations...\n")
    sys.stdout.flush()

    try:
        proc = exec_runner(migrate_cmd, check=False)
    except Exception as exc:
        sys.stderr.write("[pre-deploy] ERROR: Django migrate raised exception: %s\n" % exc)
        return 1

    if proc is None or proc.returncode != 0:
        rc = -1 if proc is None else proc.returncode
        sys.stderr.write("[pre-deploy] ERROR: Django migrate failed with exit code %d; aborting deploy.\n" % rc)
        return 1

    sys.stdout.write("[pre-deploy] Django migrations complete; running static sync...\n")
    sys.stdout.flush()

    sync_env = env
    if force_run and (env.get("STATIC_SYNC_FORCE") or "").strip() != "1":
        sync_env = dict(env)
        sync_env["STATIC_SYNC_FORCE"] = "1"

    static_sync = _load_default_sync_fn() if sync_fn is None else sync_fn
    return int(static_sync(environ=sync_env))


if __name__ == "__main__":
    sys.exit(run_pre_deploy())
