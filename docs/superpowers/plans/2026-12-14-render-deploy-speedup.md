# Render Build & Deploy Speedup Implementation Plan

> **Public copy.** Addresses, accounts, IDs and private paths are replaced by placeholders in capitals, and security configuration is removed.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Cut Render production deploy times on `hidden-refuge-27954` (`srv-cg4vrp7dvk4n2c1ivpig`, branch `render`) from **~8m 33s – 9m 25s** down to **~1m 25s – 1m 50s** on normal code/template/static commits via a native multi-stage `python:3.9.25-slim-bookworm` `Dockerfile`, Gzip-only `.map`-skipping `collectstatic`, and a DB-free build paired with a fail-closed `bin/pre_deploy.py` orchestrator.

**Architecture:** Replace Render's legacy `ghcr.io/renderinc/heroku-app-builder:v4-heroku-20` + `heroku-app-runner` images (whose `ONBUILD COPY . /app/` invalidates 100% of `builder` layers on every commit) with a 3-stage `python:3.9.25-slim-bookworm` `Dockerfile` (`geoip` -> `builder` -> `runner`) plus `.dockerignore`. Stage `geoip` downloads MaxMind databases with pinned `geoipupdate` v7.1.1; Stage `builder` caches `/opt/venv` (Python packages + `Pillow~=6.2.2` + `wagtail_nbsp.patch`) ahead of `COPY . /app`, generates `combined_ca.pem`, and runs Gzip-only `collectstatic --noinput --ignore "*.map"` via `le_francais.storage.GzipManifestStaticFilesStorage` without any database credentials; Stage `runner` installs Debian `ffmpeg`, `rsync`, `openssh-client`, and C-extension runtime shared libraries, creates `appuser` (UID/GID `1000:1000`), symlinks `/app/.heroku/python/bin/{python,python3}` to `/opt/venv/bin/python3` for Render Cron Job compatibility, and runs `gunicorn` with `WEB_CONCURRENCY=4`. Database migrations move out of `docker build` into a guarded, fail-closed `bin/pre_deploy.py` script that runs `manage.py migrate --noinput` before `bin/sync_static.py`.

**Tech Stack:**
- Local dev & tests: Windows PowerShell `5.1`, Python `3.7.16` via Micromamba (`$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"; tools\bin\micromamba.exe run -p tools\env python ...`).
- Production container: Docker BuildKit on Render (`srv-cg4vrp7dvk4n2c1ivpig`, `"buildPlan": "starter"`, `"plan": "standard"`), `python:3.9.25-slim-bookworm`, Django `1.11.29`, Wagtail `2.1`, WhiteNoise `5.2.0`, Gunicorn `22.0.0`, Debian `ffmpeg`/`rsync`/`openssh-client`.
- Edge proxies (unchanged): Tier-1 `EDGE_PROXY_IP` and Tier-2 `FILES_HOST_IP` (Nginx `1.28`, `gzip_static on;`).

**Spec:** `PROJECTS_DIR\le-francais\docs\superpowers\specs\2026-12-14-render-deploy-speedup-design.md`

## Global Constraints

- **Local Python `3.7.16` Compatibility (`AGENTS.md` §5.1):** All new/modified Python files (`le_francais\storage.py`, `le_francais\settings\production.py`, `bin\pre_deploy.py`, unit tests) MUST use strictly Python `3.7`-compatible syntax (no `:=`, no `match/case`, no positional-only `/`, no PEP 585 `list[str]` generics) and run locally exclusively via Micromamba (`$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"; tools\bin\micromamba.exe run -p tools\env python ...`).
- **Production Base Image (`python:3.9.25-slim-bookworm`):** All Dockerfile stages MUST use `python:3.9.25-slim-bookworm` (`python:3.9.16-slim-bookworm` does not exist on Docker Hub).
- **`/app/.heroku/python/bin/python3` Path Compatibility:** `runner` MUST symlink `/app/.heroku/python/bin/python3` and `/app/.heroku/python/bin/python` -> `/opt/venv/bin/python3` so `preDeployCommand`, all 5 active Render Cron Jobs (`RENDER_ID`, `RENDER_ID`, `RENDER_ID`, `RENDER_ID`, `RENDER_ID`), `bin\cull_logs.sh`, and `bin\send_auto_messages.sh` continue working untouched.
- **UID/GID `1000:1000` `/etc/passwd` Entry:** `runner` MUST create `groupadd -g 1000 appuser && useradd -m -u 1000 -g 1000 -s /bin/bash appuser` before `USER 1000:1000` so OpenSSH (`ssh` invoked by `rsync`) succeeds on `getpwuid(1000)`.
- **Existing `Dockerfile` Test Invariant (`home\test_sync_static.py:236-248`):** Keep `AS runner` with `USER root` before both `rsync` and `openssh-client`, both before `USER 1000:1000`.
- **Cron Job `dockerCommand` & Gunicorn Concurrency:** Leave `ENTRYPOINT` unset, set `CMD ["gunicorn", "le_francais.wsgi", "--log-file", "-"]`, and set `ENV PORT=10000 WEB_CONCURRENCY=4 FORWARDED_ALLOW_IPS="*" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1`.
- **Render Secret Files Preservation:** `.dockerignore` MUST NOT exclude `GeoIP.conf` or `*.pem` (`le_francais.pem`, `courses_public.pem`), and MUST preserve `!tools/generate_certs.py`.
- **Untouched Files:** Do NOT modify `render.yaml`, `requirements.txt`, `bin\sync_static.py`, or any Nginx config on `EDGE_PROXY_IP` / `FILES_HOST_IP`.
- **Encoding, PowerShell & Git Rules:** Use Windows PowerShell 5.1 syntax (`;`, `$LASTEXITCODE`, `curl.exe`). Every created/modified local file MUST be UTF-8 (no BOM) with `CRLF` (`\r\n`). Never stage, commit, or push without explicit user instruction (`AGENTS.md` §5.5).
- **Subagent Model Constraint:** Pass `Model: "inherit"` whenever invoking subagents.

