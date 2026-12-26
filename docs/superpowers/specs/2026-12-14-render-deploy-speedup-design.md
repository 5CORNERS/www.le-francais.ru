# Render Build & Deploy Speedup — Design Specification

> **Public copy.** Addresses, accounts, IDs and private paths are replaced by placeholders in capitals, and security configuration is removed.

**Date:** 2026-12-14
**Status:** Proposed (Awaiting Review)
**Predecessor:**
- `docs\superpowers\specs\2026-12-14-proxy-static-sync-design.md`

---

## 1. Purpose, Empirical Baseline & Scope

### 1.1 Empirical Baseline (`RENDER_ID`, 2026-12-14)

Every full deploy of `hidden-refuge-27954` (`srv-cg4vrp7dvk4n2c1ivpig`, branch `render`, `"buildPlan": "starter"`, `"plan": "standard"`) takes **8m 20s – 9m 25s**. Profiled from Render build and deploy logs for `RENDER_ID` (`17:46:03Z` → `17:54:36Z`, **513s / 8m 33s**):

| Phase | Wall Duration | Share | Observed Root Cause |
|---|---:|---:|---|
| 1. Queue, Git clone & Docker context | 12s | 2% | Queue (5s), `git clone` + checkout (6s), context load + `ONBUILD COPY . /app/` (1s) |
| 2. MaxMind PPA + `apt-get` + `geoipupdate` (`#10`–`#12`) | 27s | 5% | Two `apt-get update` passes, `software-properties-common`, Launchpad `ppa:maxmind/ppa`, `geoipupdate` — **uncached on every commit** due to `ONBUILD COPY . /app/` |
| 3. FFmpeg download & unpack (`#13`) | 16s | 3% | Downloads 100+ MB `ffmpeg-master-latest-linux64-gpl.tar.xz` from GitHub, runs `xz -t` twice, extracts — **uncached on every commit** |
| 4. Heroku Python buildpack (`#14a`) | 102s | 20% | Cold-installs Python 3.9.16 + SQLite3 (20s), clones 6 GitHub repos (16s), downloads PyPI deps (24s), builds 26 `setup.py` wheels including C-compiling `psycopg2` (6s) and `Pillow 5.4.1` (16s) — **uncached on every commit** |
| 5. `manage.py collectstatic --noinput` (`#14b`) | 202s | 40% | Single-threaded WhiteNoise `CompressedManifestStaticFilesStorage` runs **Brotli quality-11 + Gzip level-9** on both unhashed and hashed copies of 1,375 files (~94 MB total, including 41.6 MB of doubled `.map` source maps) |
| 6. `bin/post_compile` (`#14c`) | 27s | 5% | Downloads 37.8 MB `Pillow-6.2.2.tar.gz`, **C-compiles Pillow a second time (19s)** & uninstalls `Pillow 5.4.1`, patches Wagtail, runs build-time `manage.py migrate` (4s) |
| 7. CA bundle + runner `COPY` + image push (`#15`–`#22`) | 18s | 4% | Generates `combined_ca.pem`, copies `/app` + `ffmpeg`, pushes runner layers |
| 8. BuildKit registry cache export (`#23`) | 37s (43.3s task) | 7% | Exports giant invalidated `builder` layer cache to Render registry that can never hit on the next commit |
| 9. Pre-deploy static sync (`sync_static.py`) | 39s | 8% | Pre-deploy container lifecycle (~12s) + parallel `rsync -rtz` of `/app/staticfiles` (including `.br` and `.map` duplicates) to 2 edge Nginx proxies (~27s) |
| 10. Live container rollout & Gunicorn startup | 31s | 6% | Container schedule, 4 Gunicorn sync workers boot, port check |
| **Total** | **513s (8m 33s)** | **100%** | |

### 1.2 Goals

