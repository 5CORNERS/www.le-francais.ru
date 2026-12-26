# Render-to-Proxy Static Asset Sync & Edge Serving — Design Specification

> **Public copy.** Addresses, accounts, IDs and private paths are replaced by placeholders in capitals, and security configuration is removed.

**Date:** 2026-12-14
**Status:** Implemented & Verified in Production
**Predecessor:**
- `docs\superpowers\specs\2026-12-11-online-server-migration-design.md`

---

## 1. Purpose, Scope & Non-Goals

### 1.1 Goals
1. **Automatically sync Django `STATIC_ROOT` (`/app/staticfiles/`) during every production Render deploy** for both web applications:
   - `courses-le-francais` (`srv-cu2j245ds78s73dtts20`, repo `COURSES_REPO`, branch `master`, Render `starter` plan, upstream `courses-le-francais.onrender.com`).
   - `le-francais` (`hidden-refuge-27954` / `srv-cg4vrp7dvk4n2c1ivpig`, repo `5CORNERS/www.le-francais.ru`, branch `render`, Render `standard` plan, upstream `hidden-refuge-27954.onrender.com`).
2. **Push static files in parallel over locked-down SSH (`restricted rsync`) to both reverse-proxy tiers:**
   - **Tier 1 Edge Relay:** `pay-le-francais-proxy` (`EDGE_PROXY_IP`, Ubuntu 26.04 LTS `resolute`, Nginx 1.28, 15 GB SSD / ~9.9 GB free).
   - **Tier 2 Origin Proxy & Media Server:** `files-le-francais-online` (`FILES_HOST_IP`, Ubuntu 26.04.1 LTS `resolute`, Nginx 1.28.3, 193 GB SSD / ~141 GB free).
3. **Serve `/static/` directly from local SSD on both Nginx tiers** (`sendfile on; gzip_static on;`) with full WhiteNoise header parity and a two-tier `try_files` fallback chain (`EDGE_PROXY_IP` -> `FILES_HOST_IP` -> Render WhiteNoise), eliminating transatlantic Oregon cache misses and 60-minute `RENDER_CACHE` evictions while guaranteeing zero `404` responses.
4. **Enforce fail-closed deploy semantics strictly in Render's `preDeployCommand`:**
   - If static sync to either VPS fails after bounded retries on a production deploy, `preDeployCommand` exits `1`, aborting the Render deploy cleanly while keeping the currently running container live.
   - Static sync never runs during routine container restarts, Render Cron Jobs (`le-francais-cron-*`), `le-francais-payment-test`, or automatic PR Previews.

### 1.2 Explicit Non-Goals
- **Media, SCORM, and `files.le-francais.online` Media Tree:** AWS S3 `/media/` buckets (`courses-le-francais` and `le-francais`), Django's `/scorm-media/` proxy in `courses-le-francais`, and the `37 GB` `/var/www/files.le-francais.online` tree (with `pysftp` `UPLOAD_USER` uploads and Nginx `njs` audio entitlement) remain untouched.
- **Legacy `.ru` Redirector & Payment Webhooks (`OLD_HOST_IP`):** FirstVDS (`files-le-francais-ru`) only performs `301` redirects to `.le-francais.online` and payment/API webhook pass-throughs and is out of scope.
- **Render Blueprint YAML Files (`render.yaml`):** Both `courses-le-francais\render.yaml` and `le-francais\render.yaml` are intentionally **not modified**. In `courses-le-francais`, Render Blueprint `RENDER_ID` has `autoSync: true` watching `render.yaml` on `master`, where `render.yaml` still lists legacy `plan: free` while the live service (`srv-cu2j245ds78s73dtts20`) runs on `starter` and database (`RENDER_ID`) runs on `basic_256mb`. Leaving `render.yaml` untouched prevents unintended plan downgrades.

---

## 2. Global Constraints & Technical Decisions

