# `.le-francais.online` & Mailboxes Migration to `files-le-francais-online` (`FILES_HOST_IP`) — Design Specification

> **Public copy.** Addresses, accounts, IDs and private paths are replaced by placeholders in capitals, and security configuration is removed.

**Date:** 2026-12-11
**Status:** Approved — Implementation Plan Ready
**Predecessors:**
- `docs\superpowers\specs\2026-12-04-online-mirror-phase1-design.md`
- `docs\superpowers\specs\2026-12-07-day-x-seo-cutover-design.md`

---

## 1. Purpose, Scope & Non-Goals

### 1.1 Goals
1. **Migrate all `.le-francais.online` web and application workloads off FirstVDS (`files-le-francais-ru`, `OLD_HOST_IP`) onto the European Contabo VPS (`files-le-francais-online`, `FILES_HOST_IP`) with zero web downtime:**
   - `le-francais.online` & `www.le-francais.online` (HTTPS/HTTP/3 reverse proxy, disk cache, and rate-limiter fronting Render `hidden-refuge-27954.onrender.com` / `srv-cg4vrp7dvk4n2c1ivpig`).
   - `courses.le-francais.online` (HTTPS/HTTP/3 reverse proxy, disk cache, and rate-limiter fronting Render `courses-le-francais.onrender.com` / `srv-cu2j245ds78s73dtts20`).
   - `files.le-francais.online` (`37 GB` static audio, dictionary TTS, `learning-apps`, images, videos, dynamic CORS, protected lesson MP3 streaming, and SFTP upload target for Render Django).
   - `chat.le-francais.online` & `www.chat.le-francais.online` (Docker Zulip `13.2` custom image `zulip-server-yandex:13.2-0` + PostgreSQL 14 + RabbitMQ 4.2 + Redis + Memcached).