1. **Replace `heroku-app-builder` / `heroku-app-runner` with a native multi-stage `python:3.9.25-slim-bookworm` `Dockerfile`** plus `.dockerignore` so OS packages, `geoipupdate` `.mmdb` databases, `ffmpeg`, and the `/opt/venv` Python virtualenv stay cached across code, template, and static commits.
2. **Eliminate the 3m 22s `collectstatic` bottleneck** by disabling unused Brotli quality-11 precompression (both Tier-1 `EDGE_PROXY_IP` and Tier-2 `FILES_HOST_IP` Nginx edge proxies use `gzip_static on;` exclusively), excluding `.map` source maps from `collectstatic`, and extending `WHITENOISE_SKIP_COMPRESS_EXTENSIONS` for already-compressed/binary formats.
3. **Make `docker build` 100% database-free** by removing `ARG DATABASE_URL` / `ARG EMAIL_URL` and moving `python manage.py migrate --noinput` into a fail-closed, PR-preview-guarded pre-deploy orchestrator (`bin/pre_deploy.py`) that runs migrations before `bin/sync_static.py`.
4. **Target deploy times:**
   - First deploy (populates new `geoip`, `/opt/venv`, and `runner` cache layers once): **~3.5 – 4 minutes**.
   - Subsequent code/template/static deploys (warm Docker layer cache): **~1m 25s – 1m 50s** (~5× faster than baseline).

### 1.3 Explicit Non-Goals

- **Render Blueprint YAML (`render.yaml`):** Do **not** modify `render.yaml`.
- **Render Cron Job Commands (`crn-*`):** Do **not** alter `dockerCommand` settings on any of the 5 Render Cron Jobs; preserve backward-compatible paths inside the container image instead.
- **Edge Nginx Proxies (`EDGE_PROXY_IP`, `FILES_HOST_IP`):** Do **not** modify Nginx vhosts, rsync access rules, or `prune-static-manifests.py`.
- **Python Dependency Pins (`requirements.txt`):** Do **not** alter package versions in `requirements.txt` (preserving exact production dependency parity with Wagtail 2.1 / Django 1.11.29).

---

## 2. Global Constraints & Compatibility Invariants

- **Local Python `3.7.16` Compatibility (`AGENTS.md` §5.1):** All new or modified repository Python files (`le_francais\storage.py`, `bin\pre_deploy.py`, unit tests) MUST use strictly Python 3.7-compatible syntax (no `:=`, no `match/case`, no positional-only `/`, no PEP 585 built-in generic annotations like `list[str]`) and run locally via Micromamba:
  `$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"; tools\bin\micromamba.exe run -p tools\env python manage.py test ...`
- **Production Base Image (`python:3.9.25-slim-bookworm`):** Production runs Python `3.9.16` (`runtime.txt`). `python:3.9.16-slim-bookworm` does not exist on Docker Hub (Bookworm tags started at `3.9.17`); therefore all Dockerfile stages use `python:3.9.25-slim-bookworm`.
- **`/app/.heroku/python/bin/python3` Path Compatibility:** `preDeployCommand`, 3 Render Cron Jobs (`RENDER_ID`, `RENDER_ID`, `RENDER_ID`), `bin/cull_logs.sh`, and `bin/send_auto_messages.sh` invoke `/app/.heroku/python/bin/python3` directly. The `runner` stage MUST symlink `/app/.heroku/python/bin/python3` and `/app/.heroku/python/bin/python` to `/opt/venv/bin/python3`.
- **UID/GID `1000:1000` `/etc/passwd` Entry:** OpenSSH (`ssh`, invoked by `rsync` in `bin/sync_static.py`) calls `getpwuid(getuid())` and aborts with `No user exists for uid 1000` if UID `1000` lacks an `/etc/passwd` entry. The `runner` stage MUST create `groupadd -g 1000 appuser && useradd -m -u 1000 -g 1000 -s /bin/bash appuser` before switching to `USER 1000:1000`.
- **Existing `Dockerfile` Test Invariant (`home/test_sync_static.py:236-248`):** `test_dockerfile_runner_stage_installs_rsync_and_ssh_before_nonroot_user` asserts exact substring ordering inside `Dockerfile`: `AS runner`, followed by `USER root` before both `rsync` and `openssh-client`, both before `USER 1000:1000`.
- **Cron Job `dockerCommand` & Gunicorn Concurrency:**
  - Leave `ENTRYPOINT` unset and put `CMD ["gunicorn", "le_francais.wsgi", "--log-file", "-"]` so Render Cron Jobs passing `dockerCommand` strings execute directly instead of passing them as arguments to `gunicorn`.
  - Set `ENV PORT=10000 WEB_CONCURRENCY=4 FORWARDED_ALLOW_IPS="*" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1` in `runner` to preserve the 4-worker concurrency previously computed by Heroku's `.profile.d/WEB_CONCURRENCY.sh` on the 2 GB `standard` plan (Render Dashboard env vars override `Dockerfile` defaults if ever tuned).
