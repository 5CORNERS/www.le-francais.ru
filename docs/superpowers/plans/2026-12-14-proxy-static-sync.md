# Render-to-Proxy Static Asset Sync & Edge Serving Implementation Plan

> **Public copy.** Addresses, accounts, IDs and private paths are replaced by placeholders in capitals, and security configuration is removed.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Automatically push Django `/app/staticfiles/` during every production Render deploy of `courses-le-francais` and `le-francais` over locked-down SSH (`restricted rsync`) to both `EDGE_PROXY_IP` (`pay-le-francais-proxy`) and `FILES_HOST_IP` (`files-le-francais-online`), and serve `/static/` directly from local SSD (`sendfile` + `gzip_static`) on both Nginx tiers with WhiteNoise header parity and zero-`404` upstream fallback.

**Architecture:** Each Render Docker web service runs a pure-stdlib Python 3.7+ pre-deploy script (`bin/sync_static.py`) via Render's `preDeployCommand`, guarded against PR previews and non-production service IDs and fail-closed on production deploys. The script aligns pre-compressed `.gz`/`.br` timestamps with uncompressed siblings, writes a deterministic `.deploy-manifests/<unix_ts>-<short_sha>.txt` manifest, materializes per-app Ed25519 credentials in RAM-only `/dev/shm`, and pushes additively in parallel via `rsync` to both VPSes where each key is restricted to `/var/www/static/{courses,le-francais}`. Both VPSes run a daily systemd timer (`static-prune.timer`) retaining the union of the latest 10 deploy manifests plus `<24h` files, while Nginx serves `/static/` through root-owned `root` symlink wrappers with `map`-driven `Cache-Control` / `Service-Worker-Allowed` headers and `@contabo_*_static` -> `@render_*_static` fallback.

**Tech Stack:**
- `courses-le-francais`: Python `3.13` local (`.venv\Scripts\python.exe`, `uv`) / Python `3.12` Render Docker (`Dockerfile`), Django `6.1.1`, WhiteNoise `CompressedManifestStaticFilesStorage`, Render service `srv-cu2j245ds78s73dtts20` (`starter`, branch `master`).
- `le-francais`: Python `3.7.16` local (Micromamba `tools\bin\micromamba.exe run -p tools\env`) / Python `3.9.16` Render Heroku-20 runner (`Dockerfile`), Django `1.11.29`, WhiteNoise `CompressedManifestStaticFilesStorage`, Render service `srv-cg4vrp7dvk4n2c1ivpig` (`standard`, branch `render`).
- Edge Proxies: `pay-le-francais-proxy` (`EDGE_PROXY_IP`) and `files-le-francais-online` (`FILES_HOST_IP`), both Ubuntu `26.04` LTS (`resolute`), OpenSSH + rsync, Nginx `1.28` (`http_gzip_static_module`), systemd timers.
- Control Plane & Local Shell: `ssh-mcp`, `render` MCP, Windows PowerShell `5.1` (`curl.exe`, `ssh-keygen.exe`, `ssh.exe`).

**Spec:** `PROJECTS_DIR\le-francais\docs\superpowers\specs\2026-12-14-proxy-static-sync-design.md`

## Global Constraints