- **Pure-Stdlib Python Sync Script (`bin/sync_static.py`) Instead of `.sh`:**
  - Both production containers are Python runtimes (`courses-le-francais`: Python `3.12` via `/app/.venv/bin/python`; `le-francais`: Python `3.9.16` via `/app/.heroku/python/bin/python3`).
  - Implementing the sync entrypoint as `bin/sync_static.py` using only Python 3.7-compatible standard library modules (`base64`, `concurrent.futures`, `os`, `shutil`, `subprocess`, `sys`, `tempfile`, `time`) avoids introducing `.sh` scripts (per workspace rules and `AGENTS.md`), satisfies `le-francais` Python `3.7.16` local compatibility (`AGENTS.md` §5.1: no `:=` walrus operator, no `match/case`, no positional-only `/`, no PEP 585 built-in generic annotations like `list[str]`), is completely immune to `CRLF`/`LF` line-ending differences across Windows and Linux, and enables direct `unittest` TDD on Windows PowerShell.
- **Combined Footprint & Retention Bound:**
  - Raw static assets are ~10 MB in `courses-le-francais` and ~56 MB in `le-francais` (< 200 MB combined with WhiteNoise `CompressedManifestStaticFilesStorage` hashed, `.gz`, and `.br` copies). Manifest-based daily pruning caps total storage under ~300 MB indefinitely across both apps — well within `EDGE_PROXY_IP`'s 9.9 GB free space.
- **`courses-le-francais` Deployment Config Tests:**
  - Modifications to `courses-le-francais\Dockerfile` must preserve all assertions in `wagtail_tiptap\tests\test_deployment_config.py` (`uv sync --locked`, no `ffmpeg`, `FROM node:26-alpine AS node-builder`).
- **Nginx Module Baseline (Verified on Both VPSes):**
  - Both `EDGE_PROXY_IP` and `FILES_HOST_IP` run Ubuntu `26.04` LTS (`resolute`) with OpenSSL `3.5.5` and Nginx `1.28` with `http_gzip_static_module` statically compiled into `/usr/sbin/nginx`.
- **Line Endings, Secrets & Git Rules:**
  - Local repo files on Windows: UTF-8 (no BOM) with `CRLF` (`\r\n`).
  - Remote Linux configuration files uploaded to `EDGE_PROXY_IP` and `FILES_HOST_IP`: UTF-8 (no BOM) with `LF` (`\n`).
  - Never commit or stage local changes without explicit user instruction (`le-francais\AGENTS.md` §5.5).
  - Never commit, print, or log raw SSH private keys or high-entropy secrets in repositories, docs, or transcripts.

---

## 3. Architecture & Component Design

```mermaid
flowchart LR
    subgraph RENDER["Render.com (Oregon)"]
        C_PRE["courses-le-francais\npreDeployCommand: python /app/bin/sync_static.py"]
        L_PRE["hidden-refuge-27954 (le-francais)\npreDeployCommand: /app/.heroku/python/bin/python3 /app/bin/sync_static.py"]
        C_WEB["courses-le-francais Web\n(WhiteNoise fallback)"]
        L_WEB["hidden-refuge-27954 Web\n(WhiteNoise fallback)"]
    end

    subgraph T1["Tier 1: pay-le-francais-proxy (EDGE_PROXY_IP)"]
        T1_SSH["restricted rsync\n(/var/www/static/{courses,le-francais})"]
        T1_NGX["Nginx 1.28 (TLS 1.3 + H3)\nlocation ^~ /static/ -> local SSD + gzip_static\nX-Static-Source: edge-1"]
        T1_PRUNE["static-prune.timer (daily)\nRetains union of latest 10 manifests"]
    end

    subgraph T2["Tier 2: files-le-francais-online (FILES_HOST_IP)"]
        T2_SSH["restricted rsync\n(/var/www/static/{courses,le-francais})"]
        T2_NGX["Nginx 1.28.3 (TLS 1.3 + H3)\nlocation ^~ /static/ -> local SSD + gzip_static\nX-Static-Source: edge-2"]
        T2_PRUNE["static-prune.timer (daily)\nRetains union of latest 10 manifests"]
    end

    USER["Browser\n(www & courses.le-francais.online)"]

    C_PRE -->|"Parallel SSH/rsync\n(courses Ed25519 key)"| T1_SSH
    C_PRE -->|"Parallel SSH/rsync\n(courses Ed25519 key)"| T2_SSH
    L_PRE -->|"Parallel SSH/rsync\n(le-francais Ed25519 key)"| T1_SSH
    L_PRE -->|"Parallel SSH/rsync\n(le-francais Ed25519 key)"| T2_SSH

    USER -->|"HTTPS / HTTP3"| T1_NGX
    T1_NGX -->|"try_files miss\n(@contabo_*_static)"| T2_NGX
    T2_NGX -->|"try_files miss\n(@render_courses_static + RENDER_CACHE)"| C_WEB
    T2_NGX -->|"try_files miss\n(@render_main_static + RENDER_CACHE)"| L_WEB
```