- **Render Secret Files Preservation:** Render injects gitignored Secret Files (`GeoIP.conf`, `le_francais.pem`, `courses_public.pem`) into the build context and `/app` working directory. `.dockerignore` MUST NOT ignore `GeoIP.conf` or `*.pem`.
- **Line Endings & Git Rules:** All local repo files MUST use UTF-8 (no BOM) with `CRLF` (`\r\n`) line endings. Never stage, commit, or push changes without explicit user instruction (`AGENTS.md` §5.5).

---

## 3. Architecture & Component Design

```mermaid
flowchart LR
    subgraph CACHED["Cached Docker Layers (0s on code commits)"]
        S1["Stage 1: geoip\n(geoipupdate 7.1.1 .deb\n+ GeoIP.conf -> /geoip)"]
        S2A["Stage 2a: builder venv\n(apt build deps + /opt/venv\n+ requirements.txt + Pillow 6.2.2\n+ wagtail_nbsp.patch)"]
        S3A["Stage 3a: runner OS\n(rsync, openssh-client, ffmpeg,\nlibpq5, Pillow runtime .so,\nappuser 1000:1000)"]
    end

    subgraph PERCOMMIT["Per-Commit Layers (~8-10s)"]
        S2B["Stage 2b: builder app\n(COPY . /app + /app/geoip\n+ generate_certs.py\n+ Gzip-only collectstatic --ignore *.map)"]
        S3B["Stage 3b: runner copy\n(COPY /opt/venv & /app,\n.heroku/python symlinks,\nC-ext & PIL smoke check)"]
    end

    subgraph PREDEPLOY["Render preDeployCommand (bin/pre_deploy.py)"]
        PD1["PR / Non-Prod Guard\n(fail-closed on prod)"]
        PD2["manage.py migrate --noinput"]
        PD3["bin/sync_static.py\n(parallel rsync to edge-1 & edge-2)"]
    end

    LIVE["Gunicorn Web\n(WEB_CONCURRENCY=4, PORT=10000)"]

    S1 --> S2B
    S2A --> S2B
    S2B --> S3B
    S3A --> S3B
    S3B --> PD1 --> PD2 --> PD3 --> LIVE
```

### 3.1 `.dockerignore`

Create `.dockerignore` at the repository root to shrink the Docker build context and prevent local/non-runtime file changes from invalidating Stage 2b (`COPY . /app`):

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

**Explicit guarantees:**
- `tools/generate_certs.py` is preserved via `!tools/generate_certs.py` while excluding `tools/bin/`, `tools/env/`, `tools/pgsql/`, `tools/data/`, `tools/mamba_root/`, and `tools/backups/`.
- `GeoIP.conf` and `*.pem` (`le_francais.pem`, `courses_public.pem`) are **never** excluded.

### 3.2 Multi-Stage `Dockerfile` (`python:3.9.25-slim-bookworm`)

#### Stage 1: `geoip` (Cached unless `Dockerfile` or `GeoIP.conf` changes)
- Base: `FROM python:3.9.25-slim-bookworm AS geoip`
- Install `ca-certificates` and `curl`, download MaxMind's pinned `https://github.com/maxmind/geoipupdate/releases/download/v7.1.1/geoipupdate_7.1.1_linux_amd64.deb` (with a 3-attempt retry loop and `curl -fsSL`), install via `dpkg -i`, and clean up `/var/lib/apt/lists/*` and `/tmp/geoipupdate.deb`.
- `COPY GeoIP.conf /etc/GeoIP.conf`
- `RUN mkdir -p /geoip && geoipupdate -v -f /etc/GeoIP.conf -d /geoip && rm -f /etc/GeoIP.conf && test -s /geoip/GeoLite2-City.mmdb`
- Removing `/etc/GeoIP.conf` in the same `RUN` layer ensures MaxMind license credentials are not retained in `/geoip` or copied to later stages.

#### Stage 2: `builder` (DB-free; Python virtualenv cached before repo `COPY`)
- Base: `FROM python:3.9.25-slim-bookworm AS builder`
- Install build dependencies (`--no-install-recommends`):
  `ca-certificates git gcc libc6-dev pkg-config libpq-dev zlib1g-dev libjpeg62-turbo-dev libfreetype-dev libwebp-dev libtiff-dev`
- Create virtualenv at `/opt/venv` (`RUN python -m venv /opt/venv`, `ENV PATH="/opt/venv/bin:$PATH"`) and pin installer tooling matching Heroku's Python 3.9.16 buildpack compatibility:
  `RUN pip install --no-cache-dir "pip==23.0.1" "setuptools==57.5.0" "wheel==0.38.4"`
  *(Required because `pip >= 24.1` rejects `unidecode 0.04.21` and `setuptools >= 58` removed `use_2to3` needed during sdist `setup.py` builds.)*