## Review Focus

1. **`brotlipy` still installed in `/opt/venv` triggering slow Brotli-11 `.br` generation, or `.map`/`.pdf`/`.bcmap`/`.mp3`/`.ogg` files getting compressed during `collectstatic`:** `GzipManifestStaticFilesStorage` must pass `use_brotli=False` so zero `.br` files are written while still generating `.gz` companions for both unhashed and hashed `.js`/`.css` assets (`WHITENOISE_KEEP_ONLY_HASHED_FILES = False`) and skipping `.map`, `.pdf`, `.bcmap`, `.mp3`, `.ogg`, and `.png`. *(Pinned by `test_post_process_writes_gz_for_hashed_and_unhashed_never_writes_br_and_skips_excluded_extensions` in Task 1 Step 2.)*
2. **Render PR Preview (`IS_PULL_REQUEST=true`) or non-production service fork executing `preDeployCommand` and migrating the shared production PostgreSQL database, or missing/unset `RENDER_SERVICE_ID` mutating production:** `bin\pre_deploy.py` must evaluate skip and fail-closed guards **before** executing `manage.py migrate --noinput`. *(Pinned by `test_skips_pull_request_preview_without_running_migrate_or_sync`, `test_skips_non_production_service_id_without_running_migrate_or_sync`, and `test_fails_closed_when_service_id_missing_or_unset_before_migrate` in Task 2 Step 1.)*
3. **Failed or crashing `manage.py migrate` still syncing static assets to Tier-1/Tier-2 Nginx proxies or returning exit `0`:** `bin\pre_deploy.py` must abort immediately with exit code `1` and never invoke `sync_static.run_sync()` when `migrate` exits non-zero or raises `OSError`. *(Pinned by `test_aborts_before_static_sync_when_migrate_returns_nonzero_or_raises` in Task 2 Step 1.)*
4. **OpenSSH `No user exists for uid 1000`, broken `/app/.heroku/python/bin/python3` path, `ENTRYPOINT` hijacking Cron Job `dockerCommand`, Gunicorn dropping from 4 workers to 1, or silent `pypatch` no-op:** `Dockerfile` must create UID `1000` `appuser`, symlink `/app/.heroku/python/bin/python3`, set `WEB_CONCURRENCY=4`, leave `ENTRYPOINT` unset, keep `USER root` -> `rsync`/`openssh-client` -> `USER 1000:1000`, and verify the Wagtail patch with `grep -q "form-feeds"` (the actual text added by `bin\wagtail_nbsp.patch`). *(Pinned by `test_dockerfile_multistage_runtime_and_cron_compatibility_invariants` in Task 3 Step 1.)*
5. **`.dockerignore` excluding Render Secret Files (`GeoIP.conf`, `le_francais.pem`, `courses_public.pem`) or `tools/generate_certs.py`:** `.dockerignore` must ignore `tools/*` while re-including `!tools/generate_certs.py` afterward and never matching `GeoIP.conf` or `*.pem`. *(Pinned by `test_dockerignore_preserves_generate_certs_and_render_secret_files` in Task 3 Step 1.)*

---

### Task 1: Feature Branch Setup & Fast Gzip-Only Static Storage

**Files:**
- Create: `PROJECTS_DIR\le-francais\home\test_gzip_static_storage.py`
- Modify: `PROJECTS_DIR\le-francais\le_francais\storage.py:1-5`
- Modify: `PROJECTS_DIR\le-francais\le_francais\settings\production.py:1-18`

**Interfaces:**
- Consumes: `whitenoise.compress.Compressor`, `whitenoise.storage.CompressedManifestStaticFilesStorage`.
- Produces:
  - `le_francais.storage.GzipManifestStaticFilesStorage(CompressedManifestStaticFilesStorage)` overriding `create_compressor(self, **kwargs)` with `use_brotli=False`.
  - `le_francais.settings.production.STATICFILES_STORAGE = 'le_francais.storage.GzipManifestStaticFilesStorage'`.
  - `le_francais.settings.production.WHITENOISE_SKIP_COMPRESS_EXTENSIONS` tuple adding `'map', 'mp3', 'ogg', 'm4a', 'wav', 'mp4', 'webm', 'pdf', 'bcmap'` to `Compressor.SKIP_COMPRESS_EXTENSIONS`.

- [ ] **Step 1: Fetch remote `render` and create feature branch `perf/render-deploy-speedup`**

Run in PowerShell:

```powershell
git fetch origin
git switch -c perf/render-deploy-speedup origin/render
git branch --show-current
```

Expected: Output shows `perf/render-deploy-speedup` (branched from latest `origin/render`; untracked `docs\superpowers\*` files carry over cleanly).

- [ ] **Step 2: Write failing unit tests in `PROJECTS_DIR\le-francais\home\test_gzip_static_storage.py`**

Create `PROJECTS_DIR\le-francais\home\test_gzip_static_storage.py` via `write_file`:

```python
# -*- coding: utf-8 -*-
from collections import OrderedDict
import os
import tempfile
import unittest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "le_francais.settings.production")

import django
django.setup()

from django.test import override_settings
from whitenoise.compress import Compressor

from le_francais.settings import production


class GzipManifestStaticFilesStorageTests(unittest.TestCase):
    def test_production_settings_use_gzip_manifest_storage_and_skip_extensions(self):
        self.assertEqual(
            production.STATICFILES_STORAGE,
            "le_francais.storage.GzipManifestStaticFilesStorage",
        )
        self.assertFalse(production.WHITENOISE_KEEP_ONLY_HASHED_FILES)
        self.assertEqual(production.WHITENOISE_MAX_AGE, 31557600)
        skip_exts = set(getattr(production, "WHITENOISE_SKIP_COMPRESS_EXTENSIONS", ()))
        for ext in Compressor.SKIP_COMPRESS_EXTENSIONS:
            self.assertIn(ext, skip_exts)
        for ext in ("map", "mp3", "ogg", "m4a", "wav", "mp4", "webm", "pdf", "bcmap"):
            self.assertIn(ext, skip_exts)

    def test_post_process_writes_gz_for_hashed_and_unhashed_never_writes_br_and_skips_excluded_extensions(self):
        from le_francais.storage import GzipManifestStaticFilesStorage

        compressible_js = (b"function greet(name) { return 'Bonjour ' + name; }\n" * 120)
        compressible_css = (b".lesson-card { padding: 12px; margin: 8px; color: #222; }\n" * 120)
        compressible_map = (b'{"version":3,"sources":["app.js"],"mappings":"AAAA;AACA"}\n' * 120)
        compressible_other = (b"REPEATABLE-PAYLOAD-DATA-0123456789\n" * 120)

        rel_files = [
            ("js/app.js", compressible_js),
            ("css/site.css", compressible_css),
            ("js/app.js.map", compressible_map),
            ("docs/sample.pdf", compressible_other),
            ("cmaps/uni.bcmap", compressible_other),
            ("audio/clip.mp3", compressible_other),
            ("audio/clip.ogg", compressible_other),
            ("img/logo.png", compressible_other),
        ]

        with tempfile.TemporaryDirectory() as tmp:
            for rel_path, content in rel_files:
                full_path = os.path.join(tmp, *rel_path.split("/"))
                os.makedirs(os.path.dirname(full_path), exist_ok=True)
                with open(full_path, "wb") as handle:
                    handle.write(content)

            with override_settings(
                STATIC_ROOT=tmp,
                WHITENOISE_KEEP_ONLY_HASHED_FILES=False,
                WHITENOISE_SKIP_COMPRESS_EXTENSIONS=production.WHITENOISE_SKIP_COMPRESS_EXTENSIONS,
            ):
                storage = GzipManifestStaticFilesStorage(location=tmp)
                paths = OrderedDict((rel, (storage, rel)) for rel, _ in rel_files)
                results = list(storage.post_process(paths))

            for _, _, processed in results:
                self.assertFalse(isinstance(processed, Exception), msg="Unexpected error: %r" % (processed,))

            all_files = []
            for dirpath, _, filenames in os.walk(tmp):
                for fname in filenames:
                    rel = os.path.relpath(os.path.join(dirpath, fname), tmp).replace("\\", "/")
                    all_files.append(rel)
            all_set = set(all_files)

            # Zero Brotli files generated even when brotlipy is installed
            br_files = [p for p in all_files if p.endswith(".br")]
            self.assertEqual(br_files, [])

            # Both unhashed and hashed JS/CSS files exist and have .gz companions
            self.assertIn("js/app.js", all_set)
            self.assertIn("js/app.js.gz", all_set)
            self.assertIn("css/site.css", all_set)
            self.assertIn("css/site.css.gz", all_set)

            hashed_js = [p for p in all_files if p.startswith("js/app.") and p.endswith(".js") and p != "js/app.js"]
            hashed_css = [p for p in all_files if p.startswith("css/site.") and p.endswith(".css") and p != "css/site.css"]
            self.assertEqual(len(hashed_js), 1)
            self.assertEqual(len(hashed_css), 1)
            self.assertIn(hashed_js[0] + ".gz", all_set)
            self.assertIn(hashed_css[0] + ".gz", all_set)

            # Excluded extensions never produce .gz or .br companions (neither unhashed nor hashed)
            for forbidden_ext in (".map", ".pdf", ".bcmap", ".mp3", ".ogg", ".png"):
                compressed_forbidden = [
                    p for p in all_files
                    if p.endswith(forbidden_ext + ".gz") or p.endswith(forbidden_ext + ".br")
                ]
                self.assertEqual(compressed_forbidden, [], msg="Should not compress %s" % forbidden_ext)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 3: Run the test to verify it fails**

Run in PowerShell:

```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
$env:DJANGO_SETTINGS_MODULE = "le_francais.settings.production"
tools\bin\micromamba.exe run -p tools\env python -m unittest home.test_gzip_static_storage
```

Expected: FAIL — `AssertionError: 'whitenoise.storage.CompressedManifestStaticFilesStorage' != 'le_francais.storage.GzipManifestStaticFilesStorage'` and `ImportError: cannot import name 'GzipManifestStaticFilesStorage' from 'le_francais.storage'`.

- [ ] **Step 4: Implement `GzipManifestStaticFilesStorage` in `le_francais\storage.py` and configure `le_francais\settings\production.py`**

Edit `PROJECTS_DIR\le-francais\le_francais\storage.py` via `edit_file`:

```python
from whitenoise.compress import Compressor
from whitenoise.storage import CompressedManifestStaticFilesStorage


class WhiteNoiseStaticFilesStorage(CompressedManifestStaticFilesStorage):
    manifest_strict = False


class GzipManifestStaticFilesStorage(CompressedManifestStaticFilesStorage):
    def create_compressor(self, **kwargs):
        kwargs.setdefault("use_brotli", False)
        return Compressor(**kwargs)
```

Edit `PROJECTS_DIR\le-francais\le_francais\settings\production.py` via `edit_file` (replacing lines 1-12):

```python
from __future__ import absolute_import, unicode_literals

from whitenoise.compress import Compressor

from .base import *

DEBUG = False

STATICFILES_STORAGE = 'le_francais.storage.GzipManifestStaticFilesStorage'

WHITENOISE_SKIP_COMPRESS_EXTENSIONS = Compressor.SKIP_COMPRESS_EXTENSIONS + (
    'map',
    'mp3',
    'ogg',
    'm4a',
    'wav',
    'mp4',
    'webm',
    'pdf',
    'bcmap',
)

WHITENOISE_MAX_AGE = 31557600