### 3.1 VPS Account, SSH Hardening, & Directory Layout

Applied identically on **both** `EDGE_PROXY_IP` (`pay-le-francais-proxy`) and `FILES_HOST_IP` (`files-le-francais-online`):

1. **Packages:**
   - Ensure `rsync` is installed (`apt-get update && apt-get install -y rsync` on `EDGE_PROXY_IP`; `FILES_HOST_IP` already has it).
2. **Dedicated system account:** *(Removed from the public copy: account configuration.)*
3. **Filesystem Layout & `root` Symlink Wrappers:**
   - Writable app sync directories owned by `static-sync:www-data` (`0755`):
     - `/var/www/static/courses`
     - `/var/www/static/le-francais`
   - Read-only Nginx `root` wrapper directories owned by `root:root` (`0755`):
     - `/var/www/static/courses-root/static` -> symlink to `/var/www/static/courses`
     - `/var/www/static/le-francais-root/static` -> symlink to `/var/www/static/le-francais`
   - Using `root /var/www/static/<app>-root;` maps `/static/<path>` directly to `/var/www/static/<app>/<path>` while avoiding Nginx `alias` + `try_files` path-resolution quirks.
4. **Per-app keys and SSH restrictions:** *(Removed from the public copy: key and SSH configuration.)*

### 3.2 Render Dockerfiles, Environment Variables, & `bin/sync_static.py`

1. **Dockerfile Updates:**
   - **`PROJECTS_DIR\courses-le-francais\Dockerfile`:**
     - In the Python 3.12 runtime stage, install `rsync` and `openssh-client`:
       ```dockerfile
       RUN apt-get update && \
           apt-get install -y --no-install-recommends rsync openssh-client && \
           rm -rf /var/lib/apt/lists/*
       ```
     - `bin/sync_static.py` is copied into `/app/bin/sync_static.py` by the existing `COPY . /app/`.
     - Render **Pre-Deploy Command** on `srv-cu2j245ds78s73dtts20`:
       `python /app/bin/sync_static.py`
   - **`PROJECTS_DIR\le-francais\Dockerfile`:**
     - In Stage 2 (`FROM ghcr.io/renderinc/heroku-app-runner:${HEROKU_STACK} AS runner`), explicitly switch to `USER root`, install `rsync` and `openssh-client`, and then proceed with the existing `COPY --from=builder --chown=1000:1000 ...` and `USER 1000:1000`:
       ```dockerfile
       FROM ghcr.io/renderinc/heroku-app-runner:${HEROKU_STACK} AS runner
       USER root
       RUN apt-get update && \
           apt-get install -y --no-install-recommends rsync openssh-client && \
           rm -rf /var/lib/apt/lists/*
       ```
     - `bin/sync_static.py` is copied into `/app/bin/sync_static.py` (owned by `1000:1000`).
     - Render **Pre-Deploy Command** on `srv-cg4vrp7dvk4n2c1ivpig`:
       `/app/.heroku/python/bin/python3 /app/bin/sync_static.py`
       *(Matches the explicit Heroku Python binary path used by all working Render Cron Jobs on `le-francais`.)*