- Copy **only** `requirements.txt` and `bin/wagtail_nbsp.patch` into `/tmp/build/`:
  ```dockerfile
  COPY requirements.txt bin/wagtail_nbsp.patch /tmp/build/
  RUN pip install --no-cache-dir -r /tmp/build/requirements.txt && \
      pip install --no-cache-dir --no-dependencies django-session-header && \
      pip install --no-cache-dir "Pillow~=6.2.2" && \
      python -m pypatch.command apply /tmp/build/wagtail_nbsp.patch wagtail && \
      grep -q "form-feeds" /opt/venv/lib/python3.9/site-packages/wagtail/admin/rich_text/converters/html_to_contentstate.py && \
      rm -rf /tmp/build
  ```
  *Why two Pillow installs stay in this layer:* `wagtail==2.1` declares `Requires-Dist: Pillow (<6.0,>=4.0.0)`, so `pip` requires `Pillow==5.4.1` in `requirements.txt` followed by overriding with `Pillow~=6.2.2` (exactly matching `bin/post_compile`). Because this layer precedes `COPY . /app`, it is **`CACHED` (`0.0s`)** on every normal deploy and preserves identical package versions.
  *Why `/opt/venv` is required:* Editable `-e git+...` requirements (`pybbm`, `django-recaptcha3`) clone into `/opt/venv/src/` and `pypatch` patches `/opt/venv/lib/python3.9/site-packages/wagtail/...` in place, so copying `/opt/venv` into `runner` transfers all packages atomically. The `grep -q "form-feeds"` assertion guards against `pypatch` silently exiting `0` if a patch path is wrong.
- Application layer (per-commit):
  ```dockerfile
  WORKDIR /app
  COPY . /app
  COPY --from=geoip /geoip /app/geoip
  RUN python tools/generate_certs.py && \
      test -s /app/tinkoff_merchant/certs/combined_ca.pem && \
      DJANGO_SETTINGS_MODULE=le_francais.settings.production python manage.py collectstatic --noinput --ignore "*.map"
  ```
- **No `ARG DATABASE_URL` or `ARG EMAIL_URL`:** `docker build` has zero database access and zero database side effects.

#### Stage 3: `runner` (Slim runtime image; preserves all 6 Render services & unit test invariants)
- Base: `FROM python:3.9.25-slim-bookworm AS runner`
- Explicit `USER root` and runtime OS packages (`--no-install-recommends`):
  ```dockerfile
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
  ```
  - Installing Debian's `ffmpeg` provides both `/usr/bin/ffmpeg` and `/usr/bin/ffprobe` on `PATH` (used by `pydub.AudioSegment` in `yandex_speechkit`, `polly`, and `le_francais_dictionary/tts.py`), eliminating the uncached 100+ MB GitHub tarball download.
  - Every `-dev` library present during `Pillow` and `psycopg2` compilation in `builder` has its exact matching runtime `.so` package in `runner` (`libpq5`, `libjpeg62-turbo`, `libfreetype6`, `libwebp7`, `libwebpmux3`, `libwebpdemux2`, `libtiff6`, plus pre-installed `zlib1g`).