WHITENOISE_KEEP_ONLY_HASHED_FILES = False
```

- [ ] **Step 5: Run unit tests, benchmark real `collectstatic --noinput --ignore "*.map"`, and verify UTF-8 / CRLF**

Run in PowerShell:

```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
$env:DJANGO_SETTINGS_MODULE = "le_francais.settings.production"
tools\bin\micromamba.exe run -p tools\env python -m unittest home.test_gzip_static_storage
if ($LASTEXITCODE -ne 0) { throw "test_gzip_static_storage failed" }

# Benchmark real collectstatic into an isolated temp directory (never touches repo staticfiles/)
tools\bin\micromamba.exe run -p tools\env python -c "import os, tempfile, time, django; django.setup(); from django.conf import settings; from django.core.management import call_command; tmp = tempfile.mkdtemp(prefix='lf-static-bench-'); settings.STATIC_ROOT = tmp; t0 = time.time(); call_command('collectstatic', '--noinput', '--ignore', '*.map', verbosity=0); dt = time.time() - t0; files = [os.path.join(dp, f) for dp, _, fs in os.walk(tmp) for f in fs]; br = [f for f in files if f.endswith('.br')]; mp = [f for f in files if f.endswith('.map') or f.endswith('.map.gz')]; gz = [f for f in files if f.endswith('.gz')]; manifest = os.path.isfile(os.path.join(tmp, 'staticfiles.json')); import shutil; shutil.rmtree(tmp, ignore_errors=True); print('elapsed=%.2fs total=%d gz=%d br=%d map=%d manifest=%s' % (dt, len(files), len(gz), len(br), len(mp), manifest)); assert manifest and len(br) == 0 and len(mp) == 0 and len(gz) > 100"
if ($LASTEXITCODE -ne 0) { throw "collectstatic benchmark assertion failed" }

$files = @('le_francais\storage.py', 'le_francais\settings\production.py', 'home\test_gzip_static_storage.py')
foreach ($f in $files) {
    $p = Resolve-Path $f
    $text = [System.IO.File]::ReadAllText($p, [System.Text.UTF8Encoding]::new($false))
    if ($text -match "(?<!\r)\n") {
        $text = $text -replace "(?<!\r)\n", "`r`n"
        [System.IO.File]::WriteAllText($p, $text, [System.Text.UTF8Encoding]::new($false))
    }
    $bytes = [System.IO.File]::ReadAllBytes($p)
    $bom = ($bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF)
    $bareLf = ([regex]::Matches([System.Text.Encoding]::UTF8.GetString($bytes), "(?<!\r)\n")).Count
    Write-Output "$f : hasBom=$bom bareLf=$bareLf"
}
```

Expected: `Ran 2 tests ... OK`, benchmark prints `elapsed=<15s ... br=0 map=0 manifest=True` with `gz > 100`, and all 3 files report `hasBom=False bareLf=0`.

---

### Task 2: Fail-Closed Pre-Deploy Migration + Static Sync Orchestrator (`bin\pre_deploy.py`)

**Files:**
- Create: `PROJECTS_DIR\le-francais\bin\pre_deploy.py`
- Create: `PROJECTS_DIR\le-francais\home\test_pre_deploy.py`

**Interfaces:**
- Consumes:
  - Environment variables: `IS_PULL_REQUEST`, `RENDER_SERVICE_ID`, `STATIC_SYNC_ALLOWED_SERVICE_ID`, `PRE_DEPLOY_FORCE`, `STATIC_SYNC_FORCE` (plus `bin\sync_static.py` env vars).
  - `bin\sync_static.py`: `run_sync(environ=...) -> int`.
- Produces:
  - `bin\pre_deploy.py` exporting `run_pre_deploy(environ=None, runner=None, sync_fn=None, python_executable=None, manage_py_path=None) -> int`.
  - CLI entrypoint invoked by Render `Pre-Deploy Command`: `/app/.heroku/python/bin/python3 /app/bin/pre_deploy.py`.

- [ ] **Step 1: Write failing unit tests in `PROJECTS_DIR\le-francais\home\test_pre_deploy.py`**

Create `PROJECTS_DIR\le-francais\home\test_pre_deploy.py` via `write_file`:

```python
# -*- coding: utf-8 -*-
import importlib.util
import os
import subprocess
import unittest


BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_pre_deploy_module():
    module_path = os.path.join(BASE_DIR, "bin", "pre_deploy.py")
    spec = importlib.util.spec_from_file_location("le_francais_pre_deploy", module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _prod_env():
    return {
        "IS_PULL_REQUEST": "false",
        "RENDER_SERVICE_ID": "srv-cg4vrp7dvk4n2c1ivpig",
        "STATIC_SYNC_ALLOWED_SERVICE_ID": "srv-cg4vrp7dvk4n2c1ivpig",
    }


class PreDeployOrchestratorTests(unittest.TestCase):
    def test_skips_pull_request_preview_without_running_migrate_or_sync(self):
        mod = _load_pre_deploy_module()
        migrate_calls = []
        sync_calls = []

        def fake_runner(cmd, **kwargs):
            migrate_calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0)

        def fake_sync(environ=None):
            sync_calls.append(environ)
            return 0

        env = _prod_env()
        env["IS_PULL_REQUEST"] = "true"
        rc = mod.run_pre_deploy(environ=env, runner=fake_runner, sync_fn=fake_sync)

        self.assertEqual(rc, 0)
        self.assertEqual(migrate_calls, [])
        self.assertEqual(sync_calls, [])

    def test_skips_non_production_service_id_without_running_migrate_or_sync(self):
        mod = _load_pre_deploy_module()
        migrate_calls = []
        sync_calls = []

        def fake_runner(cmd, **kwargs):
            migrate_calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0)

        def fake_sync(environ=None):
            sync_calls.append(environ)
            return 0

        env = _prod_env()
        env["RENDER_SERVICE_ID"] = "srv-cj2gs318g3n1jkilouhg"
        rc = mod.run_pre_deploy(environ=env, runner=fake_runner, sync_fn=fake_sync)

        self.assertEqual(rc, 0)
        self.assertEqual(migrate_calls, [])
        self.assertEqual(sync_calls, [])

    def test_fails_closed_when_service_id_missing_or_unset_before_migrate(self):
        mod = _load_pre_deploy_module()
        migrate_calls = []
        sync_calls = []

        def fake_runner(cmd, **kwargs):
            migrate_calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0)

        def fake_sync(environ=None):
            sync_calls.append(environ)
            return 0

        env_no_allowed = _prod_env()
        env_no_allowed.pop("STATIC_SYNC_ALLOWED_SERVICE_ID")
        self.assertEqual(mod.run_pre_deploy(environ=env_no_allowed, runner=fake_runner, sync_fn=fake_sync), 1)

        env_no_current = _prod_env()
        env_no_current.pop("RENDER_SERVICE_ID")
        self.assertEqual(mod.run_pre_deploy(environ=env_no_current, runner=fake_runner, sync_fn=fake_sync), 1)

        self.assertEqual(migrate_calls, [])
        self.assertEqual(sync_calls, [])

    def test_force_flags_allow_manual_override(self):
        mod = _load_pre_deploy_module()
        for force_key in ("PRE_DEPLOY_FORCE", "STATIC_SYNC_FORCE"):
            events = []

            def fake_runner(cmd, **kwargs):
                events.append(("migrate", cmd))
                return subprocess.CompletedProcess(cmd, 0)

            def fake_sync(environ=None):
                events.append(("sync", environ))
                return 0

            env = {force_key: "1"}
            rc = mod.run_pre_deploy(
                environ=env,
                runner=fake_runner,
                sync_fn=fake_sync,
                python_executable="/opt/venv/bin/python3",
                manage_py_path="/app/manage.py",
            )
            self.assertEqual(rc, 0)
            self.assertEqual([e[0] for e in events], ["migrate", "sync"])

    def test_aborts_before_static_sync_when_migrate_returns_nonzero_or_raises(self):
        mod = _load_pre_deploy_module()
        sync_calls = []

        def fake_sync(environ=None):
            sync_calls.append(environ)
            return 0

        def failing_runner(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 2)

        rc_nonzero = mod.run_pre_deploy(environ=_prod_env(), runner=failing_runner, sync_fn=fake_sync)
        self.assertEqual(rc_nonzero, 1)
        self.assertEqual(sync_calls, [])

        def exploding_runner(cmd, **kwargs):
            raise OSError("python executable not found")

        rc_exc = mod.run_pre_deploy(environ=_prod_env(), runner=exploding_runner, sync_fn=fake_sync)
        self.assertEqual(rc_exc, 1)
        self.assertEqual(sync_calls, [])

    def test_propagates_static_sync_failure_after_successful_migrate(self):
        mod = _load_pre_deploy_module()
        events = []

        def ok_runner(cmd, **kwargs):
            events.append("migrate")
            return subprocess.CompletedProcess(cmd, 0)

        def fail_sync(environ=None):
            events.append("sync")
            return 1

        rc = mod.run_pre_deploy(environ=_prod_env(), runner=ok_runner, sync_fn=fail_sync)
        self.assertEqual(rc, 1)
        self.assertEqual(events, ["migrate", "sync"])

    def test_runs_migrate_then_static_sync_and_returns_zero(self):
        mod = _load_pre_deploy_module()
        events = []

        def ok_runner(cmd, **kwargs):
            events.append(("migrate", cmd, kwargs))
            return subprocess.CompletedProcess(cmd, 0)

        def ok_sync(environ=None):
            events.append(("sync", environ))
            return 0

        env = _prod_env()
        rc = mod.run_pre_deploy(
            environ=env,
            runner=ok_runner,
            sync_fn=ok_sync,
            python_executable="/app/.heroku/python/bin/python3",
            manage_py_path="/app/manage.py",
        )
        self.assertEqual(rc, 0)
        self.assertEqual([e[0] for e in events], ["migrate", "sync"])
        self.assertEqual(
            events[0][1],
            ["/app/.heroku/python/bin/python3", "/app/manage.py", "migrate", "--noinput"],
        )
        self.assertEqual(events[1][1], env)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run the test to verify it fails**

Run in PowerShell:

```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
tools\bin\micromamba.exe run -p tools\env python -m unittest home.test_pre_deploy
```

Expected: FAIL (`FileNotFoundError` because `bin\pre_deploy.py` does not exist yet).

- [ ] **Step 3: Implement `PROJECTS_DIR\le-francais\bin\pre_deploy.py`**

Create `PROJECTS_DIR\le-francais\bin\pre_deploy.py` via `write_file`:

```python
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

    static_sync = _load_default_sync_fn() if sync_fn is None else sync_fn
    return int(static_sync(environ=env))


if __name__ == "__main__":
    sys.exit(run_pre_deploy())
```

- [ ] **Step 4: Run unit tests and verify UTF-8 / CRLF**

Run in PowerShell:

```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
tools\bin\micromamba.exe run -p tools\env python -m unittest home.test_pre_deploy home.test_sync_static
if ($LASTEXITCODE -ne 0) { throw "pre_deploy / sync_static tests failed" }

$files = @('bin\pre_deploy.py', 'home\test_pre_deploy.py')
foreach ($f in $files) {
    $p = Resolve-Path $f
    $text = [System.IO.File]::ReadAllText($p, [System.Text.UTF8Encoding]::new($false))
    if ($text -match "(?<!\r)\n") {
        $text = $text -replace "(?<!\r)\n", "`r`n"
        [System.IO.File]::WriteAllText($p, $text, [System.Text.UTF8Encoding]::new($false))
    }
    $bytes = [System.IO.File]::ReadAllBytes($p)
    $bom = ($bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF)
    $bareLf = ([regex]::Matches([System.Text.Encoding]::UTF8.GetString($bytes), "(?<!\r)\n")).Count
    Write-Output "$f : hasBom=$bom bareLf=$bareLf"
}
```