2. **Render Environment Variables:**
   Configured via Render MCP (`update_environment_variables` with `deploy: false` before deploying code):

   | Variable | `courses-le-francais` (`srv-cu2j245ds78s73dtts20`) | `hidden-refuge-27954` (`srv-cg4vrp7dvk4n2c1ivpig`) |
   |---|---|---|
   | `STATIC_SYNC_ALLOWED_SERVICE_ID` | `srv-cu2j245ds78s73dtts20` | `srv-cg4vrp7dvk4n2c1ivpig` |
   | `STATIC_SYNC_TARGETS` | `static-sync@EDGE_PROXY_IP,static-sync@FILES_HOST_IP` | `static-sync@EDGE_PROXY_IP,static-sync@FILES_HOST_IP` |
   | `STATIC_SYNC_SSH_KEY_B64` | Base64 of `courses` Ed25519 private key | Base64 of `le-francais` Ed25519 private key |
   | `STATIC_SYNC_KNOWN_HOSTS_B64` | Base64 of pinned `ssh-ed25519` host keys (`EDGE_PROXY_IP`, `FILES_HOST_IP`) | Base64 of pinned `ssh-ed25519` host keys (`EDGE_PROXY_IP`, `FILES_HOST_IP`) |

3. **`bin/sync_static.py` Execution Flow & Fail-Closed Error Policy:**
   Shared Python 3.7+ stdlib implementation in both repos:
   1. **Non-production skip guards (exit `0`):**
      - If `os.environ.get("IS_PULL_REQUEST", "").strip().lower() == "true"`: log skip notice and exit `0`.
      - If `RENDER_SERVICE_ID` is non-empty and `STATIC_SYNC_ALLOWED_SERVICE_ID` is non-empty and `RENDER_SERVICE_ID != STATIC_SYNC_ALLOWED_SERVICE_ID`: log skip notice (covers cloned PR preview services and staging forks) and exit `0`.
   2. **Production config validation (fail-closed, exit `1`):**
      - Require `STATIC_SYNC_ALLOWED_SERVICE_ID` to be set and match `RENDER_SERVICE_ID` (unless `STATIC_SYNC_FORCE == "1"` for explicit manual runs).
      - Require non-empty `STATIC_SYNC_TARGETS`, `STATIC_SYNC_SSH_KEY_B64`, and `STATIC_SYNC_KNOWN_HOSTS_B64`.
      - Verify source directory (`STATIC_SYNC_SOURCE_DIR`, default `/app/staticfiles`) exists and contains `staticfiles.json`.
      - Any missing variable, invalid base64 payload, or missing `staticfiles.json` logs an error to `stderr` and exits `1`.
   3. **Deploy manifest creation:**
      - Walk `STATIC_ROOT`, gather all relative POSIX file paths excluding `.deploy-manifests/*`, sort deterministically, and write `<STATIC_ROOT>/.deploy-manifests/<unix_ts>-<short_commit>.txt` (`0644`, where `<short_commit>` is the first 12 chars of `RENDER_GIT_COMMIT` or `"manual"`).
   4. **Ephemeral RAM-backed credentials:**
      - Create a `0700` temporary directory under `/dev/shm` when available (falling back to OS temp dir on platforms without `/dev/shm`, such as Windows unit tests).
      - Write decoded `id_ed25519` (`0600`, ensuring trailing `\n`) and decoded `known_hosts` (`0600`).
      - Wrap execution in `try ... finally: shutil.rmtree(tmp_dir, ignore_errors=True)` so key material never persists on disk.
   5. **Parallel `rsync` with bounded retries:**
      - Execute one worker per target in `STATIC_SYNC_TARGETS` concurrently via `concurrent.futures.ThreadPoolExecutor`:
        ```text
        rsync -rtz --chmod=Du=rwx,Dgo=rx,Fu=rw,Fgo=r --timeout=60 \
          -e "ssh -i <key> -o UserKnownHostsFile=<kh> -o StrictHostKeyChecking=yes -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=10" \
          <STATIC_ROOT>/ <target>:
        ```
      - Retry each target up to `3` attempts with `5s` and `10s` backoff between retries to absorb transient transatlantic TCP packet loss.
      - Collect results for all targets. If **any** target fails all 3 attempts, print captured `stdout`/`stderr` for each failed target and exit `1` (aborting the Render deploy before traffic shifts). Exit `0` only when **every** target succeeds.