- Copy build artifacts, create `/app/.heroku/python/bin` compatibility symlinks, and run a build-time linkage verification check before pushing the image:
  ```dockerfile
  COPY --from=builder --chown=1000:1000 /opt/venv /opt/venv
  COPY --from=builder --chown=1000:1000 /app /app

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

### 3.3 Fast Gzip-Only Static Storage (`le_francais/storage.py` & `le_francais/settings/production.py`)

1. **`le_francais/storage.py`:** Add `GzipManifestStaticFilesStorage` alongside the existing `WhiteNoiseStaticFilesStorage`:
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
2. **`le_francais/settings/production.py`:**
   - Import `Compressor` from `whitenoise.compress`.
   - Set:
     ```python
     STATICFILES_STORAGE = 'le_francais.storage.GzipManifestStaticFilesStorage'

     WHITENOISE_SKIP_COMPRESS_EXTENSIONS = Compressor.SKIP_COMPRESS_EXTENSIONS + (
         'map', 'mp3', 'ogg', 'm4a', 'wav', 'mp4', 'webm', 'pdf', 'bcmap',
     )
     ```
   - Preserve `WHITENOISE_MAX_AGE = 31557600`, `WHITENOISE_KEEP_ONLY_HASHED_FILES = False` (required for unhashed `/static/conjugation/js/conjugation-sw.js` and favicons), and `WHITENOISE_ADD_HEADERS_FUNCTION = add_header_service_worker_allowed`.
3. **Why this is safe:**
   - Both edge Nginx proxies (`EDGE_PROXY_IP` and `FILES_HOST_IP`) serve `/static/` via `gzip_static on;` and do not use `.br` files.
   - `bin/sync_static.py` (`align_precompressed_mtimes`) iterates only over `.gz`/`.br` files present on disk and operates identically with `.gz`-only output.
   - Django `1.11.29`'s `HashedFilesMixin` only rewrites `url(...)` and `@import` inside `.css` files; zero CSS/template files reference `.map` files via `{% static %}`, so `--ignore "*.map"` succeeds cleanly under `manifest_strict = True`.

### 3.4 Fail-Closed Pre-Deploy Orchestrator (`bin/pre_deploy.py`)

Create pure-stdlib Python 3.7+ script `bin/pre_deploy.py` (invoked by Render `Pre-Deploy Command`: `/app/.heroku/python/bin/python3 /app/bin/pre_deploy.py`).

**Exported interface:**
```python
def run_pre_deploy(
    environ=None,
    runner=None,
    sync_fn=None,
    python_executable=None,
    manage_py_path=None,
):
    """Run guarded Django migrations followed by fail-closed edge static sync.

    Returns 0 on success or guarded non-production skip, 1 on any failure.
    """