- **Python 3.7 Compatibility (`le-francais`):** All Python files in `le-francais` (`bin\sync_static.py`, `ops\proxy_static\prune_static_manifests.py`, `home\test_sync_static.py`, `home\test_prune_static_manifests.py`) MUST use strictly Python `3.7.16`-compatible syntax (no `:=`, no `match/case`, no positional-only `/`, no PEP 585 `list[str]`/`dict[str, str]` built-in generics) and be executed locally exclusively via Micromamba (`$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"; tools\bin\micromamba.exe run -p tools\env python ...`).
- **`courses-le-francais` Test & Dockerfile Invariants:** Run local tests via `& ".\.venv\Scripts\python.exe" manage.py test ...`. Preserve all invariants in `wagtail_tiptap\tests\test_deployment_config.py` (`uv sync --locked`, no `ffmpeg`, `FROM node:26-alpine AS node-builder`).
- **Blueprint Drift Prevention:** Do **not** modify `courses-le-francais\render.yaml` or `le-francais\render.yaml` so Blueprint `RENDER_ID` (`autoSync: true`) never downgrades live `starter` / `basic_256mb` plans.
- **Windows PowerShell & Line-Ending Rules:** All local commands use Windows PowerShell 5.1 syntax (`;`, `$LASTEXITCODE`, `curl.exe`, backslashes `\`). All local repo files use UTF-8 (no BOM) + `CRLF` (`\r\n`); all remote Linux files uploaded via `ssh-mcp:sftp-upload` use UTF-8 (no BOM) + `LF` (`\n`).
- **Git & Secrets Guardrails:** Never stage, commit, or push local files without explicit user instruction (`AGENTS.md` §5.5). Never print, echo, or commit raw private keys or high-entropy secrets.
- **Nginx `reuseport` & Header Rules:** Preserve `listen 443 quic reuseport;` exclusively on `le-francais.online` (`FILES_HOST_IP`) and `chat.le-francais.online` (`EDGE_PROXY_IP`); never add `reuseport` to other server blocks. Always repeat `add_header Alt-Svc 'h3=":443"; ma=86400' always;` inside any `location` block that defines `add_header`.
- **Subagent Model Constraint:** When dispatching subagents in this CLI, always pass `Model: "inherit"` (never `Model: "pro"`).

## Review Focus

1. **Line-wrapped Base64 env vars or decoded Ed25519 key / `known_hosts` missing a trailing `\n`:** OpenSSH `libcrypto` rejects private keys without a trailing newline (`invalid format`). `bin/sync_static.py` must strip whitespace around base64 input and enforce a trailing `\n` on both decoded files. *(Pinned by `test_decodes_wrapped_b64_and_enforces_trailing_newline` in Task 1 Step 1 and Task 2 Step 1.)*
2. **Mismatched `mtime` between `<asset>` and WhiteNoise's pre-compressed `<asset>.gz` causing inconsistent `ETag` / `Last-Modified` under Nginx `gzip_static on;`:** `bin/sync_static.py` must align the `mtime` of every `<file>.gz` and `<file>.br` to its uncompressed `<file>` sibling prior to `rsync -rtz`. *(Pinned by `test_aligns_precompressed_gz_and_br_mtime_with_source_and_writes_manifest` in Task 1 Step 1 and Task 2 Step 1.)*
3. **Path-traversal entries (`../`) in `.deploy-manifests/*.txt` or orphaned `.gz`/`.br` companions surviving garbage collection:** `prune_static_manifests.py` must ignore/reject any manifest entry with `..` or leading `/` and prune unreferenced `.gz`/`.br` files alongside their parent hashed assets once outside the latest 10 manifests and older than 24h. *(Pinned by `test_rejects_traversal_and_prunes_orphaned_gz_companions` in Task 3 Step 1.)*
4. **Empty `/var/www/static/*` window between Nginx cutover and first Render deploy (or Tier-1 miss -> Tier-2 hit):** `/static/*` requests must seamlessly fall back (`EDGE_PROXY_IP` `@contabo_*_static` -> `FILES_HOST_IP` `@render_*_static` -> Render WhiteNoise) with HTTP `200`, while `/static/.deploy-manifests/*` returns HTTP `404` immediately on both tiers without proxying to Render. *(Pinned by live pre-deploy fallback & dot-manifest `404` probes in Task 4 Steps 3 & 5.)*
5. **Misuse of a static-sync key:** each key may only add files inside its own app directory. *(Pinned by the access checks in Task 3.)*

---

### Task 1: `courses-le-francais` Pre-Deploy Static Sync Script, Dockerfile Runtime Tools, & Unit Tests

**Files:**
- Create: `PROJECTS_DIR\courses-le-francais\bin\sync_static.py`
- Create: `PROJECTS_DIR\courses-le-francais\wagtail_tiptap\tests\test_sync_static.py`
- Modify: `PROJECTS_DIR\courses-le-francais\Dockerfile:11-26`
- Modify: `PROJECTS_DIR\courses-le-francais\wagtail_tiptap\tests\test_deployment_config.py:96-108`

**Interfaces:**
- Consumes: Environment variables `IS_PULL_REQUEST`, `RENDER_SERVICE_ID`, `RENDER_GIT_COMMIT`, `STATIC_SYNC_ALLOWED_SERVICE_ID`, `STATIC_SYNC_TARGETS`, `STATIC_SYNC_SSH_KEY_B64`, `STATIC_SYNC_KNOWN_HOSTS_B64`, `STATIC_SYNC_SOURCE_DIR`, `STATIC_SYNC_FORCE`.
- Produces:
  - `bin/sync_static.py` exporting:
    - `decode_b64_text_with_newline(raw_b64, label) -> str`
    - `align_precompressed_mtimes(source_dir) -> int`
    - `write_deploy_manifest(source_dir, commit_sha, now_ts) -> str`
    - `sync_one_target(target, source_dir, key_path, known_hosts_path, runner, sleep_fn, max_attempts=3) -> tuple`
    - `run_sync(environ=None, runner=None, sleep_fn=time.sleep, now_fn=time.time) -> int`
  - CLI entrypoint invoked by Render `preDeployCommand`: `python /app/bin/sync_static.py`.

- [ ] **Step 1: Write failing unit tests in `wagtail_tiptap\tests\test_sync_static.py` and extend `wagtail_tiptap\tests\test_deployment_config.py`**

Create `PROJECTS_DIR\courses-le-francais\wagtail_tiptap\tests\test_sync_static.py` via `write_file`:

```python
import base64
import importlib.util
import os
import subprocess
import tempfile
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase


def _load_sync_static_module():
    module_path = Path(settings.BASE_DIR) / "bin" / "sync_static.py"
    spec = importlib.util.spec_from_file_location("courses_sync_static", str(module_path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _make_fake_staticfiles(root_dir):
    root = Path(root_dir)
    (root / "staticfiles.json").write_text('{"paths": {}}', encoding="utf-8")
    js_dir = root / "js"
    js_dir.mkdir(parents=True, exist_ok=True)
    raw = js_dir / "lecture-bundle.0123456789ab.js"
    gz = js_dir / "lecture-bundle.0123456789ab.js.gz"
    br = js_dir / "lecture-bundle.0123456789ab.js.br"
    raw.write_text("console.log('ok');", encoding="utf-8")
    gz.write_bytes(b"gz-bytes")
    br.write_bytes(b"br-bytes")
    os.utime(str(raw), (1700000000, 1700000000))
    os.utime(str(gz), (1700000500, 1700000500))
    os.utime(str(br), (1700000900, 1700000900))
    return raw, gz, br


def _base_env(source_dir):
    key_b64 = base64.b64encode(b"-----BEGIN OPENSSH PRIVATE KEY-----\nTESTKEY").decode("ascii")
    kh_b64 = base64.b64encode(b"EDGE_PROXY_IP ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITEST").decode("ascii")
    return {
        "IS_PULL_REQUEST": "false",
        "RENDER_SERVICE_ID": "srv-cu2j245ds78s73dtts20",
        "RENDER_GIT_COMMIT": "a7fe2481234567890abcdef",
        "STATIC_SYNC_ALLOWED_SERVICE_ID": "srv-cu2j245ds78s73dtts20",
        "STATIC_SYNC_TARGETS": "static-sync@EDGE_PROXY_IP,static-sync@FILES_HOST_IP",
        "STATIC_SYNC_SSH_KEY_B64": key_b64,
        "STATIC_SYNC_KNOWN_HOSTS_B64": kh_b64,
        "STATIC_SYNC_SOURCE_DIR": str(source_dir),
    }


class SyncStaticScriptTestCase(SimpleTestCase):
    def test_skips_pull_request_preview(self):
        mod = _load_sync_static_module()
        calls = []

        def fake_runner(cmd, **kwargs):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            env = _base_env(tmp)
            env["IS_PULL_REQUEST"] = "true"
            rc = mod.run_sync(environ=env, runner=fake_runner, sleep_fn=lambda _: None)

        self.assertEqual(rc, 0)
        self.assertEqual(calls, [])

    def test_skips_non_production_service_id(self):
        mod = _load_sync_static_module()
        calls = []

        def fake_runner(cmd, **kwargs):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            env = _base_env(tmp)
            env["RENDER_SERVICE_ID"] = "srv-preview-other-123"
            rc = mod.run_sync(environ=env, runner=fake_runner, sleep_fn=lambda _: None)

        self.assertEqual(rc, 0)
        self.assertEqual(calls, [])

    def test_fails_closed_when_service_id_unset_without_force(self):
        mod = _load_sync_static_module()
        with tempfile.TemporaryDirectory() as tmp:
            _make_fake_staticfiles(tmp)
            env = _base_env(tmp)
            env.pop("RENDER_SERVICE_ID")
            rc = mod.run_sync(environ=env, runner=lambda *a, **k: None, sleep_fn=lambda _: None)
        self.assertEqual(rc, 1)

    def test_fails_closed_when_required_env_or_staticfiles_manifest_missing(self):
        mod = _load_sync_static_module()
        with tempfile.TemporaryDirectory() as tmp:
            env = _base_env(tmp)
            # Missing staticfiles.json
            self.assertEqual(mod.run_sync(environ=env, runner=lambda *a, **k: None, sleep_fn=lambda _: None), 1)

            _make_fake_staticfiles(tmp)
            for key in ("STATIC_SYNC_SSH_KEY_B64", "STATIC_SYNC_KNOWN_HOSTS_B64", "STATIC_SYNC_TARGETS"):
                bad_env = dict(env)
                bad_env[key] = ""
                self.assertEqual(
                    mod.run_sync(environ=bad_env, runner=lambda *a, **k: None, sleep_fn=lambda _: None),
                    1,
                    msg=f"Expected fail-closed for missing {key}",
                )

    def test_decodes_wrapped_b64_and_enforces_trailing_newline(self):
        mod = _load_sync_static_module()
        observed_files = {}

        def fake_runner(cmd, **kwargs):
            ssh_idx = cmd.index("-e") + 1
            ssh_cmd = cmd[ssh_idx]
            tokens = ssh_cmd.split()
            key_path = tokens[tokens.index("-i") + 1]
            kh_arg = [t for t in tokens if t.startswith("UserKnownHostsFile=")][0]
            kh_path = kh_arg.split("=", 1)[1]
            observed_files["key"] = Path(key_path).read_text(encoding="utf-8")
            observed_files["kh"] = Path(kh_path).read_text(encoding="utf-8")
            observed_files["tmp_dir"] = str(Path(key_path).parent)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            _make_fake_staticfiles(tmp)
            env = _base_env(tmp)
            raw_key = b"-----BEGIN OPENSSH PRIVATE KEY-----\nNO_TRAILING_NL"
            wrapped = base64.b64encode(raw_key).decode("ascii")
            env["STATIC_SYNC_SSH_KEY_B64"] = "  " + wrapped[:16] + "\r\n" + wrapped[16:] + "\n"
            raw_kh = b"EDGE_PROXY_IP ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITEST"
            kh_wrapped = base64.b64encode(raw_kh).decode("ascii")
            env["STATIC_SYNC_KNOWN_HOSTS_B64"] = kh_wrapped[:12] + "\n" + kh_wrapped[12:]
            rc = mod.run_sync(environ=env, runner=fake_runner, sleep_fn=lambda _: None, now_fn=lambda: 1734160000)

        self.assertEqual(rc, 0)
        self.assertTrue(observed_files["key"].endswith("\n"))
        self.assertTrue(observed_files["kh"].endswith("\n"))
        self.assertFalse(Path(observed_files["tmp_dir"]).exists())

    def test_aligns_precompressed_gz_and_br_mtime_with_source_and_writes_manifest(self):
        mod = _load_sync_static_module()

        def fake_runner(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            raw, gz, br = _make_fake_staticfiles(tmp)
            env = _base_env(tmp)
            rc = mod.run_sync(environ=env, runner=fake_runner, sleep_fn=lambda _: None, now_fn=lambda: 1734160123)

            self.assertEqual(rc, 0)
            self.assertEqual(int(gz.stat().st_mtime), int(raw.stat().st_mtime))
            self.assertEqual(int(br.stat().st_mtime), int(raw.stat().st_mtime))

            manifest = Path(tmp) / ".deploy-manifests" / "1734160123-a7fe24812345.txt"
            self.assertTrue(manifest.is_file())
            lines = manifest.read_text(encoding="utf-8").splitlines()
            self.assertEqual(
                lines,
                [
                    "js/lecture-bundle.0123456789ab.js",
                    "js/lecture-bundle.0123456789ab.js.br",
                    "js/lecture-bundle.0123456789ab.js.gz",
                    "staticfiles.json",
                ],
            )

    def test_cleans_up_ephemeral_keys_on_exception(self):
        mod = _load_sync_static_module()
        captured_dirs = []

        def exploding_runner(cmd, **kwargs):
            ssh_cmd = cmd[cmd.index("-e") + 1]
            tokens = ssh_cmd.split()
            key_path = tokens[tokens.index("-i") + 1]
            captured_dirs.append(Path(key_path).parent)
            raise OSError("ssh binary unavailable")

        with tempfile.TemporaryDirectory() as tmp:
            _make_fake_staticfiles(tmp)
            env = _base_env(tmp)
            rc = mod.run_sync(environ=env, runner=exploding_runner, sleep_fn=lambda _: None)

        self.assertEqual(rc, 1)
        self.assertTrue(len(captured_dirs) >= 1)
        for d in captured_dirs:
            self.assertFalse(d.exists())

    def test_retries_transient_failure_then_succeeds(self):
        mod = _load_sync_static_module()
        attempts = {}
        sleeps = []

        def flaky_runner(cmd, **kwargs):
            target = cmd[-1]
            attempts[target] = attempts.get(target, 0) + 1
            if target.startswith("static-sync@EDGE_PROXY_IP") and attempts[target] == 1:
                return subprocess.CompletedProcess(cmd, 255, "", "Connection timed out")
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            _make_fake_staticfiles(tmp)
            env = _base_env(tmp)
            rc = mod.run_sync(environ=env, runner=flaky_runner, sleep_fn=lambda s: sleeps.append(s))

        self.assertEqual(rc, 0)
        self.assertEqual(attempts["static-sync@EDGE_PROXY_IP:"], 2)
        self.assertEqual(attempts["static-sync@FILES_HOST_IP:"], 1)
        self.assertEqual(sleeps, [5])

    def test_fails_closed_if_one_of_two_targets_fails_all_retries(self):
        mod = _load_sync_static_module()
        attempts = {}

        def partial_fail_runner(cmd, **kwargs):
            target = cmd[-1]
            attempts[target] = attempts.get(target, 0) + 1
            if target.startswith("static-sync@FILES_HOST_IP"):
                return subprocess.CompletedProcess(cmd, 12, "", "rsync error: error in rsync protocol data stream")
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            _make_fake_staticfiles(tmp)
            env = _base_env(tmp)
            rc = mod.run_sync(environ=env, runner=partial_fail_runner, sleep_fn=lambda _: None)

        self.assertEqual(rc, 1)
        self.assertEqual(attempts["static-sync@EDGE_PROXY_IP:"], 1)
        self.assertEqual(attempts["static-sync@FILES_HOST_IP:"], 3)
```

Append the following test method to `DeploymentConfigTestCase` in `PROJECTS_DIR\courses-le-francais\wagtail_tiptap\tests\test_deployment_config.py` via `edit_file`:

```python
    def test_dockerfile_installs_static_sync_tools_and_script_exists(self):
        dockerfile_text = (settings.BASE_DIR / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("rsync", dockerfile_text)
        self.assertIn("openssh-client", dockerfile_text)
        self.assertTrue((settings.BASE_DIR / "bin" / "sync_static.py").is_file())
```

- [ ] **Step 2: Run the tests to verify they fail before implementation**

Run in PowerShell:

```powershell
Push-Location PROJECTS_DIR\courses-le-francais
& ".\.venv\Scripts\python.exe" manage.py test wagtail_tiptap.tests.test_sync_static wagtail_tiptap.tests.test_deployment_config
Pop-Location
```

Expected: FAIL (`FileNotFoundError` for `bin\sync_static.py` and assertion failure for `rsync` / `openssh-client` in `Dockerfile`).

- [ ] **Step 3: Implement `PROJECTS_DIR\courses-le-francais\bin\sync_static.py` and update `Dockerfile`**

Create `PROJECTS_DIR\courses-le-francais\bin\sync_static.py` via `write_file`:

```python
# -*- coding: utf-8 -*-
"""Fail-closed Render pre-deploy static asset sync to Tier-1 & Tier-2 Nginx proxies."""

import base64
import binascii
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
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
        decoded_bytes = base64.b64decode(cleaned.encode("ascii"))
    except (ValueError, binascii.Error) as exc:
        raise ValueError("Invalid base64 payload for %s: %s" % (label, exc))
    text = decoded_bytes.decode("utf-8")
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
        "ssh -i %s -o UserKnownHostsFile=%s -o StrictHostKeyChecking=yes "
        "-o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=10"
    ) % (key_path, known_hosts_path)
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
```

Edit `PROJECTS_DIR\courses-le-francais\Dockerfile` via `edit_file` to install `rsync` and `openssh-client` in Stage 2 right after `FROM python:3.12`:

```dockerfile
# Use official Python image as the base
FROM python:3.12

RUN apt-get update && \
    apt-get install -y --no-install-recommends rsync openssh-client && \
    rm -rf /var/lib/apt/lists/*
```

- [ ] **Step 4: Run tests and verify CRLF / UTF-8 encoding**

Run in PowerShell:

```powershell
Push-Location PROJECTS_DIR\courses-le-francais
& ".\.venv\Scripts\python.exe" manage.py test wagtail_tiptap.tests.test_sync_static wagtail_tiptap.tests.test_deployment_config
$files = @('bin\sync_static.py', 'wagtail_tiptap\tests\test_sync_static.py', 'wagtail_tiptap\tests\test_deployment_config.py', 'Dockerfile')
foreach ($f in $files) {
    $text = [System.IO.File]::ReadAllText((Resolve-Path $f), [System.Text.UTF8Encoding]::new($false))
    if ($text -match "(?<!\r)\n") {
        $text = $text -replace "(?<!\r)\n", "`r`n"
        [System.IO.File]::WriteAllText((Resolve-Path $f), $text, [System.Text.UTF8Encoding]::new($false))
    }
    $bytes = [System.IO.File]::ReadAllBytes((Resolve-Path $f))
    $bom = ($bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF)
    $bareLf = ([regex]::Matches([System.Text.Encoding]::UTF8.GetString($bytes), "(?<!\r)\n")).Count
    "$f : hasBom=$bom bareLf=$bareLf"
}
Pop-Location
```

Expected: All tests in `test_sync_static` and `test_deployment_config` PASS (`OK`), and every modified/created file reports `hasBom=False bareLf=0`.

---

### Task 2: `le-francais` Pre-Deploy Static Sync Script, Heroku-20 Runner Dockerfile Tools, & Python 3.7 Unit Tests

**Files:**
- Create: `PROJECTS_DIR\le-francais\bin\sync_static.py`
- Create: `PROJECTS_DIR\le-francais\home\test_sync_static.py`
- Modify: `PROJECTS_DIR\le-francais\Dockerfile:94-110`

**Interfaces:**
- Consumes: Environment variables `IS_PULL_REQUEST`, `RENDER_SERVICE_ID`, `RENDER_GIT_COMMIT`, `STATIC_SYNC_ALLOWED_SERVICE_ID`, `STATIC_SYNC_TARGETS`, `STATIC_SYNC_SSH_KEY_B64`, `STATIC_SYNC_KNOWN_HOSTS_B64`, `STATIC_SYNC_SOURCE_DIR`, `STATIC_SYNC_FORCE`.
- Produces:
  - `bin/sync_static.py` exporting `decode_b64_text_with_newline`, `align_precompressed_mtimes`, `write_deploy_manifest`, `sync_one_target`, `run_sync` (100% Python `3.7.16` compatible).
  - CLI entrypoint invoked by Render `preDeployCommand`: `/app/.heroku/python/bin/python3 /app/bin/sync_static.py`.

- [ ] **Step 1: Write failing unit tests in `PROJECTS_DIR\le-francais\home\test_sync_static.py`**

Create `PROJECTS_DIR\le-francais\home\test_sync_static.py` via `write_file`:

```python
# -*- coding: utf-8 -*-
import base64
import importlib.util
import os
import subprocess
import tempfile
import unittest


BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_sync_static_module():
    module_path = os.path.join(BASE_DIR, "bin", "sync_static.py")
    spec = importlib.util.spec_from_file_location("le_francais_sync_static", module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _make_fake_staticfiles(root_dir):
    with open(os.path.join(root_dir, "staticfiles.json"), "wb") as handle:
        handle.write(b'{"paths": {}}')
    js_dir = os.path.join(root_dir, "conjugation", "js")
    os.makedirs(js_dir)
    raw = os.path.join(js_dir, "conjugation-sw.js")
    gz = raw + ".gz"
    br = raw + ".br"
    with open(raw, "wb") as handle:
        handle.write(b"self.addEventListener('fetch', function() {});")
    with open(gz, "wb") as handle:
        handle.write(b"gz-bytes")
    with open(br, "wb") as handle:
        handle.write(b"br-bytes")
    os.utime(raw, (1700000000, 1700000000))
    os.utime(gz, (1700000400, 1700000400))
    os.utime(br, (1700000800, 1700000800))
    return raw, gz, br


def _base_env(source_dir):
    key_b64 = base64.b64encode(b"-----BEGIN OPENSSH PRIVATE KEY-----\nTESTKEY").decode("ascii")
    kh_b64 = base64.b64encode(b"FILES_HOST_IP ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITEST").decode("ascii")
    return {
        "IS_PULL_REQUEST": "false",
        "RENDER_SERVICE_ID": "srv-cg4vrp7dvk4n2c1ivpig",
        "RENDER_GIT_COMMIT": "3e7a3a2b9988776655443322",
        "STATIC_SYNC_ALLOWED_SERVICE_ID": "srv-cg4vrp7dvk4n2c1ivpig",
        "STATIC_SYNC_TARGETS": "static-sync@EDGE_PROXY_IP,static-sync@FILES_HOST_IP",
        "STATIC_SYNC_SSH_KEY_B64": key_b64,
        "STATIC_SYNC_KNOWN_HOSTS_B64": kh_b64,
        "STATIC_SYNC_SOURCE_DIR": source_dir,
    }


class LeFrancaisSyncStaticTests(unittest.TestCase):
    def test_skips_pull_request_preview(self):
        mod = _load_sync_static_module()
        calls = []

        def fake_runner(cmd, **kwargs):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            env = _base_env(tmp)
            env["IS_PULL_REQUEST"] = "true"
            rc = mod.run_sync(environ=env, runner=fake_runner, sleep_fn=lambda _: None)

        self.assertEqual(rc, 0)
        self.assertEqual(calls, [])

    def test_skips_non_production_service_id(self):
        mod = _load_sync_static_module()
        calls = []

        def fake_runner(cmd, **kwargs):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            env = _base_env(tmp)
            env["RENDER_SERVICE_ID"] = "srv-cj2gs318g3n1jkilouhg"
            rc = mod.run_sync(environ=env, runner=fake_runner, sleep_fn=lambda _: None)

        self.assertEqual(rc, 0)
        self.assertEqual(calls, [])

    def test_fails_closed_when_service_id_unset_without_force(self):
        mod = _load_sync_static_module()
        with tempfile.TemporaryDirectory() as tmp:
            _make_fake_staticfiles(tmp)
            env = _base_env(tmp)
            env.pop("RENDER_SERVICE_ID")
            rc = mod.run_sync(environ=env, runner=lambda *a, **k: None, sleep_fn=lambda _: None)
        self.assertEqual(rc, 1)

    def test_fails_closed_when_required_env_or_staticfiles_manifest_missing(self):
        mod = _load_sync_static_module()
        with tempfile.TemporaryDirectory() as tmp:
            env = _base_env(tmp)
            self.assertEqual(mod.run_sync(environ=env, runner=lambda *a, **k: None, sleep_fn=lambda _: None), 1)

            _make_fake_staticfiles(tmp)
            for key in ("STATIC_SYNC_SSH_KEY_B64", "STATIC_SYNC_KNOWN_HOSTS_B64", "STATIC_SYNC_TARGETS"):
                bad_env = dict(env)
                bad_env[key] = ""
                self.assertEqual(mod.run_sync(environ=bad_env, runner=lambda *a, **k: None, sleep_fn=lambda _: None), 1)

    def test_decodes_wrapped_b64_and_enforces_trailing_newline(self):
        mod = _load_sync_static_module()
        observed = {}

        def fake_runner(cmd, **kwargs):
            ssh_cmd = cmd[cmd.index("-e") + 1]
            tokens = ssh_cmd.split()
            key_path = tokens[tokens.index("-i") + 1]
            kh_arg = [t for t in tokens if t.startswith("UserKnownHostsFile=")][0]
            kh_path = kh_arg.split("=", 1)[1]
            with open(key_path, "r", encoding="utf-8") as handle:
                observed["key"] = handle.read()
            with open(kh_path, "r", encoding="utf-8") as handle:
                observed["kh"] = handle.read()
            observed["tmp_dir"] = os.path.dirname(key_path)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            _make_fake_staticfiles(tmp)
            env = _base_env(tmp)
            raw_key = b"-----BEGIN OPENSSH PRIVATE KEY-----\nNO_TRAILING_NL"
            wrapped = base64.b64encode(raw_key).decode("ascii")
            env["STATIC_SYNC_SSH_KEY_B64"] = " " + wrapped[:14] + "\r\n" + wrapped[14:]
            raw_kh = b"FILES_HOST_IP ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITEST"
            kh_wrapped = base64.b64encode(raw_kh).decode("ascii")
            env["STATIC_SYNC_KNOWN_HOSTS_B64"] = kh_wrapped[:10] + "\n" + kh_wrapped[10:]
            rc = mod.run_sync(environ=env, runner=fake_runner, sleep_fn=lambda _: None, now_fn=lambda: 1734160200)

        self.assertEqual(rc, 0)
        self.assertTrue(observed["key"].endswith("\n"))
        self.assertTrue(observed["kh"].endswith("\n"))
        self.assertFalse(os.path.exists(observed["tmp_dir"]))

    def test_aligns_precompressed_gz_and_br_mtime_with_source_and_writes_manifest(self):
        mod = _load_sync_static_module()

        def fake_runner(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            raw, gz, br = _make_fake_staticfiles(tmp)
            env = _base_env(tmp)
            rc = mod.run_sync(environ=env, runner=fake_runner, sleep_fn=lambda _: None, now_fn=lambda: 1734160250)

            self.assertEqual(rc, 0)
            self.assertEqual(int(os.stat(gz).st_mtime), int(os.stat(raw).st_mtime))
            self.assertEqual(int(os.stat(br).st_mtime), int(os.stat(raw).st_mtime))

            manifest = os.path.join(tmp, ".deploy-manifests", "1734160250-3e7a3a2b9988.txt")
            self.assertTrue(os.path.isfile(manifest))
            with open(manifest, "r", encoding="utf-8") as handle:
                lines = handle.read().splitlines()
            self.assertEqual(
                lines,
                [
                    "conjugation/js/conjugation-sw.js",
                    "conjugation/js/conjugation-sw.js.br",
                    "conjugation/js/conjugation-sw.js.gz",
                    "staticfiles.json",
                ],
            )

    def test_cleans_up_ephemeral_keys_on_exception(self):
        mod = _load_sync_static_module()
        captured_dirs = []

        def exploding_runner(cmd, **kwargs):
            ssh_cmd = cmd[cmd.index("-e") + 1]
            tokens = ssh_cmd.split()
            key_path = tokens[tokens.index("-i") + 1]
            captured_dirs.append(os.path.dirname(key_path))
            raise OSError("ssh missing")

        with tempfile.TemporaryDirectory() as tmp:
            _make_fake_staticfiles(tmp)
            env = _base_env(tmp)
            rc = mod.run_sync(environ=env, runner=exploding_runner, sleep_fn=lambda _: None)

        self.assertEqual(rc, 1)
        self.assertTrue(len(captured_dirs) >= 1)
        for path in captured_dirs:
            self.assertFalse(os.path.exists(path))

    def test_retries_transient_failure_then_succeeds(self):
        mod = _load_sync_static_module()
        attempts = {}
        sleeps = []

        def flaky_runner(cmd, **kwargs):
            target = cmd[-1]
            attempts[target] = attempts.get(target, 0) + 1
            if target.startswith("static-sync@EDGE_PROXY_IP") and attempts[target] == 1:
                return subprocess.CompletedProcess(cmd, 255, "", "Temporary network error")
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            _make_fake_staticfiles(tmp)
            env = _base_env(tmp)
            rc = mod.run_sync(environ=env, runner=flaky_runner, sleep_fn=lambda s: sleeps.append(s))

        self.assertEqual(rc, 0)
        self.assertEqual(attempts["static-sync@EDGE_PROXY_IP:"], 2)
        self.assertEqual(attempts["static-sync@FILES_HOST_IP:"], 1)
        self.assertEqual(sleeps, [5])

    def test_fails_closed_if_one_of_two_targets_fails_all_retries(self):
        mod = _load_sync_static_module()
        attempts = {}

        def partial_fail_runner(cmd, **kwargs):
            target = cmd[-1]
            attempts[target] = attempts.get(target, 0) + 1
            if target.startswith("static-sync@FILES_HOST_IP"):
                return subprocess.CompletedProcess(cmd, 255, "", "Permission denied (publickey)")
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            _make_fake_staticfiles(tmp)
            env = _base_env(tmp)
            rc = mod.run_sync(environ=env, runner=partial_fail_runner, sleep_fn=lambda _: None)

        self.assertEqual(rc, 1)
        self.assertEqual(attempts["static-sync@EDGE_PROXY_IP:"], 1)
        self.assertEqual(attempts["static-sync@FILES_HOST_IP:"], 3)

    def test_dockerfile_runner_stage_installs_rsync_and_ssh_before_nonroot_user(self):
        with open(os.path.join(BASE_DIR, "Dockerfile"), "r", encoding="utf-8") as handle:
            text = handle.read()
        runner_idx = text.index("AS runner")
        runner_section = text[runner_idx:]
        apt_idx = runner_section.index("openssh-client")
        rsync_idx = runner_section.index("rsync")
        user_root_idx = runner_section.index("USER root")
        user_1000_idx = runner_section.index("USER 1000:1000")
        self.assertTrue(user_root_idx < rsync_idx < user_1000_idx)
        self.assertTrue(user_root_idx < apt_idx < user_1000_idx)
        self.assertTrue(os.path.isfile(os.path.join(BASE_DIR, "bin", "sync_static.py")))


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run the unit tests via Micromamba Python 3.7 to verify they fail**

Run in PowerShell:

```powershell
Push-Location PROJECTS_DIR\le-francais
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
tools\bin\micromamba.exe run -p tools\env python -m unittest home.test_sync_static -v
Pop-Location
```

Expected: FAIL (`FileNotFoundError` for `bin\sync_static.py` and `ValueError: substring not found` for `openssh-client` in `Dockerfile`).

- [ ] **Step 3: Implement `PROJECTS_DIR\le-francais\bin\sync_static.py` and update `Dockerfile` Stage 2 (`runner`)**

Create `PROJECTS_DIR\le-francais\bin\sync_static.py` via `write_file`:

```python
# -*- coding: utf-8 -*-
"""Fail-closed Render pre-deploy static asset sync to Tier-1 & Tier-2 Nginx proxies."""

import base64
import binascii
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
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
        decoded_bytes = base64.b64decode(cleaned.encode("ascii"))
    except (ValueError, binascii.Error) as exc:
        raise ValueError("Invalid base64 payload for %s: %s" % (label, exc))
    text = decoded_bytes.decode("utf-8")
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
        "ssh -i %s -o UserKnownHostsFile=%s -o StrictHostKeyChecking=yes "
        "-o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=10"
    ) % (key_path, known_hosts_path)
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
```

Edit `PROJECTS_DIR\le-francais\Dockerfile` via `edit_file` inside Stage 2 (`runner`):

```dockerfile
# For running the app, we use a clean base image and also one without Ubuntu development packages
# https://devcenter.heroku.com/articles/heroku-20-stack#heroku-20-docker-image
FROM ghcr.io/renderinc/heroku-app-runner:${HEROKU_STACK} AS runner

USER root
RUN apt-get update && \
    apt-get install -y --no-install-recommends rsync openssh-client && \
    rm -rf /var/lib/apt/lists/*
```

- [ ] **Step 4: Run Python 3.7 tests via Micromamba and verify CRLF / UTF-8 encoding**

Run in PowerShell:

```powershell
Push-Location PROJECTS_DIR\le-francais
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
tools\bin\micromamba.exe run -p tools\env python -m unittest home.test_sync_static -v
$files = @('bin\sync_static.py', 'home\test_sync_static.py', 'Dockerfile')
foreach ($f in $files) {
    $text = [System.IO.File]::ReadAllText((Resolve-Path $f), [System.Text.UTF8Encoding]::new($false))
    if ($text -match "(?<!\r)\n") {
        $text = $text -replace "(?<!\r)\n", "`r`n"
        [System.IO.File]::WriteAllText((Resolve-Path $f), $text, [System.Text.UTF8Encoding]::new($false))
    }
    $bytes = [System.IO.File]::ReadAllBytes((Resolve-Path $f))
    $bom = ($bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF)
    $bareLf = ([regex]::Matches([System.Text.Encoding]::UTF8.GetString($bytes), "(?<!\r)\n")).Count
    "$f : hasBom=$bom bareLf=$bareLf"
}
Pop-Location
```

Expected: All 10 tests in `home.test_sync_static` PASS on Python `3.7.16` (`OK`), and every file reports `hasBom=False bareLf=0`.

---

### Task 3: Manifest Pruner TDD + VPS Storage, `static-sync` Account, Key Isolation, & Daily Prune Timer on `FILES_HOST_IP` and `EDGE_PROXY_IP`

**Files (Local in `le-francais`, UTF-8 no-BOM CRLF):**
- Create: `PROJECTS_DIR\le-francais\ops\proxy_static\prune_static_manifests.py`
- Create: `PROJECTS_DIR\le-francais\home\test_prune_static_manifests.py`

**Files (Remote on BOTH `files-le-francais-online` `FILES_HOST_IP` and `pay-le-francais-proxy` `EDGE_PROXY_IP`, UTF-8 no-BOM LF):**
- Create: `/usr/local/sbin/prune-static-manifests.py` (`root:root`, `0755`)
- Create: `/etc/systemd/system/static-prune.service` (`root:root`, `0644`)
- Create: `/etc/systemd/system/static-prune.timer` (`root:root`, `0644`)

**Interfaces:**
- Consumes: `ssh-mcp` admin access to `files-le-francais-online` (`FILES_HOST_IP`) and `pay-le-francais-proxy` (`EDGE_PROXY_IP`); `.deploy-manifests/<unix_ts>-<short_sha>.txt` format produced by Tasks 1 & 2.
- Produces:
  - `ops/proxy_static/prune_static_manifests.py` exporting `prune_app_dir(app_dir, keep_manifests=10, grace_seconds=86400, now_fn=time.time) -> dict` returning `{"kept_manifests": int, "deleted_files": int, "deleted_manifests": int}`.
  - Ephemeral local deploy keypairs at `$env:TEMP\static-sync-keys\courses_ed25519` and `$env:TEMP\static-sync-keys\le_francais_ed25519` (consumed by Task 5 and wiped immediately after Render env var upload).
  - Locked-down `static-sync` SSH receiver on both VPSes with `/var/www/static/{courses,le-francais}` (`static-sync:www-data`, `0755`) and root-owned symlink wrappers `/var/www/static/{courses,le-francais}-root/static` (consumed by Task 4).

- [ ] **Step 1: Write failing unit tests in `PROJECTS_DIR\le-francais\home\test_prune_static_manifests.py`**

Create `PROJECTS_DIR\le-francais\home\test_prune_static_manifests.py` via `write_file`:

```python
# -*- coding: utf-8 -*-
import importlib.util
import os
import tempfile
import unittest


BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_pruner_module():
    module_path = os.path.join(BASE_DIR, "ops", "proxy_static", "prune_static_manifests.py")
    spec = importlib.util.spec_from_file_location("prune_static_manifests", module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_file(path, content, mtime):
    parent = os.path.dirname(path)
    if not os.path.isdir(parent):
        os.makedirs(parent)
    with open(path, "wb") as handle:
        handle.write(content)
    os.utime(path, (mtime, mtime))


class PruneStaticManifestsTests(unittest.TestCase):
    def test_bootstrap_with_ten_or_fewer_manifests_deletes_nothing(self):
        mod = _load_pruner_module()
        now_ts = 1734200000
        old_ts = now_ts - 86400 * 30

        with tempfile.TemporaryDirectory() as tmp:
            orphan = os.path.join(tmp, "js", "orphan.aaaaaaaaaaaa.js")
            _write_file(orphan, b"old", old_ts)
            for idx in range(10):
                mpath = os.path.join(tmp, ".deploy-manifests", "%d-commit%02d.txt" % (1734100000 + idx, idx))
                _write_file(mpath, b"staticfiles.json\n", old_ts)

            summary = mod.prune_app_dir(tmp, keep_manifests=10, grace_seconds=86400, now_fn=lambda: now_ts)
            self.assertEqual(summary["deleted_files"], 0)
            self.assertEqual(summary["deleted_manifests"], 0)
            self.assertTrue(os.path.isfile(orphan))

    def test_retains_union_of_latest_ten_manifests_plus_grace_window_and_prunes_old_orphans(self):
        mod = _load_pruner_module()
        now_ts = 1734200000
        old_ts = now_ts - 86400 * 10
        fresh_ts = now_ts - 3600

        with tempfile.TemporaryDirectory() as tmp:
            # Active unchanged font referenced in oldest retained manifest (index 9)
            font = os.path.join(tmp, "fonts", "fa.111111111111.woff2")
            # Orphan from deploy #0 (manifest #11, dropped)
            old_bundle = os.path.join(tmp, "js", "old", "app.000000000000.js")
            # Fresh file not yet in any manifest (within 24h grace window)
            fresh_file = os.path.join(tmp, "js", "inflight.999999999999.js")
            _write_file(font, b"font", old_ts)
            _write_file(old_bundle, b"old-js", old_ts)
            _write_file(fresh_file, b"fresh-js", fresh_ts)

            # 12 manifests total: 0 and 1 should be dropped, 2..11 kept
            for idx in range(12):
                mpath = os.path.join(tmp, ".deploy-manifests", "%d-sha%02d.txt" % (1734100000 + idx, idx))
                if idx == 0:
                    body = b"js/old/app.000000000000.js\n"
                elif idx == 2:
                    body = b"fonts/fa.111111111111.woff2\n"
                else:
                    body = b"staticfiles.json\n"
                _write_file(mpath, body, old_ts)

            summary = mod.prune_app_dir(tmp, keep_manifests=10, grace_seconds=86400, now_fn=lambda: now_ts)
            self.assertEqual(summary["kept_manifests"], 10)
            self.assertEqual(summary["deleted_manifests"], 2)
            self.assertEqual(summary["deleted_files"], 1)
            self.assertTrue(os.path.isfile(font))
            self.assertTrue(os.path.isfile(fresh_file))
            self.assertFalse(os.path.exists(old_bundle))
            self.assertFalse(os.path.exists(os.path.join(tmp, "js", "old")))

    def test_rejects_traversal_and_prunes_orphaned_gz_companions(self):
        mod = _load_pruner_module()
        now_ts = 1734200000
        old_ts = now_ts - 86400 * 10

        with tempfile.TemporaryDirectory() as outer:
            app_dir = os.path.join(outer, "courses")
            outside_secret = os.path.join(outer, "outside.txt")
            _write_file(outside_secret, b"do-not-touch", old_ts)

            old_js = os.path.join(app_dir, "bundle.aaaaaaaaaaaa.js")
            old_gz = os.path.join(app_dir, "bundle.aaaaaaaaaaaa.js.gz")
            old_br = os.path.join(app_dir, "bundle.aaaaaaaaaaaa.js.br")
            kept_js = os.path.join(app_dir, "bundle.bbbbbbbbbbbb.js")
            kept_gz = os.path.join(app_dir, "bundle.bbbbbbbbbbbb.js.gz")
            for p in (old_js, old_gz, old_br, kept_js, kept_gz):
                _write_file(p, b"data", old_ts)

            for idx in range(11):
                mpath = os.path.join(app_dir, ".deploy-manifests", "%d-sha%02d.txt" % (1734100000 + idx, idx))
                if idx == 0:
                    body = b"bundle.aaaaaaaaaaaa.js\nbundle.aaaaaaaaaaaa.js.gz\nbundle.aaaaaaaaaaaa.js.br\n"
                else:
                    body = (
                        b"../outside.txt\n"
                        b"/etc/passwd\n"
                        b"bundle.bbbbbbbbbbbb.js\n"
                        b"bundle.bbbbbbbbbbbb.js.gz\n"
                    )
                _write_file(mpath, body, old_ts)

            summary = mod.prune_app_dir(app_dir, keep_manifests=10, grace_seconds=86400, now_fn=lambda: now_ts)
            self.assertEqual(summary["deleted_manifests"], 1)
            self.assertEqual(summary["deleted_files"], 3)
            self.assertTrue(os.path.isfile(outside_secret))
            self.assertTrue(os.path.isfile(kept_js))
            self.assertTrue(os.path.isfile(kept_gz))
            self.assertFalse(os.path.exists(old_js))
            self.assertFalse(os.path.exists(old_gz))
            self.assertFalse(os.path.exists(old_br))


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run the pruner unit tests to verify they fail**

Run in PowerShell:

```powershell
Push-Location PROJECTS_DIR\le-francais
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
tools\bin\micromamba.exe run -p tools\env python -m unittest home.test_prune_static_manifests -v
Pop-Location
```

Expected: FAIL (`FileNotFoundError` for `ops\proxy_static\prune_static_manifests.py`).

- [ ] **Step 3: Implement `PROJECTS_DIR\le-francais\ops\proxy_static\prune_static_manifests.py`**

Create `PROJECTS_DIR\le-francais\ops\proxy_static\prune_static_manifests.py` via `write_file`:

```python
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
        (name for name in os.listdir(manifest_dir) if name.endswith(".txt")),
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
```

- [ ] **Step 4: Run the pruner unit tests via Micromamba Python 3.7 and verify CRLF / UTF-8 encoding**

Run in PowerShell:

```powershell
Push-Location PROJECTS_DIR\le-francais
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
tools\bin\micromamba.exe run -p tools\env python -m unittest home.test_prune_static_manifests -v
$files = @('ops\proxy_static\prune_static_manifests.py', 'home\test_prune_static_manifests.py')
foreach ($f in $files) {
    $text = [System.IO.File]::ReadAllText((Resolve-Path $f), [System.Text.UTF8Encoding]::new($false))
    if ($text -match "(?<!\r)\n") {
        $text = $text -replace "(?<!\r)\n", "`r`n"
        [System.IO.File]::WriteAllText((Resolve-Path $f), $text, [System.Text.UTF8Encoding]::new($false))
    }
    $bytes = [System.IO.File]::ReadAllBytes((Resolve-Path $f))
    $bom = ($bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF)
    $bareLf = ([regex]::Matches([System.Text.Encoding]::UTF8.GetString($bytes), "(?<!\r)\n")).Count
    "$f : hasBom=$bom bareLf=$bareLf"
}
Pop-Location
```

Expected: All 3 tests in `home.test_prune_static_manifests` PASS on Python `3.7.16` (`OK`), and both files report `hasBom=False bareLf=0`.

- [ ] **Steps 5-6: Provision the sync account, per-app keys and prune timer on both servers, and check the access limits**

*(Removed from the public copy: account, key and SSH configuration.)*

---

### Task 4: Two-Tier Nginx Static Serving, Header Parity Maps, & Pre-Deploy Zero-`404` Fallback Cutover

**Files (Remote on `files-le-francais-online` `FILES_HOST_IP`, UTF-8 no-BOM LF):**
- Create: `/etc/nginx/conf.d/static-maps.conf`
- Modify (after `.bak` backup): `/etc/nginx/sites-available/courses.le-francais.online.conf`
- Modify (after `.bak` backup): `/etc/nginx/sites-available/le-francais.online.conf`

**Files (Remote on `pay-le-francais-proxy` `EDGE_PROXY_IP`, UTF-8 no-BOM LF):**
- Create: `/etc/nginx/conf.d/static-maps.conf`
- Modify (after `.bak` backup): `/etc/nginx/sites-available/courses.le-francais.online.conf`
- Modify (after `.bak` backup): `/etc/nginx/sites-available/le-francais.online.conf`

**Interfaces:**
- Consumes: `/var/www/static/courses-root/static` and `/var/www/static/le-francais-root/static` wrappers from Task 3; existing upstreams (`render_courses`, `render_main` on `FILES_HOST_IP`; `contabo_courses_https`, `contabo_www_https` on `EDGE_PROXY_IP`).
- Produces: Active Nginx static serving on both tiers with `X-Static-Source: edge-1` / `edge-2`, `gzip_static on;`, `$static_cache_control`, `$sw_allowed_header`, HTTP `404` on `/static/.deploy-manifests/`, and seamless `@contabo_*_static` -> `@render_*_static` fallback.

- [ ] **Step 1: Backup existing Nginx vhosts on both VPSes**

Run via `ssh-mcp:privileged-command` on **BOTH** `files-le-francais-online` (`FILES_HOST_IP`) and `pay-le-francais-proxy` (`EDGE_PROXY_IP`):

```bash
TS=$(date -u +%Y%m%d%H%M%S)
cp -a /etc/nginx/sites-available/courses.le-francais.online.conf "/etc/nginx/sites-available/courses.le-francais.online.conf.bak.${TS}"
cp -a /etc/nginx/sites-available/le-francais.online.conf "/etc/nginx/sites-available/le-francais.online.conf.bak.${TS}"
ls -la /etc/nginx/sites-available/*.bak.*
```

- [ ] **Step 2: Deploy `/etc/nginx/conf.d/static-maps.conf` and updated vhosts on Tier 2 (`files-le-francais-online`, `FILES_HOST_IP`)**

Upload `/etc/nginx/conf.d/static-maps.conf` to `files-le-francais-online` (`LF` `\n`):

```nginx
map $uri $static_cache_control {
    ~*\.[0-9a-f]{12}\.[a-z0-9]+$  "public, max-age=31536000, immutable";
    default                       "public, max-age=300";
}

map $uri $sw_allowed_header {
    ~*\.js$  "/";
    default  "";
}
```

Upload `/etc/nginx/sites-available/courses.le-francais.online.conf` to `files-le-francais-online` (`LF` `\n`):

```nginx
server {
    listen 80;
    listen [::]:80;
    server_name courses.le-francais.online;

    location ^~ /.well-known/acme-challenge/ {
        root /var/www/acme;
        default_type "text/plain";
    }

    location / {
        return 301 https://courses.le-francais.online$request_uri;
    }
}

server {
    listen 443 ssl;
    listen [::]:443 ssl;
    listen 443 quic;
    listen [::]:443 quic;
    http2 on;
    server_name courses.le-francais.online;

    ssl_certificate /etc/letsencrypt/live/courses.le-francais.online/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/courses.le-francais.online/privkey.pem;

    add_header Alt-Svc 'h3=":443"; ma=86400' always;

    location ^~ /static/.deploy-manifests/ {
        return 404;
    }

    location ^~ /static/ {
        root /var/www/static/courses-root;
        gzip_static on;
        try_files $uri @render_courses_static;
        add_header Cache-Control $static_cache_control always;
        add_header Alt-Svc 'h3=":443"; ma=86400' always;
        add_header X-Static-Source "edge-2" always;
    }

    location @render_courses_static {
        proxy_pass https://render_courses;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host courses-le-francais.onrender.com;
        proxy_ssl_server_name on;
        proxy_ssl_name courses-le-francais.onrender.com;
        proxy_ssl_protocols TLSv1.2 TLSv1.3;

        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;

        proxy_cache RENDER_CACHE;
        proxy_cache_key "$scheme://$host$request_uri";
        proxy_cache_use_stale error timeout http_500 http_502 http_503 http_504;
        add_header X-Proxy-Cache $upstream_cache_status always;
        add_header Alt-Svc 'h3=":443"; ma=86400' always;

        proxy_buffer_size 128k;
        proxy_buffers 4 256k;
        proxy_busy_buffers_size 256k;
    }

    location ^~ /flashcards/ {
        proxy_pass https://render_courses;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host courses-le-francais.onrender.com;
        proxy_ssl_server_name on;
        proxy_ssl_name courses-le-francais.onrender.com;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location / {
        limit_req zone=ddos_limit burst=150 nodelay;
        limit_req_status 429;

        proxy_pass https://render_courses;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host courses-le-francais.onrender.com;
        proxy_ssl_server_name on;
        proxy_ssl_name courses-le-francais.onrender.com;
        proxy_ssl_protocols TLSv1.2 TLSv1.3;

        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;

        set $skip_cache 1;
        if ($request_uri ~* "^/(static|media)/") {
            set $skip_cache 0;
        }
        proxy_cache_bypass $skip_cache;
        proxy_no_cache $skip_cache;
        proxy_cache RENDER_CACHE;
        proxy_cache_key "$scheme://$host$request_uri";
        proxy_cache_use_stale error timeout http_500 http_502 http_503 http_504;
        add_header X-Proxy-Cache $upstream_cache_status always;
        add_header Alt-Svc 'h3=":443"; ma=86400' always;

        proxy_buffer_size 128k;
        proxy_buffers 4 256k;
        proxy_busy_buffers_size 256k;
    }
}
```

Upload `/etc/nginx/sites-available/le-francais.online.conf` to `files-le-francais-online` (`LF` `\n`):

```nginx
server {
    listen 80;
    listen [::]:80;
    server_name le-francais.online www.le-francais.online;

    location ^~ /.well-known/acme-challenge/ {
        root /var/www/acme;
        default_type "text/plain";
    }

    location / {
        return 301 https://www.le-francais.online$request_uri;
    }
}

server {
    listen 443 ssl;
    listen [::]:443 ssl;
    listen 443 quic reuseport;
    listen [::]:443 quic reuseport;
    http2 on;
    server_name le-francais.online;

    ssl_certificate /etc/letsencrypt/live/le-francais.online/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/le-francais.online/privkey.pem;

    add_header Strict-Transport-Security "max-age=31536000" always;
    add_header Alt-Svc 'h3=":443"; ma=86400' always;

    return 301 https://www.le-francais.online$request_uri;
}

server {
    listen 443 ssl;
    listen [::]:443 ssl;
    listen 443 quic;
    listen [::]:443 quic;
    http2 on;
    server_name www.le-francais.online;

    ssl_certificate /etc/letsencrypt/live/le-francais.online/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/le-francais.online/privkey.pem;

    add_header Alt-Svc 'h3=":443"; ma=86400' always;

    location ^~ /static/.deploy-manifests/ {
        return 404;
    }

    location ^~ /static/ {
        root /var/www/static/le-francais-root;
        gzip_static on;
        try_files $uri @render_main_static;
        add_header Cache-Control $static_cache_control always;
        add_header Service-Worker-Allowed $sw_allowed_header always;
        add_header Alt-Svc 'h3=":443"; ma=86400' always;
        add_header X-Static-Source "edge-2" always;
    }

    location @render_main_static {
        proxy_pass https://render_main;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host hidden-refuge-27954.onrender.com;
        proxy_ssl_server_name on;
        proxy_ssl_name hidden-refuge-27954.onrender.com;
        proxy_ssl_protocols TLSv1.2 TLSv1.3;

        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;

        proxy_cache RENDER_CACHE;
        proxy_cache_key "$scheme://$host$request_uri";
        proxy_cache_use_stale error timeout http_500 http_502 http_503 http_504;
        add_header X-Proxy-Cache $upstream_cache_status always;
        add_header Alt-Svc 'h3=":443"; ma=86400' always;

        proxy_buffer_size 128k;
        proxy_buffers 4 256k;
        proxy_busy_buffers_size 256k;
    }

    # Unauthenticated & server-to-server pass-through routes (exempt from ddos_limit)
    location = /ads.txt {
        proxy_pass https://render_main;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host hidden-refuge-27954.onrender.com;
        proxy_ssl_server_name on;
        proxy_ssl_name hidden-refuge-27954.onrender.com;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location = /robots.txt {
        proxy_pass https://render_main;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host hidden-refuge-27954.onrender.com;
        proxy_ssl_server_name on;
        proxy_ssl_name hidden-refuge-27954.onrender.com;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location = /api/listen/ {
        proxy_pass https://render_main;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host hidden-refuge-27954.onrender.com;
        proxy_ssl_server_name on;
        proxy_ssl_name hidden-refuge-27954.onrender.com;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location = /api/check_listen/ {
        proxy_pass https://render_main;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host hidden-refuge-27954.onrender.com;
        proxy_ssl_server_name on;
        proxy_ssl_name hidden-refuge-27954.onrender.com;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location ^~ /api/auth/ {
        proxy_pass https://render_main;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host hidden-refuge-27954.onrender.com;
        proxy_ssl_server_name on;
        proxy_ssl_name hidden-refuge-27954.onrender.com;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location ^~ /dictionary/api/ {
        proxy_pass https://render_main;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host hidden-refuge-27954.onrender.com;
        proxy_ssl_server_name on;
        proxy_ssl_name hidden-refuge-27954.onrender.com;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location ^~ /dictionary/verbs/ {
        proxy_pass https://render_main;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host hidden-refuge-27954.onrender.com;
        proxy_ssl_server_name on;
        proxy_ssl_name hidden-refuge-27954.onrender.com;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location / {
        limit_req zone=ddos_limit burst=150 nodelay;
        limit_req_status 429;

        proxy_pass https://render_main;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host hidden-refuge-27954.onrender.com;
        proxy_ssl_server_name on;
        proxy_ssl_name hidden-refuge-27954.onrender.com;
        proxy_ssl_protocols TLSv1.2 TLSv1.3;

        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;

        set $skip_cache 1;
        if ($request_uri ~* "^/(static|media)/") {
            set $skip_cache 0;
        }
        proxy_cache_bypass $skip_cache;
        proxy_no_cache $skip_cache;
        proxy_cache RENDER_CACHE;
        proxy_cache_key "$scheme://$host$request_uri";
        proxy_cache_use_stale error timeout http_500 http_502 http_503 http_504;
        add_header X-Proxy-Cache $upstream_cache_status always;
        add_header Alt-Svc 'h3=":443"; ma=86400' always;

        proxy_buffer_size 128k;
        proxy_buffers 4 256k;
        proxy_busy_buffers_size 256k;
    }
}
```

- [ ] **Step 3: Validate and reload Nginx on Tier 2 (`FILES_HOST_IP`) and test pre-sync fallback**

Run via `ssh-mcp:privileged-command` on `files-le-francais-online`:

```bash
nginx -t && systemctl reload nginx
```

Verify direct Tier-2 fallback and manifest `404` from PowerShell:

```powershell
curl.exe -sSI --resolve www.le-francais.online:443:FILES_HOST_IP https://www.le-francais.online/static/conjugation/js/conjugation-sw.js
curl.exe -sSI --resolve www.le-francais.online:443:FILES_HOST_IP https://www.le-francais.online/static/.deploy-manifests/probe.txt
curl.exe -sSI --resolve courses.le-francais.online:443:FILES_HOST_IP https://courses.le-francais.online/static/.deploy-manifests/probe.txt
```

Expected: `conjugation-sw.js` returns `HTTP/2 200` with `X-Proxy-Cache` (served via `@render_main_static` while `/var/www/static/le-francais` is empty); both `.deploy-manifests/probe.txt` URLs return `HTTP/2 404`.

- [ ] **Step 4: Deploy `/etc/nginx/conf.d/static-maps.conf` and updated vhosts on Tier 1 (`pay-le-francais-proxy`, `EDGE_PROXY_IP`)**

Upload `/etc/nginx/conf.d/static-maps.conf` to `pay-le-francais-proxy` (`LF` `\n`):

```nginx
map $uri $static_cache_control {
    ~*\.[0-9a-f]{12}\.[a-z0-9]+$  "public, max-age=31536000, immutable";
    default                       "public, max-age=300";
}

map $uri $sw_allowed_header {
    ~*\.js$  "/";
    default  "";
}
```

Upload `/etc/nginx/sites-available/courses.le-francais.online.conf` to `pay-le-francais-proxy` (`LF` `\n`):

```nginx
server {
    listen 80;
    listen [::]:80;
    server_name courses.le-francais.online;

    location ^~ /.well-known/acme-challenge/ {
        root /var/www/acme;
        default_type "text/plain";
        try_files $uri @contabo_acme;
    }

    location @contabo_acme {
        proxy_pass http://contabo_http;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header Connection "";
    }

    location / {
        return 301 https://courses.le-francais.online$request_uri;
    }
}

server {
    listen 443 ssl;
    listen [::]:443 ssl;
    listen 443 quic;
    listen [::]:443 quic;
    http2 on;
    server_name courses.le-francais.online;

    ssl_certificate /etc/letsencrypt/live/courses.le-francais.online/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/courses.le-francais.online/privkey.pem;

    proxy_hide_header Alt-Svc;
    add_header Alt-Svc 'h3=":443"; ma=86400' always;

    location ^~ /static/.deploy-manifests/ {
        return 404;
    }

    location ^~ /static/ {
        root /var/www/static/courses-root;
        gzip_static on;
        try_files $uri @contabo_courses_static;
        add_header Cache-Control $static_cache_control always;
        add_header Alt-Svc 'h3=":443"; ma=86400' always;
        add_header X-Static-Source "edge-1" always;
    }

    location @contabo_courses_static {
        proxy_pass https://contabo_courses_https;
        proxy_http_version 1.1;
        proxy_ssl_server_name on;
        proxy_ssl_name courses.le-francais.online;
        proxy_ssl_protocols TLSv1.3;
        proxy_ssl_verify on;
        proxy_ssl_verify_depth 3;
        proxy_ssl_trusted_certificate /etc/ssl/certs/ca-certificates.crt;
        proxy_ssl_session_reuse on;

        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Connection "";

        proxy_buffer_size 128k;
        proxy_buffers 4 256k;
        proxy_busy_buffers_size 256k;
        proxy_max_temp_file_size 0;
    }

    location / {
        proxy_pass https://contabo_courses_https;
        proxy_http_version 1.1;
        proxy_ssl_server_name on;
        proxy_ssl_name courses.le-francais.online;
        proxy_ssl_protocols TLSv1.3;
        proxy_ssl_verify on;
        proxy_ssl_verify_depth 3;
        proxy_ssl_trusted_certificate /etc/ssl/certs/ca-certificates.crt;
        proxy_ssl_session_reuse on;

        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection $connection_upgrade;

        proxy_buffer_size 128k;
        proxy_buffers 4 256k;
        proxy_busy_buffers_size 256k;
        proxy_max_temp_file_size 0;
    }
}
```

Upload `/etc/nginx/sites-available/le-francais.online.conf` to `pay-le-francais-proxy` (`LF` `\n`):

```nginx
server {
    listen 80;
    listen [::]:80;
    server_name le-francais.online www.le-francais.online;

    location ^~ /.well-known/acme-challenge/ {
        root /var/www/acme;
        default_type "text/plain";
        try_files $uri @contabo_acme;
    }

    location @contabo_acme {
        proxy_pass http://contabo_http;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header Connection "";
    }

    location / {
        return 301 https://www.le-francais.online$request_uri;
    }
}

server {
    listen 443 ssl;
    listen [::]:443 ssl;
    listen 443 quic;
    listen [::]:443 quic;
    http2 on;
    server_name le-francais.online;

    ssl_certificate /etc/letsencrypt/live/le-francais.online/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/le-francais.online/privkey.pem;

    add_header Strict-Transport-Security "max-age=31536000" always;
    add_header Alt-Svc 'h3=":443"; ma=86400' always;

    return 301 https://www.le-francais.online$request_uri;
}

server {
    listen 443 ssl;
    listen [::]:443 ssl;
    listen 443 quic;
    listen [::]:443 quic;
    http2 on;
    server_name www.le-francais.online;

    ssl_certificate /etc/letsencrypt/live/le-francais.online/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/le-francais.online/privkey.pem;

    proxy_hide_header Alt-Svc;
    add_header Alt-Svc 'h3=":443"; ma=86400' always;

    location ^~ /static/.deploy-manifests/ {
        return 404;
    }

    location ^~ /static/ {
        root /var/www/static/le-francais-root;
        gzip_static on;
        try_files $uri @contabo_www_static;
        add_header Cache-Control $static_cache_control always;
        add_header Service-Worker-Allowed $sw_allowed_header always;
        add_header Alt-Svc 'h3=":443"; ma=86400' always;
        add_header X-Static-Source "edge-1" always;
    }

    location @contabo_www_static {
        proxy_pass https://contabo_www_https;
        proxy_http_version 1.1;
        proxy_ssl_server_name on;
        proxy_ssl_name www.le-francais.online;
        proxy_ssl_protocols TLSv1.3;
        proxy_ssl_verify on;
        proxy_ssl_verify_depth 3;
        proxy_ssl_trusted_certificate /etc/ssl/certs/ca-certificates.crt;
        proxy_ssl_session_reuse on;

        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Connection "";

        proxy_buffer_size 128k;
        proxy_buffers 4 256k;
        proxy_busy_buffers_size 256k;
        proxy_max_temp_file_size 0;
    }

    location / {
        proxy_pass https://contabo_www_https;
        proxy_http_version 1.1;
        proxy_ssl_server_name on;
        proxy_ssl_name www.le-francais.online;
        proxy_ssl_protocols TLSv1.3;
        proxy_ssl_verify on;
        proxy_ssl_verify_depth 3;
        proxy_ssl_trusted_certificate /etc/ssl/certs/ca-certificates.crt;
        proxy_ssl_session_reuse on;

        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection $connection_upgrade;

        proxy_buffer_size 128k;
        proxy_buffers 4 256k;
        proxy_busy_buffers_size 256k;
        proxy_max_temp_file_size 0;
    }
}
```

- [ ] **Step 5: Validate and reload Nginx on Tier 1 (`EDGE_PROXY_IP`) and verify full public fallback chain**

Run via `ssh-mcp:privileged-command` on `pay-le-francais-proxy`:

```bash
nginx -t && systemctl reload nginx
```

Verify public HTTPS fallback (`EDGE_PROXY_IP` -> `FILES_HOST_IP` -> Render) and `.deploy-manifests` `404` from PowerShell:

```powershell
curl.exe -sSI https://www.le-francais.online/static/conjugation/js/conjugation-sw.js
curl.exe -sSI https://www.le-francais.online/static/.deploy-manifests/probe.txt
curl.exe -sSI https://courses.le-francais.online/static/.deploy-manifests/probe.txt
```

Expected: `conjugation-sw.js` returns `HTTP/2 200` with `X-Proxy-Cache` via `@contabo_www_static` -> `@render_main_static`; both `.deploy-manifests/probe.txt` URLs return `HTTP/2 404`.

---

### Task 5: Render Environment Variables, Repo Cutover & `preDeployCommand` Activation, and End-to-End Verification

**Files / Control Plane:**
- Render Service `srv-cu2j245ds78s73dtts20` (`courses-le-francais`): env vars + Pre-Deploy Command `python /app/bin/sync_static.py`.
- Render Service `srv-cg4vrp7dvk4n2c1ivpig` (`hidden-refuge-27954`): env vars + Pre-Deploy Command `/app/.heroku/python/bin/python3 /app/bin/sync_static.py`.
- Git repos: `PROJECTS_DIR\courses-le-francais` (`master`) and `PROJECTS_DIR\le-francais` (`render`).

**Interfaces:**
- Consumes: Ephemeral Ed25519 keys from `$env:TEMP\static-sync-keys` (Task 3), repo changes from Tasks 1 & 2, active Nginx static handlers from Task 4.
- Produces: Live automated fail-closed static sync on every Render deploy of both apps, verified end-to-end across both proxy tiers, with local ephemeral key directory securely wiped.

- [ ] **Step 1: Collect pinned SSH host keys, populate Render env vars (`deploy: false`), and wipe local temp keys**

Run in PowerShell to capture both hosts' `ssh-ed25519` public keys cleanly with `ssh-keyscan.exe` (no high-entropy secret printing) and write base64 payloads directly into local PowerShell variables for `render:update_environment_variables`:

```powershell
$keyDir = Join-Path $env:TEMP 'static-sync-keys'
$khLines = @(
    (ssh-keyscan.exe -t ed25519 EDGE_PROXY_IP 2>$null | Where-Object { $_ -match '^192\.144\.36\.6 ssh-ed25519 ' } | Select-Object -First 1),
    (ssh-keyscan.exe -t ed25519 FILES_HOST_IP 2>$null | Where-Object { $_ -match '^77\.216\.249\.9 ssh-ed25519 ' } | Select-Object -First 1)
)
if ($khLines.Count -ne 2 -or -not $khLines[0] -or -not $khLines[1]) { throw "Failed to scan both ed25519 host keys" }
$khText = ($khLines -join "`n") + "`n"
[System.IO.File]::WriteAllText((Join-Path $keyDir 'known_hosts'), $khText, [System.Text.UTF8Encoding]::new($false))
"known_hosts lines captured: $($khLines.Count)"
```

Use `render:update_environment_variables` with `deploy: false` on **both** services:
- `serviceId: "srv-cu2j245ds78s73dtts20"` (`courses-le-francais`):
  - `STATIC_SYNC_ALLOWED_SERVICE_ID` = `srv-cu2j245ds78s73dtts20`
  - `STATIC_SYNC_TARGETS` = `static-sync@EDGE_PROXY_IP,static-sync@FILES_HOST_IP`
  - `STATIC_SYNC_SSH_KEY_B64` = Base64 of `$env:TEMP\static-sync-keys\courses_ed25519`
  - `STATIC_SYNC_KNOWN_HOSTS_B64` = Base64 of `$env:TEMP\static-sync-keys\known_hosts`
- `serviceId: "srv-cg4vrp7dvk4n2c1ivpig"` (`hidden-refuge-27954`):
  - `STATIC_SYNC_ALLOWED_SERVICE_ID` = `srv-cg4vrp7dvk4n2c1ivpig`
  - `STATIC_SYNC_TARGETS` = `static-sync@EDGE_PROXY_IP,static-sync@FILES_HOST_IP`
  - `STATIC_SYNC_SSH_KEY_B64` = Base64 of `$env:TEMP\static-sync-keys\le_francais_ed25519`
  - `STATIC_SYNC_KNOWN_HOSTS_B64` = Base64 of `$env:TEMP\static-sync-keys\known_hosts`

Immediately wipe `$env:TEMP\static-sync-keys`:

```powershell
Remove-Item -Recurse -Force (Join-Path $env:TEMP 'static-sync-keys')
Test-Path (Join-Path $env:TEMP 'static-sync-keys')
```

Expected: `False`.

- [ ] **Step 2: User-gated Git commit/push & Render `Pre-Deploy Command` activation**

Before staging/committing (`AGENTS.md` §5.5), confirm with the user to stage and push **only** the exact task files (never `git add .`):
- In `PROJECTS_DIR\courses-le-francais` (branch `master`):
  - Stage: `Dockerfile`, `bin\sync_static.py`, `wagtail_tiptap\tests\test_sync_static.py`, `wagtail_tiptap\tests\test_deployment_config.py`.
- In `PROJECTS_DIR\le-francais` (branch `render`):
  - Stage: `Dockerfile`, `bin\sync_static.py`, `home\test_sync_static.py`, `ops\proxy_static\prune_static_manifests.py`, `home\test_prune_static_manifests.py`.

Set **Pre-Deploy Command** on both Render Web Services (either via Render Dashboard **Settings -> Build & Deploy -> Pre-Deploy Command** or via Render REST API `PATCH /v1/services/{id}` if `$env:RENDER_API_KEY` is present):
- `courses-le-francais` (`srv-cu2j245ds78s73dtts20`): `python /app/bin/sync_static.py`
- `hidden-refuge-27954` (`srv-cg4vrp7dvk4n2c1ivpig`): `/app/.heroku/python/bin/python3 /app/bin/sync_static.py`

Trigger deploys (`courses-le-francais` auto-deploys on push to `master`; trigger `hidden-refuge-27954` via `render:trigger_deploy`).

- [ ] **Step 3: Monitor both Render deploys and inspect `preDeployCommand` logs**

Use `render:list_deploys`, `render:get_deploy`, and `render:list_logs` on `srv-cu2j245ds78s73dtts20` and `srv-cg4vrp7dvk4n2c1ivpig`.
Expected:
- Both deploys reach status `live`.
- Deploy logs show `[static-sync] OK static-sync@EDGE_PROXY_IP`, `[static-sync] OK static-sync@FILES_HOST_IP`, and `[static-sync] All 2 target(s) synced successfully.`

- [ ] **Step 4: End-to-end verification across both VPSes and both domains**

Check synced files and manifests on both `EDGE_PROXY_IP` and `FILES_HOST_IP` via `ssh-mcp:read-command`:

```bash
ls -la /var/www/static/courses/.deploy-manifests /var/www/static/le-francais/.deploy-manifests
```

Run live header verification from PowerShell (replace `<COURSES_HASHED_JS>` and `<LF_HASHED_CSS>` with actual filenames from each synced `staticfiles.json`):

```powershell
# 1. Tier-1 (EDGE_PROXY_IP) public checks — le-francais unhashed Service Worker JS (Service-Worker-Allowed: /, max-age=300, gzip_static)
curl.exe -sSI -H "Accept-Encoding: gzip" https://www.le-francais.online/static/conjugation/js/conjugation-sw.js

# 2. Tier-1 (EDGE_PROXY_IP) public checks — hashed asset on www & courses (X-Static-Source: edge-1, immutable, gzip, Alt-Svc, no Service-Worker-Allowed on CSS)
curl.exe -sSI -H "Accept-Encoding: gzip" "https://www.le-francais.online/static/<LF_HASHED_CSS>"
curl.exe -sSI -H "Accept-Encoding: gzip" "https://courses.le-francais.online/static/<COURSES_HASHED_JS>"

# 3. Tier-2 (FILES_HOST_IP) direct checks — X-Static-Source: edge-2
curl.exe -sSI -H "Accept-Encoding: gzip" --resolve www.le-francais.online:443:FILES_HOST_IP https://www.le-francais.online/static/conjugation/js/conjugation-sw.js
curl.exe -sSI -H "Accept-Encoding: gzip" --resolve courses.le-francais.online:443:FILES_HOST_IP "https://courses.le-francais.online/static/<COURSES_HASHED_JS>"

# 4. Dot-manifest blocking on both domains & tiers
curl.exe -sSI https://www.le-francais.online/static/.deploy-manifests/
curl.exe -sSI https://courses.le-francais.online/static/.deploy-manifests/
```

Expected:
- Public requests (`EDGE_PROXY_IP`): `HTTP/2 200`, `X-Static-Source: edge-1`, `Content-Encoding: gzip`, `Vary: Accept-Encoding`, `Alt-Svc: h3=":443"; ma=86400`.
- Direct Tier-2 requests (`FILES_HOST_IP`): `HTTP/2 200`, `X-Static-Source: edge-2`, `Content-Encoding: gzip`, `Alt-Svc: h3=":443"; ma=86400`.
- `conjugation-sw.js`: `Cache-Control: public, max-age=300` and `Service-Worker-Allowed: /`.
- Hashed CSS/JS assets: `Cache-Control: public, max-age=31536000, immutable` (and no `Service-Worker-Allowed` header on CSS).
- Both `/static/.deploy-manifests/` URLs: `HTTP/2 404`.