### 3.3 Manifest-Based Garbage Collection on Both VPSes

Installed identically on both `EDGE_PROXY_IP` and `FILES_HOST_IP`:

- **Script:** `/usr/local/sbin/prune-static-manifests.py` (`root:root`, `0755`, Python 3).
- **Algorithm (per app root in `/var/www/static/courses`, `/var/www/static/le-francais`):**
  1. Scan `.deploy-manifests/*.txt`, sorted lexicographically descending (newest `<unix_ts>-<sha>.txt` first).
  2. If `<= 10` manifests exist, log and exit without deleting anything (safe initial bootstrap).
  3. Keep the newest `10` manifest files; build `protected_paths` as the **union** of every relative path listed in those `10` manifests (validating normalized relative paths with no `..` traversal), plus the `10` retained manifest files themselves.
  4. Walk the app root; skip any file in `protected_paths` or with `mtime` within the last `24` hours (`time.time() - mtime < 86400`). Unlink remaining orphaned files (including manifests older than the latest `10`).
  5. Remove empty subdirectories bottom-up (never removing the app root or `.deploy-manifests`).
- **Systemd Units:**
  - `/etc/systemd/system/static-prune.service` (`Type=oneshot`, `ExecStart=/usr/bin/python3 /usr/local/sbin/prune-static-manifests.py`).
  - `/etc/systemd/system/static-prune.timer` (`OnCalendar=daily`, `RandomizedDelaySec=15m`, `Persistent=true`).

### 3.4 Nginx Static Serving, Header Parity, & Two-Tier Fallback Chain