```

**Execution flow:**
1. **Non-production skip guards (return `0`):**
   - If `(env.get("IS_PULL_REQUEST") or "").strip().lower() == "true"`: log `[pre-deploy] Skipping pre-deploy on Render pull-request preview.` and return `0`.
   - If `current_service_id` (`RENDER_SERVICE_ID`) and `allowed_service_id` (`STATIC_SYNC_ALLOWED_SERVICE_ID`) are both non-empty and unequal: log skip notice and return `0`. *(Prevents PR Preview clones or staging forks from migrating the production database or syncing static files.)*
2. **Production identity check (fail-closed, return `1`):**
   - Unless `(env.get("PRE_DEPLOY_FORCE") or "").strip() == "1"` or `(env.get("STATIC_SYNC_FORCE") or "").strip() == "1"`:
     - If `allowed_service_id` is empty: log error to `stderr` and return `1`.
     - If `current_service_id != allowed_service_id`: log error to `stderr` and return `1`.
3. **Database migrations (fail-closed, return `1`):**
   - Resolve `python_exe = python_executable or sys.executable` and `manage_py = manage_py_path or os.path.join(BASE_DIR, "manage.py")`.
   - Execute `exec_runner([python_exe, manage_py, "migrate", "--noinput"], check=False)` (inheriting stdout/stderr so migration logs stream live to Render's deploy console).
   - If `runner` raises an exception or returns `returncode != 0`: log `[pre-deploy] ERROR: Django migrate failed ...` to `stderr` and return `1` immediately **without** calling `sync_fn`.
4. **Edge static sync (fail-closed, return `1`):**
   - Resolve `static_sync = sync_fn` (defaulting to dynamically loading `bin/sync_static.py`'s `run_sync` from the same `bin/` directory).
   - Call `rc = int(static_sync(environ=env))` and return `rc` (`0` if all edge targets succeed, `1` if any fails).

---

## 4. Testing, Zero-Downtime Rollout & Rollback Plan

### 4.1 Automated Verification (Local TDD under Micromamba Python `3.7.16`)

1. **`home/test_gzip_static_storage.py` (new):**
   - Verifies `le_francais.settings.production.STATICFILES_STORAGE == 'le_francais.storage.GzipManifestStaticFilesStorage'`, `WHITENOISE_KEEP_ONLY_HASHED_FILES is False`, and `WHITENOISE_SKIP_COMPRESS_EXTENSIONS` includes `map`, `pdf`, `bcmap`, `mp3`, `ogg`.
   - Runs `GzipManifestStaticFilesStorage.post_process()` against a temporary static root containing `.js`, `.css`, `.map`, and `.png` files and asserts:
     - Both unhashed and hashed `.js`/`.css` files exist and have `.gz` companions.
     - **Zero** `.br` files are generated anywhere.
     - `.map` and `.png` files have neither `.gz` nor `.br` companions.
2. **`home/test_pre_deploy.py` (new):**
   - `IS_PULL_REQUEST=true` exits `0` without calling `migrate` or `sync_static`.
   - `RENDER_SERVICE_ID != STATIC_SYNC_ALLOWED_SERVICE_ID` exits `0` without calling `migrate` or `sync_static`.
   - Missing `STATIC_SYNC_ALLOWED_SERVICE_ID` or unset `RENDER_SERVICE_ID` (without force flag) fails closed (`exit 1`) without calling `migrate` or `sync_static`.
   - `PRE_DEPLOY_FORCE=1` runs `migrate` then `sync_static` in order.
   - Non-zero exit or exception from `migrate` aborts (`exit 1`) and never invokes `sync_static`.
   - Successful `migrate` + failing `sync_static` (`return 1`) exits `1`.
   - Successful `migrate` + successful `sync_static` (`return 0`) exits `0` and invokes `[python_exe, manage_py, "migrate", "--noinput"]`.
3. **Extended `home/test_sync_static.py`:**
   - Keep `test_dockerfile_runner_stage_installs_rsync_and_ssh_before_nonroot_user` passing untouched.
   - Add Dockerfile & `.dockerignore` invariant tests asserting:
     - `python:3.9.25-slim-bookworm` base image and zero `heroku-app-builder` / `heroku-app-runner` / `DATABASE_URL` references in `Dockerfile`.
     - `/app/.heroku/python/bin/python3` symlink, `appuser` UID `1000`, `WEB_CONCURRENCY`, `ffmpeg`, and absence of `ENTRYPOINT` in `runner`.
     - `.dockerignore` exists, preserves `!tools/generate_certs.py`, and does not ignore `GeoIP.conf` or `*.pem`.
4. **Local `collectstatic` benchmark:**
   - Run `collectstatic --noinput --ignore "*.map"` into a temporary `STATIC_ROOT` using `GzipManifestStaticFilesStorage` and verify zero `.br` files, zero `.map` files, valid `staticfiles.json`, and elapsed time `< 15s`.

### 4.2 Zero-Downtime Rollout Sequence

1. Create a feature branch from latest `origin/render` (`git switch -c perf/render-deploy-speedup origin/render`), implement changes via TDD, run all unit tests + CRLF/UTF-8 checks.
2. Obtain explicit user approval before staging, committing, pushing, and merging to `render` (`AGENTS.md` §5.5).
3. Update **Pre-Deploy Command** on `hidden-refuge-27954` (`srv-cg4vrp7dvk4n2c1ivpig`) to `/app/.heroku/python/bin/python3 /app/bin/pre_deploy.py` (since `autoDeploy` is `off`, there is zero race window before triggering the deploy).
4. **Deploy #1 (Cache-Warming Deploy):** Trigger deploy on `srv-cg4vrp7dvk4n2c1ivpig` and inspect logs to confirm:
   - `geoip`, `builder`, and `runner` stages build cleanly and pass the build-time C-extension + `PIL.features` + `ffmpeg`/`ffprobe` check.
   - `collectstatic --noinput --ignore "*.map"` completes in `< 15s`.
   - `preDeployCommand` executes `migrate --noinput` and `sync_static.py` cleanly against both `EDGE_PROXY_IP` and `FILES_HOST_IP`.
   - Gunicorn boots 4 workers on `0.0.0.0:10000` and live site + edge `/static/` headers (`X-Static-Source: edge-1`, `Content-Encoding: gzip`, `Service-Worker-Allowed: /` on `conjugation-sw.js`) verify HTTP `200`.
5. **Deploy #2 (Warm-Cache Verification):** Trigger a second deploy (or verify on the next code commit) and confirm `geoip`, `builder` `/opt/venv`, and `runner` `apt` layers report `CACHED` and total deploy duration is **~1m 25s – 1m 50s**.

### 4.3 Rollback Plan (< 60 Seconds)

1. Revert the merge commit on `render` (restoring the previous `Dockerfile`, `le_francais/storage.py`, and `le_francais/settings/production.py`).
2. Restore Render `Pre-Deploy Command` on `srv-cg4vrp7dvk4n2c1ivpig` to `/app/.heroku/python/bin/python3 /app/bin/sync_static.py` (or use Render Dashboard **Rollback** to the previous live deploy `RENDER_ID` immediately in < 15 seconds while reverting).