Expected: All tests PASS (`OK`) and both files report `hasBom=False bareLf=0`.

---

### Task 3: Native Multi-Stage `python:3.9.25-slim-bookworm` `Dockerfile`, `.dockerignore`, & Deployment Config Tests

**Files:**
- Create: `PROJECTS_DIR\le-francais\.dockerignore`
- Modify: `PROJECTS_DIR\le-francais\Dockerfile:1-125`
- Modify: `PROJECTS_DIR\le-francais\home\test_sync_static.py:236-283`

**Interfaces:**
- Consumes:
  - `requirements.txt`, `bin\wagtail_nbsp.patch`, `tools\generate_certs.py`, Render Secret File `GeoIP.conf` (at build time).
  - `le_francais.storage.GzipManifestStaticFilesStorage` & `le_francais.settings.production` (Task 1).
  - `bin\pre_deploy.py` (Task 2) and `bin\sync_static.py` (existing).
- Produces:
  - Multi-stage `Dockerfile` (`geoip` -> `builder` -> `runner`) exporting `/opt/venv`, `/app/.heroku/python/bin/{python,python3}`, `/app/geoip`, `/app/staticfiles`, `/app/tinkoff_merchant/certs/combined_ca.pem`, Debian `ffmpeg`/`ffprobe`/`rsync`/`openssh-client`, UID `1000` `appuser`, `WEB_CONCURRENCY=4`, `CMD ["gunicorn", "le_francais.wsgi", "--log-file", "-"]`.
  - `.dockerignore` shrinking Docker build context while preserving `GeoIP.conf`, `*.pem`, and `tools/generate_certs.py`.

- [ ] **Step 1: Add failing Dockerfile & `.dockerignore` invariant tests to `PROJECTS_DIR\le-francais\home\test_sync_static.py`**

Edit `PROJECTS_DIR\le-francais\home\test_sync_static.py` via `edit_file` to add two test methods right after `test_dockerfile_runner_stage_installs_rsync_and_ssh_before_nonroot_user` (leaving all 10 existing tests untouched):

```python
    def test_dockerfile_multistage_runtime_and_cron_compatibility_invariants(self):
        with open(os.path.join(BASE_DIR, "Dockerfile"), "r", encoding="utf-8") as handle:
            text = handle.read()

        self.assertIn("FROM python:3.9.25-slim-bookworm AS geoip", text)
        self.assertIn("FROM python:3.9.25-slim-bookworm AS builder", text)
        self.assertIn("FROM python:3.9.25-slim-bookworm AS runner", text)
        self.assertNotIn("heroku-app-builder", text)
        self.assertNotIn("heroku-app-runner", text)
        self.assertNotIn("ARG DATABASE_URL", text)
        self.assertNotIn("ARG EMAIL_URL", text)

        builder_idx = text.index("AS builder")
        runner_idx = text.index("AS runner")
        builder_section = text[builder_idx:runner_idx]
        runner_section = text[runner_idx:]

        # Requirements and wagtail patch installed before full repo COPY for Docker layer caching
        req_copy_idx = builder_section.index("COPY requirements.txt bin/wagtail_nbsp.patch")
        repo_copy_idx = builder_section.index("COPY . /app")
        self.assertLess(req_copy_idx, repo_copy_idx)
        self.assertIn('grep -q "form-feeds"', builder_section)
        self.assertIn('collectstatic --noinput --ignore "*.map"', builder_section)

        # Runner stage preserves OpenSSH UID 1000 passwd entry, Cron Job python3 path, ffmpeg, Pillow/psycopg2 libs, and Gunicorn concurrency
        for required_token in (
            "groupadd -g 1000 appuser",
            "useradd -m -u 1000 -g 1000",
            "ffmpeg",
            "libpq5",
            "libjpeg62-turbo",
            "libfreetype6",
            "libwebp7",
            "libwebpmux3",
            "libwebpdemux2",
            "libtiff6",
            "/app/.heroku/python/bin/python3",
            "WEB_CONCURRENCY=4",
            'CMD ["gunicorn", "le_francais.wsgi", "--log-file", "-"]',
        ):
            self.assertIn(required_token, runner_section)

        # No active ENTRYPOINT so Render Cron Job dockerCommand overrides run directly
        active_lines = [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]
        self.assertFalse(any(line.startswith("ENTRYPOINT") for line in active_lines))
        self.assertTrue(os.path.isfile(os.path.join(BASE_DIR, "bin", "pre_deploy.py")))

    def test_dockerignore_preserves_generate_certs_and_render_secret_files(self):
        dockerignore_path = os.path.join(BASE_DIR, ".dockerignore")
        self.assertTrue(os.path.isfile(dockerignore_path))
        with open(dockerignore_path, "r", encoding="utf-8") as handle:
            lines = [line.strip() for line in handle.read().splitlines() if line.strip() and not line.strip().startswith("#")]

        for ignored in (".git", "node_modules", "static_src", "forum_editor_src", "docs", "tools/*"):
            self.assertIn(ignored, lines)

        self.assertIn("!tools/generate_certs.py", lines)
        self.assertGreater(lines.index("!tools/generate_certs.py"), lines.index("tools/*"))

        for secret_pattern in ("GeoIP.conf", "*.pem", "le_francais.pem", "courses_public.pem"):
            self.assertNotIn(secret_pattern, lines)
```

- [ ] **Step 2: Run `home.test_sync_static` to verify the 2 new tests fail**

Run in PowerShell:

```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
tools\bin\micromamba.exe run -p tools\env python -m unittest home.test_sync_static
```

Expected: FAIL on `test_dockerfile_multistage_runtime_and_cron_compatibility_invariants` and `test_dockerignore_preserves_generate_certs_and_render_secret_files` (while all 10 existing tests still pass).

- [ ] **Step 3: Create `.dockerignore` and replace `Dockerfile` with the native 3-stage `python:3.9.25-slim-bookworm` build**