1. **Shared Header Maps (`/etc/nginx/conf.d/static-maps.conf` on both `EDGE_PROXY_IP` and `FILES_HOST_IP`):**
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
   - Files matching Django `ManifestStaticFilesStorage`'s 12-hex-character hash receive 1-year immutable caching (`public, max-age=31536000, immutable`).
   - Unhashed static files (such as `/static/conjugation/js/conjugation-sw.js` and favicons) receive `public, max-age=300` so updates propagate within 5 minutes.
   - Because Nginx omits `add_header` entirely when its value variable evaluates to `""`, `add_header Service-Worker-Allowed $sw_allowed_header always;` emits `Service-Worker-Allowed: /` strictly on `.js` responses on `www.le-francais.online` (preserving `le_francais\settings\production.py`'s `WHITENOISE_ADD_HEADERS_FUNCTION`, required by `conjugation/static/conjugation/js/conjugation.js` registering `/static/conjugation/js/conjugation-sw.js` with `{ scope: '/conjugaison/' }`).
   - Because Nginx drops outer `server`-level `add_header` directives whenever a `location` defines any `add_header` of its own, every `location ^~ /static/` explicitly repeats `add_header Alt-Svc 'h3=":443"; ma=86400' always;`.

2. **Tier 1 (`EDGE_PROXY_IP` — `pay-le-francais-proxy`):**
   - In `/etc/nginx/sites-available/courses.le-francais.online.conf` (`443` server block):
     ```nginx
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
     ```
   - In `/etc/nginx/sites-available/le-francais.online.conf` (`www.le-francais.online` `443` server block):
     - Same `location ^~ /static/.deploy-manifests/ { return 404; }`.
     - `location ^~ /static/` uses `root /var/www/static/le-francais-root;`, `gzip_static on;`, `try_files $uri @contabo_www_static;`, `add_header Cache-Control $static_cache_control always;`, `add_header Service-Worker-Allowed $sw_allowed_header always;`, `add_header Alt-Svc 'h3=":443"; ma=86400' always;`, `add_header X-Static-Source "edge-1" always;`.
     - `location @contabo_www_static` proxies to `https://contabo_www_https` (`proxy_ssl_name www.le-francais.online;`) with the same TLS 1.3 keepalive settings.

3. **Tier 2 (`FILES_HOST_IP` — `files-le-francais-online`):**
   - In `/etc/nginx/sites-available/courses.le-francais.online.conf` (`443` server block):
     - `location ^~ /static/.deploy-manifests/ { return 404; }`
     - `location ^~ /static/` uses `root /var/www/static/courses-root;`, `gzip_static on;`, `try_files $uri @render_courses_static;`, `add_header Cache-Control $static_cache_control always;`, `add_header Alt-Svc 'h3=":443"; ma=86400' always;`, `add_header X-Static-Source "edge-2" always;` (naturally exempt from `limit_req zone=ddos_limit`, which only applies in `location /`).
     - `location @render_courses_static` proxies to `https://render_courses` (`Host courses-le-francais.onrender.com`) preserving `proxy_cache RENDER_CACHE`, `proxy_cache_use_stale`, `X-Proxy-Cache`, and `Alt-Svc`.
   - In `/etc/nginx/sites-available/le-francais.online.conf` (`www.le-francais.online` `443` server block):
     - `location ^~ /static/.deploy-manifests/ { return 404; }`
     - `location ^~ /static/` uses `root /var/www/static/le-francais-root;`, `gzip_static on;`, `try_files $uri @render_main_static;`, `add_header Cache-Control $static_cache_control always;`, `add_header Service-Worker-Allowed $sw_allowed_header always;`, `add_header Alt-Svc 'h3=":443"; ma=86400' always;`, `add_header X-Static-Source "edge-2" always;`.
     - `location @render_main_static` proxies to `https://render_main` (`Host hidden-refuge-27954.onrender.com`) preserving `proxy_cache RENDER_CACHE`, `proxy_cache_use_stale`, `X-Proxy-Cache`, and `Alt-Svc`.

---

## 4. Testing, Zero-Downtime Rollout Order, & Rollback Plan

### 4.1 Automated Unit Tests (TDD in Both Repos)
- **`bin/sync_static.py` unit tests** (executed on Windows PowerShell via `& ".\.venv\Scripts\python.exe" manage.py test` in `courses-le-francais` and `tools\bin\micromamba.exe run -p tools\env python manage.py test` in `le-francais`):
  1. `IS_PULL_REQUEST=true` exits `0` without invoking `rsync`.
  2. `RENDER_SERVICE_ID != STATIC_SYNC_ALLOWED_SERVICE_ID` exits `0` without invoking `rsync`.
  3. Production service ID with missing `STATIC_SYNC_SSH_KEY_B64`, `STATIC_SYNC_KNOWN_HOSTS_B64`, `STATIC_SYNC_TARGETS`, or missing `staticfiles.json` fails closed (`exit 1`).
  4. Deterministic `.deploy-manifests/<unix_ts>-<short_sha>.txt` generation excludes `.deploy-manifests/*` itself and normalizes POSIX slashes.
  5. Ephemeral key directory is deleted even when `rsync` raises or fails.
  6. Transient `rsync` error on attempt 1 recovers on attempt 2 and exits `0`.
  7. Persistent failure on **one** of two targets after 3 retries fails closed (`exit 1`).
- **Dockerfile config tests:**
  - Extend `courses-le-francais\wagtail_tiptap\tests\test_deployment_config.py` (and add equivalent test in `le-francais`) asserting `rsync` and `openssh-client` installation in runtime stage and presence of `bin/sync_static.py`.
- **`prune-static-manifests.py` unit tests:**
  - `<= 10` manifests leaves all files untouched.
  - `> 10` manifests retains the union of files referenced by the latest 10 manifests plus any file with `mtime < 24h`, unlinks older unreferenced files and manifests beyond index 10, and cleans empty directories.

### 4.2 Zero-Downtime Rollout Sequence
1. **Provision Tier 2 (`FILES_HOST_IP`) and Tier 1 (`EDGE_PROXY_IP`) first:**
   - Install `rsync` on `EDGE_PROXY_IP`.
   - Create the sync account, directories, symlinks and per-app keys.
   - Install `/usr/local/sbin/prune-static-manifests.py` and enable `static-prune.timer`.
   - Timestamp-backup existing Nginx vhosts (`.bak.YYYYMMDDHHMMSS`), deploy `/etc/nginx/conf.d/static-maps.conf` and updated vhosts, run `nginx -t && systemctl reload nginx`.
   - **Pre-sync fallback verification:** While `/var/www/static/{courses,le-francais}` are still empty, fetch live `/static/` assets on both `www.le-francais.online` and `courses.le-francais.online` and confirm HTTP `200` served via `@contabo_*_static` -> `@render_*_static` (`X-Proxy-Cache` present, zero `404`s).
2. **Configure Render Environment Variables (`deploy: false`):**
   - Set `STATIC_SYNC_ALLOWED_SERVICE_ID`, `STATIC_SYNC_TARGETS`, `STATIC_SYNC_SSH_KEY_B64`, and `STATIC_SYNC_KNOWN_HOSTS_B64` on `srv-cu2j245ds78s73dtts20` and `srv-cg4vrp7dvk4n2c1ivpig` via `render:update_environment_variables` (`deploy: false`).
3. **Ship Repo Changes & Enable `Pre-Deploy Command`:**
   - Commit and push `Dockerfile`, `bin/sync_static.py`, and unit tests to `courses-le-francais` (`master`) and `le-francais` (`render`).
   - Set **Pre-Deploy Command** in Render Dashboard:
     - `courses-le-francais`: `python /app/bin/sync_static.py`
     - `hidden-refuge-27954`: `/app/.heroku/python/bin/python3 /app/bin/sync_static.py`
   - Trigger deploys on both Render services and verify `preDeployCommand` completes cleanly in deploy logs.
4. **Post-Deploy End-to-End Verification:**
   - Confirm files and `.deploy-manifests/*.txt` exist under `/var/www/static/{courses,le-francais}` on both `EDGE_PROXY_IP` and `FILES_HOST_IP`.
   - Confirm public HTTPS requests to `www.le-francais.online` and `courses.le-francais.online` return:
     - `X-Static-Source: edge-1` (served directly from `EDGE_PROXY_IP`).
     - `Content-Encoding: gzip` on compressible JS/CSS assets when `Accept-Encoding: gzip` is sent (served via `gzip_static`).
     - `Cache-Control: public, max-age=31536000, immutable` on hashed bundles and `Cache-Control: public, max-age=300` on unhashed files.
     - `Service-Worker-Allowed: /` on `https://www.le-francais.online/static/conjugation/js/conjugation-sw.js` (and absent on non-JS files such as CSS/images).
     - `Alt-Svc: h3=":443"; ma=86400` preserved.
     - HTTP `404` on `/static/.deploy-manifests/` on both domains.
   - Confirm direct HTTPS requests resolved to `FILES_HOST_IP` return `X-Static-Source: edge-2` with identical headers.

### 4.3 Rollback Plan (< 60 Seconds)
1. Restore the timestamped `.bak` Nginx vhost configs on `EDGE_PROXY_IP` and `FILES_HOST_IP`, remove `/etc/nginx/conf.d/static-maps.conf`, and run `nginx -t && systemctl reload nginx` (traffic immediately reverts to `RENDER_CACHE` + Render WhiteNoise).
2. Clear **Pre-Deploy Command** on `courses-le-francais` and `hidden-refuge-27954` in the Render Dashboard so subsequent deploys skip `bin/sync_static.py`.