2. **Adopt native OpenSSL `3.5` Post-Quantum Hybrid TLS (`X25519MLKEM768`) via Ubuntu 26.04.1 LTS:**
   - Upgrade bare `FILES_HOST_IP` from `Ubuntu 24.04.5 LTS (noble)` to **`Ubuntu 26.04.1 LTS (resolute)`** prior to installing services so system `openssl` (`3.5.5-1ubuntu3`) and `nginx` (`1.28.3-2ubuntu1`) negotiate **`X25519MLKEM768` (`0x11ec`)** natively in OpenSSL's default provider without `liboqs`, `oqs-provider`, or `/usr/sbin/nginx` wrapper scripts.
   - Modernize Nginx transport: enforce `TLSv1.2 TLSv1.3` (dropping legacy `TLSv1` and `TLSv1.1` still active on `OLD_HOST_IP`), enable **HTTP/3 (QUIC on `443/udp`)** alongside HTTP/2, and enable **Gzip compression** (commented out in `OLD_HOST_IP`'s global `nginx.conf`).
3. **Eliminate PHP, Apache, MariaDB, and ISPmanager on `FILES_HOST_IP` by replacing `listen_v2.php` / `listen_test.php` with Nginx `njs`:**
   - Implement `/listen_v2.php` and `/listen_test.php` in official **Nginx JavaScript (`libnginx-mod-http-js 0.9.4-1build2`)** executing non-blocking subrequests over a persistent `keepalive` TLS upstream pool to Render, preserving `100%` URL, query-parameter, byte-range (`206 Partial Content`), `Content-Disposition`, `Ip-address`, and double-JSON (`listen_test.php`) compatibility with zero PHP runtime installed on the server.
   - Retire unused legacy PHP files (`path.php`, `listen.php`, `listen_disabled.php`, `stream.php`) from the public webroot (eliminating the reflected XSS short-tag script `path.php`).
4. **Harden SSH & SFTP Uploads from Render Django:**
   - Harden SSH, and isolate Render's `pysftp` uploads in a dedicated upload-only account without breaking Django's upload paths.
5. **Migrate `.ru` Mailboxes (`le-francais.ru` & `mail.le-francais.ru`) onto Stalwart Mail Server (`stalwartlabs/stalwart`):**
   - Replace ISPmanager's Exim4 + Dovecot stack with **Stalwart Mail Server** in Docker Compose (`~50–80 MB` RAM, Web Admin UI proxied over HTTPS at `https://mail.le-francais.ru`).
   - Keep mailbox domains as `.ru` (`le-francais.ru` and `mail.le-francais.ru`), preserving accounts `support@le-francais.ru` and `support@mail.le-francais.ru` (with their existing pre-computed `$6$` crypt password hashes so mail clients require zero password resets), aliases `PERSONAL_ALIAS@le-francais.ru` and `PERSONAL_ALIAS@mail.le-francais.ru`, Sieve folder-sorting rules (`PERSONAL_ALIAS` / `PERSONAL_ALIAS@le-francais.ru`), `8.8 MB` of existing messages, and existing `dkim_isp` RSA private keys (requiring zero DKIM TXT rotation in G-Core DNS).

### 1.2 Explicit Non-Goals
- **`.ru` Web Redirectors & `.ru` Payment Webhook Pass-Throughs Stay on `OLD_HOST_IP`:** `le-francais.ru`, `www.le-francais.ru`, `courses.le-francais.ru`, `files.le-francais.ru`, and `chat.le-francais.ru` remain on `OLD_HOST_IP` so `.ru` `301` redirects and `.ru` T-Bank/Tinkoff payment callbacks never touch the European server IP.
- **Other `.online` Subdomains Hosted Elsewhere Are Untouched:** `video.le-francais.online` and `volontaire.le-francais.online` (`OTHER_HOST_IP`), `voting.le-francais.online` (Firebase `photo-voting-930f3.web.app`), and `mail.le-francais.online` (`MAIL_PROVIDER_IPS`) remain at their current endpoints.
- **Cloudflare R2 Object Storage & `pysftp` Library Replacement:** Keeping the `37 GB` media tree on `FILES_HOST_IP`'s `193 GB` local SSD avoids mid-migration application code churn; R2 / `paramiko` refactoring is a separate future sub-project.
- **Renaming Mail Domains from `.ru` to `.online`:** Mail domains remain `le-francais.ru` and `mail.le-francais.ru` for this migration (adding `@le-francais.online` domains/aliases later in Stalwart's Web Admin UI is supported without re-architecting).

---

## 2. Global Constraints

- **Target Host Baseline (`files-le-francais-online`):**
  - IPv4: `FILES_HOST_IP` (`FILES_HOST_NAME`, 6 AMD EPYC cores @ 2.79 GHz, `11 GiB` RAM, `193 GB` root SSD `/dev/sda1`).
  - OS & Verified Ubuntu 26.04.1 LTS (`resolute`) APT Versions:
    - `openssl`: `3.5.5-1ubuntu3` (`libssl3t64 >= 3.5.0`)
    - `nginx`: `1.28.3-2ubuntu1`
    - `libnginx-mod-http-js`: `0.9.4-1build2`
    - `docker.io`: `29.1.3-0ubuntu4` & `docker-compose-v2`: `2.40.3+ds1-0ubuntu1`
    - `certbot` & `python3-certbot-dns-cloudflare`: `4.0.0-2`
- **No Legacy Stack Bloat:** Zero Apache2, zero PHP-FPM / PHP CLI, zero MariaDB / MySQL, zero ISPmanager, zero ProFTPD (`:21`), and zero host BIND9 (`:53`) on `FILES_HOST_IP`.
- **TLS & Transport Floor:**
  - `ssl_protocols TLSv1.2 TLSv1.3;` across all HTTPS and mail TLS listeners (`TLSv1` and `TLSv1.1` prohibited).
  - OpenSSL `3.5.5` negotiates `X25519MLKEM768` (`0x11ec`) by default on TLS 1.3; do not restrict `ssl_ecdh_curve` to non-PQ curves (explicitly allow `X25519MLKEM768:X25519:secp256r1:secp384r1` or leave OpenSSL 3.5 default priority).
  - HTTP/3 (`listen 443 quic` + `Alt-Svc: h3=":443"; ma=86400`) requires `443/udp` open in the firewall (`reuseport` declared on the default HTTPS server block once per IP:port).
- **Cloudflare & G-Core DNS Rules:**
  - Cloudflare zone `le-francais.online` (`CLOUDFLARE_ZONE_ID`): all 5 migrated `A` records (`le-francais.online` `DNS_RECORD_ID_1`, `www.le-francais.online` `DNS_RECORD_ID_2`, `courses.le-francais.online` `DNS_RECORD_ID_3`, `files.le-francais.online` `DNS_RECORD_ID_4`, `chat.le-francais.online` `DNS_RECORD_ID_5`) must remain **Grey Cloud (`proxied: false`)** with zone `ECH=off` preserved.
  - G-Core DNS (`le-francais.ru`, `ns1.gcorelabs.net` / `ns2.gcdn.services`): **only** `mail.le-francais.ru` `A` switches from `OLD_HOST_IP` to `FILES_HOST_IP`; `le-francais.ru`, `www`, `courses`, `files`, and `chat.le-francais.ru` stay on `OLD_HOST_IP`.
- **Line Endings & Encoding:**
  - Local repository files on Windows (`PROJECTS_DIR\le-francais\...`): **UTF-8 (no BOM) with CRLF (`\r\n`)**.
  - Remote Linux configuration files uploaded to `FILES_HOST_IP`: **UTF-8 (no BOM) with LF (`\n`)**.
- **Git & Secrets Guardrails:**
  - Never stage or commit local files without explicit user instruction (`AGENTS.md` §5.5).
  - Never echo, log, or commit plaintext passwords, `$6$` crypt hashes, DKIM private keys, Cloudflare API tokens, or Zulip `.env` secrets in transcripts or docs.

---

## 3. Architecture & Component Design

```mermaid
flowchart LR
    subgraph CF["DNS (Grey Cloud / Direct TLS)"]
        D1["le-francais.online / www\ncourses / files / chat (.online)"]
        D2["mail.le-francais.ru\n(G-Core DNS A -> FILES_HOST_IP)"]
    end

    subgraph VPS["files-le-francais-online (FILES_HOST_IP — Ubuntu 26.04.1 LTS / OpenSSL 3.5.5)"]
        NGX["Host Nginx 1.28.3\nTLS 1.3 X25519MLKEM768 + HTTP/2 + HTTP/3 + Gzip\nRENDER_CACHE (1 GB) + ddos_limit"]
        NJS["Nginx njs (listen.js)\n/listen_v2.php & /listen_test.php"]
        FS["/var/www/files.le-francais.online (37 GB)\n+ symlink /var/www/www-root/data/www/files.le-francais.ru"]
        SFTP["Upload-only SFTP account"]
        ZULIP["Docker Zulip 13.2 (127.0.0.1:64080)\nzulip-server-yandex:13.2-0 + PG 14 + RMQ + Redis + Memcached"]
        STAL["Docker Stalwart Mail Server\nSMTP :25/:465/:587 | IMAP :993/:143 | POP3 :995/:110\nWeb Admin & JMAP on 127.0.0.1:8080"]
    end

    subgraph RENDER["Render.com Upstreams"]
        R1["hidden-refuge-27954.onrender.com\n(Django le-francais)"]
        R2["courses-le-francais.onrender.com\n(Django courses)"]
    end

    D1 --> NGX
    D2 --> NGX
    D2 --> STAL
    NGX -->|"www.le-francais.online"| R1
    NGX -->|"courses.le-francais.online"| R2
    NGX -->|"files.le-francais.online static"| FS
    NGX -->|"/listen_v2.php"| NJS
    NJS -->|"keepalive subrequest /api/listen/"| R1
    NJS -->|"internalRedirect /_protected_audio/"| FS
    NGX -->|"chat.le-francais.online WS/HTTP"| ZULIP
    NGX -->|"https://mail.le-francais.ru"| STAL
    R1 -->|"pysftp SFTP_FILES_LE_FRANCAIS_*"| SFTP
    SFTP --> FS
```

### 3.1 OS Upgrade, Swap, Firewall, SSH/SFTP Hardening & Certificates

1. **In-Place LTS Upgrade (`24.04.5` -> `26.04.1`):**
   - Set `apt_preserve_sources_list: true` in `/etc/cloud/cloud.cfg.d/99-preserve-apt.cfg` so cloud-init never reverts `resolute` sources on reboot.
   - Run full `apt-get update && apt-get dist-upgrade -y`, then `do-release-upgrade -f DistUpgradeViewNonInteractive` (`Prompt=lts` is already configured in `/etc/update-manager/release-upgrades`), reboot, and verify `Ubuntu 26.04.1 LTS` + `OpenSSL 3.5.5` (`openssl list -kem-algorithms` / `openssl s_client -help` includes `ML-KEM` / `X25519MLKEM768`).
2. **Swap & Sysctl Tuning:**
   - Allocate a `4 GiB` `/swapfile` (`chmod 600`, `mkswap`, `swapon`, `/etc/fstab`) with `vm.swappiness=10` to protect Zulip (uWSGI + Tornado + RabbitMQ + PostgreSQL 14) against memory spikes.
   - Enable `net.core.default_qdisc=fq` and `net.ipv4.tcp_congestion_control=bbr` plus `net.core.rmem_max=7500000` / `net.core.wmem_max=7500000` in `/etc/sysctl.d/99-network-quic.conf` for optimal TCP and HTTP/3 QUIC throughput on `37 GB` media streams.
3. **Firewall and brute-force protection:** *(Removed from the public copy: configuration.)*
4. **Filesystem ownership and upload account:** *(Removed from the public copy: account, SSH and SFTP configuration.)*
5. **Pre-Cutover TLS Certificate Strategy:**
   - **`.le-francais.online` Certificates (Pre-Issued via Cloudflare DNS-01):** Use `certbot certonly --dns-cloudflare --dns-cloudflare-credentials SECRETS_DIR/cloudflare.ini --dns-cloudflare-propagation-seconds 20` (`chmod 0600`) to issue 4 Let's Encrypt certificates **before** changing any DNS record:
     1. `le-francais.online`, `www.le-francais.online`
     2. `courses.le-francais.online`
     3. `files.le-francais.online`
     4. `chat.le-francais.online`, `www.chat.le-francais.online`
   - **`.ru` Mail Certificates (`mail.le-francais.ru` & `le-francais.ru`):**
     - Seed `MAIL_TLS_DIR/` on `FILES_HOST_IP` with the currently valid Let's Encrypt certificates/keys from `OLD_HOST_IP` (`OLD_MAIL_TLS_DIR/mail.le-francais.ru.{crt,key}` and `le-francais.ru.{crt,key}`) so IMAPS/SMTPS and `https://mail.le-francais.ru` present valid trusted certs during pre-cutover `--resolve` testing and at the exact second DNS flips.
     - Immediately after `mail.le-francais.ru` `A` points to `FILES_HOST_IP`, run `certbot certonly --webroot -w /var/www/acme -d mail.le-francais.ru` with a `/etc/letsencrypt/renewal-hooks/deploy/reload-nginx-stalwart.sh` hook so `mail.le-francais.ru` auto-renews cleanly forever.

---

### 3.2 Nginx 1.28 Global Layer & Render Reverse Proxies (`www` & `courses`)

1. **Global `/etc/nginx/nginx.conf` & `/etc/nginx/conf.d/`:**
   - `load_module modules/ngx_http_js_module.so;`
   - `ssl_protocols TLSv1.2 TLSv1.3;` and `ssl_prefer_server_ciphers off;` (allowing OpenSSL `3.5.5` to prioritize `X25519MLKEM768` natively).
   - Access log format `main_pqc` recording `$remote_addr`, `$host`, `$request`, `$status`, `$request_time`, `$ssl_protocol`, `$ssl_cipher`, `$ssl_curve`, and `$upstream_cache_status`.
   - `gzip on; gzip_vary on; gzip_proxied any; gzip_comp_level 5; gzip_min_length 1024;` covering `text/plain text/css application/json application/javascript text/xml application/xml application/xml+rss text/javascript image/svg+xml`.
   - `RENDER_CACHE`: `proxy_cache_path /var/cache/nginx levels=1:2 keys_zone=RENDER_CACHE:10m max_size=1g inactive=60m use_temp_path=off;`
   - `ddos_limit`: `map $request_uri $limit_key { default $binary_remote_addr; ~^/static/ ""; }` + `limit_req_zone $limit_key zone=ddos_limit:10m rate=2r/s;`
   - Keepalive upstreams (`conf.d/upstreams.conf`):
     - `upstream render_main { server hidden-refuge-27954.onrender.com:443; keepalive 16; }` (`resolver 1.1.1.1 8.8.8.8 valid=60s;` or Nginx 1.28 `resolve` / direct HTTPS proxy with `proxy_http_version 1.1; proxy_set_header Connection "";`). *Note:* Because Render's Cloudflare anycast IPs rotate rarely but DNS resolution matters, verify `nginx -t` behavior on `1.28.3`—if `resolve` parameter is available in open-source Nginx `1.27.3+` (`server hidden-refuge-27954.onrender.com:443 resolve;`), configure `resolver 1.1.1.1 8.8.8.8 valid=60s ipv6=off;` + `zone render_main_zone 64k;` so upstream DNS refreshes dynamically while maintaining `keepalive 16`!
2. **`le-francais.online` & `www.le-francais.online` (`/etc/nginx/sites-available/le-francais.online.conf`):**
   - Port `:80`: `/.well-known/acme-challenge/` -> `/var/www/acme`; all other paths `301` -> `https://www.le-francais.online$request_uri` (1 hop).
   - Port `:443` (`ssl`, `quic reuseport`, `http2 on`):
     - Apex `le-francais.online` -> `301 https://www.le-francais.online$request_uri`.
     - `add_header Alt-Svc 'h3=":443"; ma=86400' always;`
     - Unauthenticated direct proxy locations (no `ddos_limit` collision on server-to-server calls): `= /ads.txt`, `= /robots.txt`, `= /api/listen/`, `= /api/check_listen/`, `^~ /api/auth/`, `^~ /dictionary/api/`, `^~ /dictionary/verbs/`.
     - Default `location /`: `limit_req zone=ddos_limit burst=150 nodelay; limit_req_status 429;`, proxies to `https://render_main` with `Host: hidden-refuge-27954.onrender.com`, `proxy_ssl_server_name on`, `proxy_ssl_name hidden-refuge-27954.onrender.com`, `X-Real-IP`, `X-Forwarded-Host: $host`, `X-Forwarded-For`, `X-Forwarded-Proto: https`, `RENDER_CACHE` active on `^/(static|media)/`, `X-Proxy-Cache`, and `128k / 4x256k` buffers.
3. **`courses.le-francais.online` (`/etc/nginx/sites-available/courses.le-francais.online.conf`):**
   - Port `:80`: `/.well-known/acme-challenge/` -> `/var/www/acme`; `location /` -> `301 https://courses.le-francais.online$request_uri` (clean URL without `:443`).
   - Port `:443` (`ssl`, `quic`, `http2 on`): `Alt-Svc`, `^~ /flashcards/` direct pass-through (for RS256 Bearer calls from `www`), and `location /` with `ddos_limit`, `RENDER_CACHE` (`^/(static|media)/`), and `128k / 4x256k` buffers to `courses-le-francais.onrender.com`.

---

### 3.3 `files.le-francais.online` (`37 GB` Static Media + Nginx `njs` Audio Entitlement Gate)

1. **Data Sync (`37 GB`):**
   - Initial background `rsync -aH --info=progress2` over SSH from `OLD_HOST_IP:/var/www/www-root/data/www/files.le-francais.ru/` to `FILES_HOST_IP:/var/www/files.le-francais.online/`, excluding legacy root PHP scripts (`--exclude='/path.php' --exclude='/listen.php' --exclude='/listen_disabled.php' --exclude='/stream.php' --exclude='/listen_v2.php' --exclude='/listen_test.php'`), followed by `chown -R www-root:www-root /var/www/files.le-francais.online`.
   - Final delta `rsync -aH --delete` (+ same PHP excludes) immediately prior to Render SFTP + DNS cutover.
2. **Nginx Vhost (`/etc/nginx/sites-available/files.le-francais.online.conf`):**
   - Dynamic CORS map (`$files_online_cors_origin` mirroring `https://photo-voting-930f3.web.app`, `https://voting.le-francais.online`, `https://www.le-francais.online`, `https://courses.le-francais.online`, default `*`, plus `Vary: Origin`).
   - Declares `js_var $mp3_disposition;` and `js_var $mp3_client_ip;` and imports `/etc/nginx/njs/listen.js`.
   - Exact-match `njs` endpoints:
     - `location = /listen_v2.php { js_content listen.handleListenV2; }`
     - `location = /listen_test.php { js_content listen.handleListenTest; }`
   - Internal subrequest locations to Render (`internal;`):
     - `location = /_internal_api_listen` -> `proxy_pass https://render_main/api/listen/;`
     - `location = /_internal_api_check_listen` -> `proxy_pass https://render_main/api/check_listen/;`
     - Both set `Host: hidden-refuge-27954.onrender.com`, `proxy_ssl_server_name on`, `proxy_ssl_name hidden-refuge-27954.onrender.com`, `X-Forwarded-Host: www.le-francais.online`, `X-Forwarded-Proto: https`, `proxy_http_version 1.1`, `Connection: ""`.
   - Internal protected audio delivery location (`internal;` — preserves headers across `r.internalRedirect()`):
     ```nginx
     location ^~ /_protected_audio/ {
         internal;
         alias /var/www/files.le-francais.online/;
         add_header Content-Disposition $mp3_disposition always;
         add_header Ip-address $mp3_client_ip always;
         add_header 'Access-Control-Allow-Origin' $files_online_cors_origin always;
         add_header 'Vary' 'Origin' always;
     }
     ```
   - Public locations:
     - `location ~* ^/.*french-\d+\.mp3$ { internal; }` (blocks direct URL guesses to full lesson MP3s with `404`, while leaving `lecons/coupe/french-<N>_coupe.mp3`, `dictionnaires/sound/...`, `learning-apps/...`, `videos/...`, etc. publicly served via `sendfile` + byte-range `206`).
     - `location ~* /\.(?!well-known) { deny all; }` and `location ~* \.php$ { return 404; }`.
     - `location / { index index.html; try_files $uri $uri/ =404; }`
3. **Exact `njs` Parity Contract (`/etc/nginx/njs/listen.js`):**
   - **Input validation:** `number = (r.args.number || '').trim()`; if `!/^\d+$/.test(number)`, return `404` immediately (matches `LessonPage.lesson_number = SmallIntegerField` and blocks path traversal / header injection).
   - **Client IP extraction:** Matches legacy priority (`r.remoteAddress` / `X-Forwarded-For`) and constructs `ipaddress_list = JSON.stringify(ipaddress.split(',', 3))`.
   - **Boolean `download` encoding:** `const download = ('download' in r.args);` — encodes `download=${download ? '1' : ''}` in `application/x-www-form-urlencoded` body. *(Must be empty string `""` when false, NEVER `"false"`, because `home/views.py:184` checks `if request.POST.get('download'):` and a non-empty `"false"` string would falsely log every stream as a file download!)*
   - **Response body handling (`200` vs `403`):** `home/views.py:162,202` returns `HttpResponse('short', status=403)` for unentitled users on paid lessons. `listen.js` must inspect `const body = (sub.responseText || '').trim()` regardless of HTTP `200`/`403` status:
     - `body === 'full'` -> `filename = 'french-' + number + '.mp3'`, set `$mp3_disposition` (`attachment` if `download` else `inline`) and `$mp3_client_ip`, `r.internalRedirect('/_protected_audio/lecons/' + filename)`.
     - `body === 'short'` -> `filename = 'french-' + number + '_coupe.mp3'`, set `$mp3_disposition` and `$mp3_client_ip`, `r.internalRedirect('/_protected_audio/lecons/coupe/' + filename)`.
     - `body === 'false'` -> `r.return(403)`.
     - default -> `r.return(404)`.
   - **`handleListenTest` double-JSON parity:** Calls `/_internal_api_check_listen`, sets `Ip-address`, `Access-Control-Allow-Origin: *`, `Content-Type: application/json`, and returns `r.return(200, JSON.stringify(sub.responseText || ''))` so `home/views.py:219`'s `JSON.parse(JSON.parse(xhr.responseText))` continues working unchanged.

---

### 3.4 `chat.le-francais.online` (Docker Zulip 13.2)

1. **Binary-Identical Image & Project Transfer:**
   - Stream `zulip-server-yandex:13.2-0` (`2.69 GB`) directly from `OLD_HOST_IP` to `FILES_HOST_IP` (`docker save zulip-server-yandex:13.2-0 | zstd -T0 | ssh SSH_USER@FILES_HOST_IP "unzstd | docker load"`).
   - Copy `ZULIP_DIR` (`compose.yaml`, `compose.override.yaml`, `.env`, `zulip-git-version`, `entrypoint.sh`) to `ZULIP_DIR` on `FILES_HOST_IP` (`chmod 600 .env`).
   - Hardening & `.online` tweaks in `compose.override.yaml`:
     - Bind port strictly to loopback: `"127.0.0.1:64080:80"` (instead of `"64080:80"` on `0.0.0.0`).
     - Update `SETTING_NAVIGATION_TOUR_VIDEO_URL` from `https://files.le-francais.ru/videos/zulip-introduction-translated.mp4` to `https://files.le-francais.online/videos/zulip-introduction-translated.mp4`.
2. **Host Nginx Vhost (`/etc/nginx/sites-available/chat.le-francais.online.conf`):**
   - `server_name chat.le-francais.online www.chat.le-francais.online;`
   - Port `:80` -> `301 https://$host$request_uri` (preserving `/.well-known/acme-challenge/`).
   - Port `:443` (`ssl`, `quic`, `http2 on`): `client_max_body_size 128m;`, `Content-Security-Policy "default-src 'self' 'unsafe-inline'; img-src 'self' files.le-francais.online files.le-francais.ru secure.gravatar.com; style-src 'self' 'unsafe-inline'"`, `Referrer-Policy "strict-origin"`, and single clean `location /` proxying HTTP/1.1 + WebSockets (`Upgrade` / `Connection` map, `Host: $host`, `X-Real-IP`, `X-Forwarded-For`, `X-Forwarded-Proto: https`, `proxy_read_timeout 20m`, `proxy_buffering off`) to `http://127.0.0.1:64080`.
3. **Two-Phase Data Migration (`100 MB` `/data` + `84 MB` PostgreSQL 14):**
   - **Phase A (Warm Staging, Zero Impact):** Start the empty Zulip stack once to initialize named volumes `docker-zulip-13_zulip` and `docker-zulip-13_postgresql-14`, stop `zulip` container on `FILES_HOST_IP`, `rsync` `/var/lib/docker/volumes/docker-zulip-13_zulip/_data/` (`100 MB`), and load an online `pg_dump -Fc -U zulip zulip` from `OLD_HOST_IP` into `FILES_HOST_IP`'s `database` container to verify `http://127.0.0.1:64080/health` returns `200` before cutover.
   - **Phase B (Cutover Freeze, <2 Minutes):** At cutover, run `docker compose stop zulip` on `OLD_HOST_IP` (stopping new chat writes while keeping `database` up for dump), perform a 5-second delta `rsync --delete` of `docker-zulip-13_zulip/_data/` and fresh `pg_dump -Fc --clean --if-exists` -> `pg_restore` into `FILES_HOST_IP`, start `zulip` on `FILES_HOST_IP`, wait for `(healthy)`, and immediately flip `chat.le-francais.online` DNS `A` record.

---

### 3.5 `.ru` Mailboxes (`le-francais.ru` & `mail.le-francais.ru`) on Stalwart Mail Server

1. **Docker Compose Deployment (`/opt/stalwart/compose.yaml`):**
   - Image: `stalwartlabs/stalwart:v1` (pinned by exact version/digest at provisioning time so upgrades are explicit).
   - Port bindings (coexisting cleanly with Host Nginx on `:80/:443`):
     - Public mail ports: `25:25`, `465:465`, `587:587`, `993:993`, `995:995`, `143:143`, `110:110`.
     - Loopback-only management & ManageSieve ports: `127.0.0.1:8080:8080`, `127.0.0.1:4190:4190`.
   - Volumes (Stalwart v1 layout):
     - `/opt/stalwart/etc:/etc/stalwart` (configuration files).
     - `/opt/stalwart/data:/var/lib/stalwart` (embedded RocksDB/SQLite store & blobs).
     - `MAIL_TLS_DIR:MAIL_TLS_DIR:ro` and `/etc/letsencrypt:/etc/letsencrypt:ro` (TLS certificates for `mail.le-francais.ru` and `le-francais.ru` SNI).
   - Host Nginx `mail.le-francais.ru` (`/etc/nginx/sites-available/mail.le-francais.ru.conf`):
     - Port `:80` serves `/.well-known/acme-challenge/` and redirects `/` -> `https://mail.le-francais.ru$request_uri`.
     - Port `:443` (`ssl`, `quic`, `http2 on`) proxies to `http://127.0.0.1:8080` (Stalwart Web Admin UI, REST API, and JMAP) with `ddos_limit` rate-limiting and WebSocket/HTTP/1.1 headers.
2. **Domains, Accounts, Aliases, DKIM & Sieve Configuration:**
   - **Hostname:** `mail.le-francais.ru`.
   - **Domains:** Create `le-francais.ru` and `mail.le-francais.ru` as two independent Domain principals in Stalwart.
   - **DKIM Keys (Zero DNS Rotation Required):** Import `OLD_MAIL_TLS_DIR/le-francais.ru.private` for domain `le-francais.ru` with selector `dkim_isp`, and `OLD_MAIL_TLS_DIR/mail.le-francais.ru.private` for domain `mail.le-francais.ru` with selector `dkim_isp`, matching the live `dkim_isp._domainkey` TXT records in G-Core DNS.
   - **Accounts & Aliases (Zero Password Reset):**
     1. Principal `support@le-francais.ru`: set password to the existing `$6$...` SHA-512 crypt string from `OLD_HOST_IP:OLD_MAIL_PASSWORD_FILE`, and attach alias `PERSONAL_ALIAS@le-francais.ru`.
     2. Principal `support@mail.le-francais.ru`: set password to its existing `$6$...` crypt string from `OLD_HOST_IP:OLD_MAIL_PASSWORD_FILE`, and attach alias `PERSONAL_ALIAS@mail.le-francais.ru`.
   - **Existing Mail (`8.8 MB`) & Sieve Import:**
     - Import `OLD_MAILDIR_ROOT/le-francais.ru/support/.maildir` and `OLD_MAILDIR_ROOT/mail.le-francais.ru/support/.maildir` (including subfolders) into Stalwart via `vandelay` / `imapsync`.
     - Install and activate the two user Sieve scripts (`if header :contains ["To"] ["PERSONAL_ALIAS@le-francais.ru"] { fileinto "PERSONAL_ALIAS@le-francais.ru"; }` and `PERSONAL_ALIAS`) via ManageSieve (`127.0.0.1:4190`) / Stalwart API, verifying exact folder name alignment with the imported IMAP folders.
   - **Outbound SMTP Deliverability & AWS SES Fallback:**
     - Test outbound TCP `:25` connectivity from `FILES_HOST_IP` during provisioning and request/set Contabo reverse DNS PTR `FILES_HOST_IP` -> `mail.le-francais.ru`.
     - If Contabo blocks or throttles direct outbound `:25` on new VPSes, configure Stalwart's outbound next-hop relay to use the already-verified AWS SES endpoint (`email-smtp.eu-west-1.amazonaws.com:587` STARTTLS, authorized in both domains' `v=spf1 a mx include:amazonses.com ~all` records) until direct `:25` + PTR are active.

---

## 4. Verification, Atomic Cutover Sequence & Rollback

### 4.1 Pre-Cutover Verification Gate (Zero Live Traffic Affected)
All checks below MUST pass against `FILES_HOST_IP` **before** updating any Cloudflare, G-Core, or Render production setting:
1. **Native Post-Quantum TLS & HTTP/3:**
   - On `FILES_HOST_IP`, `openssl s_client -connect 127.0.0.1:443 -servername www.le-francais.online -tls1_3 -groups X25519MLKEM768 </dev/null` reports `Negotiated TLS1.3 group: X25519MLKEM768` and `/var/log/nginx/access.log` records `$ssl_curve` = `X25519MLKEM768` (`0x11ec`).
   - `TLSv1` and `TLSv1.1` connections are rejected; HTTPS responses include `Alt-Svc: h3=":443"; ma=86400`.
2. **Web Proxies (`--resolve *:443:FILES_HOST_IP`):**
   - `http://le-francais.online/` and `https://le-francais.online/` `301`-redirect in 1 hop to `https://www.le-francais.online/`.
   - `https://www.le-francais.online/` (`200`), `/robots.txt` (`200`), `/ads.txt` (`200`), and `/static/...` (2nd request `X-Proxy-Cache: HIT`) succeed.
   - `https://courses.le-francais.online/` returns expected app response and `X-Proxy-Cache: HIT` on `/static/...`.
3. **`files.le-francais.online`, `njs` Audio Gate & SFTP:**
   - Public static assets (`.mp3` in `dictionnaires/sound/`, `.html` in `learning-apps/`, `_coupe.mp3`) return `200` / `206 Partial Content` with expected `Access-Control-Allow-Origin` and `Vary: Origin`.
   - Direct request to `/lecons/french-1.mp3` returns `404` (`internal;`), and `/path.php` or any `*.php` file other than `/listen_v2.php` and `/listen_test.php` returns `404`.
   - `/listen_v2.php?number=1&key=invalid` returns `200` (free lesson `full` or paid lesson `short` preview) with `Content-Type: audio/mpeg`, `Content-Disposition: inline; filename="french-1..."`, `Accept-Ranges: bytes`, and `Range: bytes=0-1023` returning `206 Partial Content` (1024 bytes); `?download=1` returns `Content-Disposition: attachment; ...`; non-numeric `?number=../etc/passwd` returns `404`.
   - `/listen_test.php` returns `200` `application/json` double-encoded JSON parseable by `JSON.parse(JSON.parse(body))`.
   - The upload account can write and remove a test file, and is denied shell access.
4. **`chat.le-francais.online` (Zulip 13.2):**
   - `curl.exe --resolve chat.le-francais.online:443:FILES_HOST_IP -skI https://chat.le-francais.online/` returns `200`/`302` from Zulip with updated CSP including `files.le-francais.online`, and `http://127.0.0.1:64080/health` is `200`.
5. **Stalwart Mail Server (`mail.le-francais.ru`):**
   - `https://mail.le-francais.ru` (`--resolve mail.le-francais.ru:443:FILES_HOST_IP`) serves the Stalwart Web Admin login over TLS 1.3.
   - IMAPS (`:993`) login succeeds for `support@le-francais.ru` and `support@mail.le-francais.ru` using their existing passwords and lists imported messages + folders.
   - Local SMTP test to `PERSONAL_ALIAS@le-francais.ru` delivers to `support@le-francais.ru` and files into folder `PERSONAL_ALIAS@le-francais.ru` via Sieve; SMTPS (`:465`) authenticated send produces a valid `DKIM-Signature` (`d=le-francais.ru; s=dkim_isp`).

### 4.2 Ordered Cutover Sequence
1. **Final `files` Sync & Render SFTP Cutover:**
   - Run delta `rsync` of `files` (`OLD_HOST_IP` -> `FILES_HOST_IP`).
   - Update `SFTP_FILES_LE_FRANCAIS_HOSTNAME=FILES_HOST_IP`, `SFTP_FILES_LE_FRANCAIS_USERNAME=UPLOAD_USER`, and `SFTP_FILES_LE_FRANCAIS_PASSWORD` on Render (`srv-cg4vrp7dvk4n2c1ivpig`).
2. **Zulip Final Sync (<2-Minute Freeze):**
   - Stop `docker-zulip-13-zulip-1` on `OLD_HOST_IP`, run final `/data` delta `rsync` + PostgreSQL 14 `pg_dump`/`pg_restore` to `FILES_HOST_IP`, start `zulip` on `FILES_HOST_IP`, and confirm `/health` `200`.
3. **Cloudflare `.le-francais.online` DNS Cutover (`cloudflare-api`):**
   - Lower TTL to `60` (or `Auto`/`300`) and update all 5 `A` records (`le-francais.online`, `www.le-francais.online`, `courses.le-francais.online`, `files.le-francais.online`, `chat.le-francais.online`) from `OLD_HOST_IP` to `FILES_HOST_IP` (`proxied: false`).
   - Run external post-DNS smoke tests across all 5 `.online` hostnames.
4. **Mail Cutover (G-Core DNS + Contabo PTR):**
   - Set Contabo reverse DNS PTR for `FILES_HOST_IP` -> `mail.le-francais.ru` and update G-Core DNS `mail.le-francais.ru` `A` record (`OLD_HOST_IP` -> `FILES_HOST_IP`).
   - Issue auto-renewing Let's Encrypt cert via `certbot certonly --webroot -w /var/www/acme -d mail.le-francais.ru`.
   - After 15 minutes (1.5x old `600s` DNS TTL), run one incremental `imapsync` from `OLD_HOST_IP` to `FILES_HOST_IP` to capture any straggler messages delivered to `OLD_HOST_IP` during DNS propagation, then stop `exim4`/`dovecot` on `OLD_HOST_IP` (or keep stopped/warm for rollback).

### 4.3 Rollback Strategy (60 Seconds, Per-Service Granularity)
- **7-Day Bake Period on `OLD_HOST_IP`:** Do not delete `.online` Nginx configs, `/var/www/www-root/data/www/files.le-francais.ru`, `ZULIP_DIR`, or mail data on `OLD_HOST_IP` for 7 days after cutover (`.ru` `301` redirectors and `.ru` payment webhook pass-throughs stay running permanently on `OLD_HOST_IP`).
- **Independent Per-Subdomain Rollback:** Because every subdomain has its own DNS `A` record (`www`/`@`, `courses`, `files`, `chat`, `mail.le-francais.ru`), any single service experiencing an unexpected regression can be reverted to `OLD_HOST_IP` within 60 seconds via DNS (restarting `zulip` or `exim4`/`dovecot` on `OLD_HOST_IP` if `chat` or `mail` is rolled back) without rolling back the rest of the migration.