Create `PROJECTS_DIR\le-francais\.dockerignore` via `write_file`:

```text
.git
.gitignore
.idea
.gemini
.agents
.superpowers
node_modules
static_src
forum_editor_src
docs
staticfiles
media
geoip
ffmpeg
backups
tools/*
!tools/generate_certs.py
.env
.env.*
*.enc
*.pyc
*/__pycache__
*.log
test_sandbox.wsb
```

Overwrite `PROJECTS_DIR\le-francais\Dockerfile` via `write_file` (`Overwrite: true`):

```dockerfile
# Multi-stage native Python 3.9.16 build for Render (le-francais.ru / le-francais.online)
# Stage 1: geoip   - cached MaxMind GeoLite2 database download (official pinned .deb)
# Stage 2: builder - cached /opt/venv + DB-free CA bundle & Gzip-only collectstatic
# Stage 3: runner  - slim runtime image compatible with web service, preDeployCommand, and Cron Jobs

FROM python:3.9.25-slim-bookworm AS geoip

ARG GEOIPUPDATE_VERSION=7.1.1

RUN apt-get update && \
    apt-get install -y --no-install-recommends ca-certificates curl && \
    rm -rf /var/lib/apt/lists/* && \
    for i in 1 2 3; do \
      rm -f /tmp/geoipupdate.deb; \
      curl -fsSL --retry 3 --retry-delay 5 \
        "https://github.com/maxmind/geoipupdate/releases/download/v${GEOIPUPDATE_VERSION}/geoipupdate_${GEOIPUPDATE_VERSION}_linux_amd64.deb" \
        -o /tmp/geoipupdate.deb && break; \
      echo "geoipupdate download attempt $i failed, retrying in 15s" >&2; sleep 15; \
    done && \
    dpkg -i /tmp/geoipupdate.deb && \
    rm -f /tmp/geoipupdate.deb

COPY GeoIP.conf /etc/GeoIP.conf
RUN mkdir -p /geoip && \
    geoipupdate -v -f /etc/GeoIP.conf -d /geoip && \
    rm -f /etc/GeoIP.conf && \
    test -s /geoip/GeoLite2-City.mmdb

# -----------------------------------------------------------------------------

FROM python:3.9.25-slim-bookworm AS builder

RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        ca-certificates \
        git \
        gcc \
        libc6-dev \
        pkg-config \
        libpq-dev \
        zlib1g-dev \
        libjpeg62-turbo-dev \
        libfreetype-dev \
        libwebp-dev \
        libtiff-dev && \
    rm -rf /var/lib/apt/lists/*

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Match Heroku Python 3.9 buildpack installer pins (required by unidecode 0.04.21 & setup.py sdists)
RUN pip install --no-cache-dir "pip==23.0.1" "setuptools==57.5.0" "wheel==0.38.4"

# Install and patch Python dependencies BEFORE copying app source so this layer stays cached
COPY requirements.txt bin/wagtail_nbsp.patch /tmp/build/
RUN pip install --no-cache-dir -r /tmp/build/requirements.txt && \
    pip install --no-cache-dir --no-dependencies django-session-header && \
    pip install --no-cache-dir "Pillow~=6.2.2" && \
    python -m pypatch.command apply /tmp/build/wagtail_nbsp.patch wagtail && \
    grep -q "form-feeds" /opt/venv/lib/python3.9/site-packages/wagtail/admin/rich_text/converters/html_to_contentstate.py && \
    rm -rf /tmp/build

WORKDIR /app
COPY . /app
COPY --from=geoip /geoip /app/geoip

# Build combined Russian + Mozilla CA bundle and Gzip-only staticfiles (100% DB-free)
RUN python tools/generate_certs.py && \
    test -s /app/tinkoff_merchant/certs/combined_ca.pem && \
    DJANGO_SETTINGS_MODULE=le_francais.settings.production python manage.py collectstatic --noinput --ignore "*.map"

# -----------------------------------------------------------------------------

FROM python:3.9.25-slim-bookworm AS runner

USER root
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        ca-certificates \
        rsync \
        openssh-client \
        ffmpeg \
        libpq5 \
        libjpeg62-turbo \
        libfreetype6 \
        libwebp7 \
        libwebpmux3 \
        libwebpdemux2 \
        libtiff6 && \
    rm -rf /var/lib/apt/lists/* && \
    groupadd -g 1000 appuser && \
    useradd -m -u 1000 -g 1000 -s /bin/bash appuser

COPY --from=builder --chown=1000:1000 /opt/venv /opt/venv
COPY --from=builder --chown=1000:1000 /app /app

# Preserve /app/.heroku/python/bin/python3 for Render preDeployCommand, 5 Cron Jobs, and bin/*.sh
RUN mkdir -p /app/.heroku/python/bin && \
    ln -s /opt/venv/bin/python3 /app/.heroku/python/bin/python3 && \
    ln -s /opt/venv/bin/python /app/.heroku/python/bin/python && \
    chown -R 1000:1000 /app/.heroku && \
    /app/.heroku/python/bin/python3 -c "import psycopg2, maxminddb, lxml, cryptography, bcrypt, nacl, grpc; from PIL import Image, ImageFont, features; missing = [f for f in ('freetype2', 'webp', 'jpg', 'zlib', 'libtiff') if not features.check(f)]; assert not missing, missing" && \
    ffmpeg -version >/dev/null && \
    ffprobe -version >/dev/null

ENV PATH="/opt/venv/bin:/app/.heroku/python/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=10000 \
    WEB_CONCURRENCY=4 \
    FORWARDED_ALLOW_IPS="*"

USER 1000:1000
WORKDIR /app

CMD ["gunicorn", "le_francais.wsgi", "--log-file", "-"]
```

- [ ] **Step 4: Run full local verification suite and verify UTF-8 / CRLF across all modified/created files**

Run in PowerShell:

```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
$env:DJANGO_SETTINGS_MODULE = "le_francais.settings.production"
tools\bin\micromamba.exe run -p tools\env python -m unittest home.test_gzip_static_storage home.test_pre_deploy home.test_sync_static home.test_prune_static_manifests
if ($LASTEXITCODE -ne 0) { throw "Unit test suite failed" }

$files = @(
    '.dockerignore',
    'Dockerfile',
    'le_francais\storage.py',
    'le_francais\settings\production.py',
    'bin\pre_deploy.py',
    'home\test_gzip_static_storage.py',
    'home\test_pre_deploy.py',
    'home\test_sync_static.py'
)
foreach ($f in $files) {
    $p = Resolve-Path $f
    $text = [System.IO.File]::ReadAllText($p, [System.Text.UTF8Encoding]::new($false))
    if ($text -match "(?<!\r)\n") {
        $text = $text -replace "(?<!\r)\n", "`r`n"
        [System.IO.File]::WriteAllText($p, $text, [System.Text.UTF8Encoding]::new($false))
    }
    $bytes = [System.IO.File]::ReadAllBytes($p)
    $bom = ($bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF)
    $bareLf = ([regex]::Matches([System.Text.Encoding]::UTF8.GetString($bytes), "(?<!\r)\n")).Count
    Write-Output "$f : hasBom=$bom bareLf=$bareLf"
}
git status --short
```

Expected: All 26 unit tests PASS (`OK`), every file reports `hasBom=False bareLf=0`, and `git status --short` lists only the intended 8 working-tree files (plus untracked `docs\superpowers\*`) with zero staged changes.

---

### Task 4: User-Gated Git Cutover, Render `Pre-Deploy Command` Update, & Two-Deploy Timing Verification

**Files / Control Plane:**
- Git branch: `perf/render-deploy-speedup` -> PR -> `render`
- Render Service: `hidden-refuge-27954` (`srv-cg4vrp7dvk4n2c1ivpig`) -> **Pre-Deploy Command**: `/app/.heroku/python/bin/python3 /app/bin/pre_deploy.py`

**Interfaces:**
- Consumes: Passing unit tests and working-tree files from Tasks 1–3.
- Produces: Live production deploy on the new multi-stage Docker image + verified warm-cache deploy duration `< 2m 15s` (~1m 25s – 1m 50s).

- [ ] **Step 1: Obtain explicit user approval to stage, commit, push, and merge to `render`**

Per `AGENTS.md` §5.5, ask the user for explicit approval before staging ONLY these 8 files (never `git add .`):

```powershell
git add .dockerignore Dockerfile le_francais/storage.py le_francais/settings/production.py bin/pre_deploy.py home/test_gzip_static_storage.py home/test_pre_deploy.py home/test_sync_static.py
git commit -m "perf(deploy): native multi-stage Python 3.9 Dockerfile, gzip-only collectstatic, and pre_deploy.py"
git push -u origin perf/render-deploy-speedup
```

Create and merge the PR targeting `render` (`gh pr create --base render --head perf/render-deploy-speedup ...`).

- [ ] **Step 2: Update Render `Pre-Deploy Command` and trigger Deploy #1 (Cache-Warming Deploy)**

In Render Dashboard (**hidden-refuge-27954 -> Settings -> Build & Deploy -> Pre-Deploy Command**), update the command from:
`/app/.heroku/python/bin/python3 /app/bin/sync_static.py`
to:
`/app/.heroku/python/bin/python3 /app/bin/pre_deploy.py`

Then trigger Deploy #1 via `render:trigger_deploy` (`serviceId: "srv-cg4vrp7dvk4n2c1ivpig"`, `clearCache: "do_not_clear"`).

- [ ] **Step 3: Inspect Deploy #1 logs & verify live site + edge Nginx `/static/` parity**

Query Render build and deploy logs (`render logs --resources srv-cg4vrp7dvk4n2c1ivpig --start <DEPLOY_START> --end <DEPLOY_END> --direction forward --limit 1000 --output text`) and verify:
- Build-time `psycopg2`, `maxminddb`, `lxml`, `cryptography`, `bcrypt`, `nacl`, `grpc`, `PIL.features` (`freetype2`, `webp`, `jpg`, `zlib`, `libtiff`), `ffmpeg`, and `ffprobe` smoke check passes.
- `manage.py collectstatic --noinput --ignore "*.map"` completes in `< 15s`.
- `preDeployCommand` logs `[pre-deploy] Running Django migrations...`, `[pre-deploy] Django migrations complete; running static sync...`, `[static-sync] OK static-sync@EDGE_PROXY_IP`, `[static-sync] OK static-sync@FILES_HOST_IP`, and `[static-sync] All 2 target(s) synced successfully.`
- Gunicorn logs 4 workers booting (`Booting worker with pid: ...` × 4) on `http://0.0.0.0:10000`.

Verify live responses in PowerShell:

```powershell
curl.exe -sSI https://www.le-francais.online/
curl.exe -sSI -H "Accept-Encoding: gzip" https://www.le-francais.online/static/conjugation/js/conjugation-sw.js
```

Expected: Both return `HTTP/2 200`; `conjugation-sw.js` returns `X-Static-Source: edge-1`, `Content-Encoding: gzip`, `Cache-Control: public, max-age=300`, and `Service-Worker-Allowed: /`.

- [ ] **Step 4: Trigger Deploy #2 (Warm-Cache Verification) and measure deploy time**

Trigger a second deploy via `render:trigger_deploy` (`serviceId: "srv-cg4vrp7dvk4n2c1ivpig"`, `clearCache: "do_not_clear"`) and inspect `render deploys list srv-cg4vrp7dvk4n2c1ivpig --output json` and `render logs --type build`:

Expected:
- `geoip`, `builder` `/opt/venv` (`pip install` + `pypatch`), and `runner` `apt-get` layers report `CACHED`.
- Total deploy wall time (`finishedAt - startedAt`) is **~1m 25s – 1m 50s** (`< 135s`, down from baseline `513s / 8m 33s`).
