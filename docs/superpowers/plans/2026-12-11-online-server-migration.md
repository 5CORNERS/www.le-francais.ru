# `.le-francais.online` & Stalwart Mailboxes Migration Implementation Plan

> **Public copy.** Addresses, accounts, IDs and private paths are replaced by placeholders in capitals, and security configuration is removed.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Migrate all `.le-francais.online` web/application services (`le-francais.online`, `www.le-francais.online`, `courses.le-francais.online`, `files.le-francais.online`, `chat.le-francais.online`), Render Django's SFTP media upload target, and the `.ru` mailboxes (`le-francais.ru`, `mail.le-francais.ru`) onto the clean European VPS `files-le-francais-online` (`FILES_HOST_IP`) with native OpenSSL 3.5 `X25519MLKEM768` TLS, HTTP/3 QUIC, Nginx `njs` (zero PHP), Docker Zulip 13.2, and Stalwart Mail Server v1—with zero web downtime.

**Architecture:** Upgrade the bare `FILES_HOST_IP` Contabo VPS in-place from `Ubuntu 24.04.5 LTS` to `Ubuntu 26.04.1 LTS (resolute)` so system `openssl` (`3.5.5`) and `nginx` (`1.28.3`) provide native `X25519MLKEM768` post-quantum TLS 1.3 and HTTP/3 without third-party OpenSSL providers. Pre-issue `.online` TLS certificates via Cloudflare DNS-01, deploy Nginx `1.28.3` with `njs` (`libnginx-mod-http-js 0.9.4`) replacing PHP-FPM for `/listen_v2.php` & `/listen_test.php`, `rsync` the `37 GB` media tree behind an `internal-sftp` upload account (`UPLOAD_USER`, `uid/gid UPLOAD_UID`), stream Docker Zulip `13.2` (`zulip-server-yandex:13.2-0`) and `stalwartlabs/stalwart:v1` (`vandelay` Maildir import + existing `$6$` crypt hashes + `dkim_isp` RSA keys), verify every endpoint via `--resolve *:443:FILES_HOST_IP` while 100% of live traffic remains on `OLD_HOST_IP`, and then execute an atomic DNS + SFTP cutover with 60-second per-subdomain rollback.

**Tech Stack:**
- Target Host (`files-le-francais-online`, `FILES_HOST_IP`): Ubuntu `26.04.1 LTS (resolute)`, OpenSSL `3.5.5-1ubuntu3`, Nginx `1.28.3-2ubuntu1`, `libnginx-mod-http-js 0.9.4-1build2`, Docker `29.1.3` + Compose `2.40.3`, Certbot + `python3-certbot-dns-cloudflare 4.0.0`, UFW, Fail2ban, OpenSSH `internal-sftp`.
- Chat: Custom Docker Zulip `13.2` (`zulip-server-yandex:13.2-0`, `zulip/zulip-postgresql:14`, `rabbitmq:4.2`, `redis:alpine`, `memcached:alpine`).
- Mail: `stalwartlabs/stalwart:v1` (JMAP `urn:stalwart:jmap`, IMAP4/POP3/SMTP/ManageSieve, Web Admin UI) + `stalwartlabs/vandelay` CLI Maildir importer.
- Control Plane MCPs & Local Operator Shell: `ssh-mcp` (`files-le-francais-online`, `files-le-francais-ru`), `cloudflare-api` (zone `CLOUDFLARE_ZONE_ID`), `render` (`srv-cg4vrp7dvk4n2c1ivpig`), Windows PowerShell 5.1 (`curl.exe`).

**Spec:** `PROJECTS_DIR\le-francais\docs\superpowers\specs\2026-12-11-online-server-migration-design.md`

## Global Constraints

- **Target Host & Zero Legacy Bloat:** Provision `FILES_HOST_IP` on `Ubuntu 26.04.1 LTS` (`openssl 3.5.5`, `nginx 1.28.3`, `libnginx-mod-http-js 0.9.4`). Install **zero** Apache2, **zero** PHP-FPM/PHP CLI, **zero** MariaDB/MySQL, **zero** ISPmanager, **zero** ProFTPD (`:21`), and **zero** host BIND9 (`:53`).
- **TLS & Transport Floor:** Enforce `ssl_protocols TLSv1.2 TLSv1.3;` across all HTTPS and mail listeners (`TLSv1` and `TLSv1.1` prohibited). Leave OpenSSL `3.5.5` default PQ group priority active (`X25519MLKEM768` negotiated first on TLS 1.3). Declare `listen 443 quic reuseport;` **only once** (on the primary `www.le-francais.online` HTTPS block) and `listen 443 quic;` (without `reuseport`) on all sibling HTTPS blocks; open `443/udp` in the firewall.
- **Cloudflare & G-Core DNS Rules:** Keep all 5 Cloudflare `.le-francais.online` `A` records (`le-francais.online`, `www`, `courses`, `files`, `chat` in zone `CLOUDFLARE_ZONE_ID`) set to **Grey Cloud (`proxied: false`)** with zone `ECH=off`. In G-Core DNS (`le-francais.ru`), change **only** `mail.le-francais.ru` `A` (`OLD_HOST_IP` -> `FILES_HOST_IP`); keep `le-francais.ru`, `www`, `courses`, `files`, and `chat.le-francais.ru` on `OLD_HOST_IP` permanently for `.ru` `301` redirects and `.ru` payment webhooks.
- **SFTP Compatibility Rule:** Django's hardcoded absolute upload paths must keep working, without shell access.
- **`ssh-mcp` & Windows PowerShell Rules:** All local commands use Windows PowerShell 5.1 syntax (`;`, `$LASTEXITCODE`, `curl.exe`, backslashes `\`). All local repo files use UTF-8 (no BOM) + CRLF (`\r\n`); all remote Linux configs uploaded to `FILES_HOST_IP` use UTF-8 (no BOM) + LF (`\n`). Remember `ssh-mcp:read-command` accepts single-line allowlisted commands with **no** shell metacharacters (`>`, `|`, `;`, `&&`, `$`); use `ssh-mcp:run-command` / `privileged-command` or `sftp-upload` for multi-step provisioning scripts.
- **Git & Secrets Guardrails:** Never stage or commit local repository changes without explicit user instruction (`AGENTS.md` §5.5). Never echo, print, or log plaintext passwords, `$6$` crypt hashes, DKIM private keys, Cloudflare API tokens, or Zulip `.env` secrets.
- **Subagent Model Constraint:** When dispatching subagents in this CLI, always set `Model: "inherit"` (never `Model: "pro"`).

## Review Focus

1. **Unentitled user playing a paid lesson (`/listen_v2.php?number=<paid>&key=invalid`) when Django `/api/listen/` returns HTTP `403` with body `'short'` & non-download stream logging:** `listen.js` must inspect `sub.responseText.trim() === 'short'` even on HTTP `403` and stream `/_protected_audio/lecons/coupe/french-<paid>_coupe.mp3` with HTTP `200`/`206` (never surfacing `403` to `<audio>`), and must encode `download=` (empty string, never `"false"`) when `?download` is absent so `home/views.py:184` `if request.POST.get('download'):` does not log normal plays as downloads. *(Pinned by `test_listen_njs.py` in Task 4 Step 4 and live `--resolve` tests in Task 4 Step 6.)*
2. **Path traversal / CRLF header injection on `/listen_v2.php?number=../etc/passwd` or `?number=1%0d%0aX-Evil:1` & direct full-MP3 / `.php` probing:** Non-digit `number` values, direct `/lecons/french-1.mp3` requests, and `/path.php` or arbitrary `/*.php` paths must all return `404` immediately. *(Pinned by `test_listen_njs.py` in Task 4 Step 4 and live `--resolve` probes in Task 4 Step 6.)*
3. **`pysftp` uploads from Django:** they must keep writing files readable by Nginx, without shell access. *(Pinned by the checks in Task 1.)*
4. **Nginx 1.28 `quic reuseport` multi-vhost collision & `443/udp` firewall block:** Having `reuseport` on more than one `443 quic` server block breaks `nginx -t`, and missing `443/udp` in the firewall silently breaks HTTP/3. *(Pinned by firewall check in Task 1 and `nginx -t` + `Alt-Svc` + multi-vhost HTTPS checks in Task 3 Step 6.)*
5. **Straggler `.ru` emails delivered to `OLD_HOST_IP` during the 600-second `mail.le-francais.ru` DNS TTL window & per-domain `dkim_isp` RSA alignment:** Messages arriving on `OLD_HOST_IP` during DNS propagation must be captured via an idempotent `+15 min` delta `rsync` + `vandelay` re-export, and both `le-francais.ru` and `mail.le-francais.ru` must sign outbound mail with their own imported `dkim_isp` RSA keys matching G-Core DNS. *(Pinned by DKIM/Sieve tests in Task 6 Step 5 and post-TTL sync in Task 7 Step 5.)*

---

### Task 1: Ubuntu `26.04.1 LTS` Upgrade, Swap/BBR Tuning, Firewall & Scoped `internal-sftp` Hardening on `FILES_HOST_IP`

**Files (Remote on `files-le-francais-online` `FILES_HOST_IP`, LF `\n` line endings):**
- Create: `/etc/cloud/cloud.cfg.d/99-preserve-apt.cfg`
- Create: `/etc/sysctl.d/99-network-quic.conf`

**Interfaces:**
- Consumes: SSH key access via `ssh-mcp` profile `files-le-francais-online` (`SSH_USER@FILES_HOST_IP:SSH_PORT`).
- Produces:
  - `Ubuntu 26.04.1 LTS (resolute)` running kernel `6.14+` / `6.17+` and `OpenSSL 3.5.5-1ubuntu3`.
  - Active `4 GiB` `/swapfile` (`vm.swappiness=10`) + TCP BBR + `7.5 MB` UDP socket buffers for QUIC.
  - Active firewall.
  - Web and upload accounts, canonical root `/var/www/files.le-francais.online`, ACME webroot `/var/www/acme`.

- [ ] **Step 1: Preserve APT sources across cloud-init and bring Ubuntu 24.04.5 fully up to date**

Upload `/etc/cloud/cloud.cfg.d/99-preserve-apt.cfg` via `ssh-mcp:sftp-upload`:
```yaml
apt_preserve_sources_list: true
```

Run via `ssh-mcp:privileged-command` on `files-le-francais-online`:
```bash
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get -y -o Dpkg::Options::="--force-confdef" -o Dpkg::Options::="--force-confold" dist-upgrade
apt-get install -y update-manager-core ubuntu-release-upgrader-core
```
Expected: Exit code `0`, all `noble` packages current.

- [ ] **Step 2: Execute non-interactive LTS upgrade to `Ubuntu 26.04.1 LTS (resolute)` and reboot**

Verify that key-based access still works, then run the non-interactive LTS release upgrade on `files-le-francais-online`, then reboot cleanly:
```bash
export DEBIAN_FRONTEND=noninteractive
do-release-upgrade -f DistUpgradeViewNonInteractive
```
*(If `do-release-upgrade` reboots at the end or exits `0` requesting reboot, trigger `systemctl reboot`, wait 45 seconds, and reconnect via `ssh-mcp:read-command`.)*

Verify OS and native OpenSSL `3.5.5` on `files-le-francais-online`:
```bash
cat /etc/os-release
openssl version -a
openssl list -kem-algorithms | grep -i ML-KEM-768
```
Expected: `VERSION_ID="26.04"`, `OpenSSL 3.5.5` (or newer `3.5.x`), and `ML-KEM-768 @ default` listed in OpenSSL's built-in default provider.

- [ ] **Step 3: Configure `4 GiB` swapfile and BBR / QUIC sysctl tuning**

Upload `/etc/sysctl.d/99-network-quic.conf` via `ssh-mcp:sftp-upload`:
```ini
vm.swappiness = 10
net.core.default_qdisc = fq
net.ipv4.tcp_congestion_control = bbr
net.core.rmem_max = 7500000
net.core.wmem_max = 7500000
```

Run on `files-le-francais-online`:
```bash
if [ ! -f /swapfile ]; then
    fallocate -l 4G /swapfile
    chmod 0600 /swapfile
    mkswap /swapfile
    swapon /swapfile
    grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi
sysctl --system
free -h
```
Expected: `Swap: 4.0Gi` total and `net.ipv4.tcp_congestion_control = bbr` applied.

- [ ] **Steps 4-6: Firewall, brute-force protection, upload account and SSH checks**

*(Removed from the public copy: firewall, SSH and SFTP configuration.)*

---

### Task 2: Pre-Cutover TLS Certificates (Cloudflare DNS-01 for `.online` + Bootstrap Mail Certs & DKIM Keys from `OLD_HOST_IP`)

**Files (Remote on `FILES_HOST_IP`, LF `\n` line endings):**
- Create: `SECRETS_DIR/cloudflare.ini` (`chmod 0600`)
- Create: `/etc/letsencrypt/renewal-hooks/deploy/reload-services.sh` (`chmod 0755`)
- Create: `MAIL_TLS_DIR/mail.le-francais.ru.crt`, `MAIL_TLS_DIR/mail.le-francais.ru.key`
- Create: `MAIL_TLS_DIR/le-francais.ru.crt`, `MAIL_TLS_DIR/le-francais.ru.key`
- Create: `MAIL_TLS_DIR/dkim/le-francais.ru.private`, `MAIL_TLS_DIR/dkim/mail.le-francais.ru.private`

**Interfaces:**
- Consumes: Operator-supplied Cloudflare API token with `Zone:DNS:Edit` on `le-francais.online`; read access to `OLD_HOST_IP:OLD_MAIL_TLS_DIR/` via `ssh-mcp`.
- Produces:
  - `/etc/letsencrypt/live/le-francais.online/{fullchain.pem,privkey.pem}` (`le-francais.online`, `www.le-francais.online`)
  - `/etc/letsencrypt/live/courses.le-francais.online/{fullchain.pem,privkey.pem}`
  - `/etc/letsencrypt/live/files.le-francais.online/{fullchain.pem,privkey.pem}`
  - `/etc/letsencrypt/live/chat.le-francais.online/{fullchain.pem,privkey.pem}` (`chat.le-francais.online`, `www.chat.le-francais.online`)
  - `MAIL_TLS_DIR/{mail.le-francais.ru,le-francais.ru}.{crt,key}` (`0644` `.crt`, `0600` `.key`) and `MAIL_TLS_DIR/dkim/{le-francais.ru,mail.le-francais.ru}.private` (`0600`).

- [ ] **Step 1: Install Certbot + Cloudflare DNS plugin and configure `SECRETS_DIR/cloudflare.ini`**

Run on `files-le-francais-online`:
```bash
export DEBIAN_FRONTEND=noninteractive
apt-get install -y certbot python3-certbot-dns-cloudflare
install -d -m 0700 SECRETS_DIR
install -d -m 0755 MAIL_TLS_DIR MAIL_TLS_DIR/dkim
```

Ask the user for the Cloudflare `Zone:DNS:Edit` API token for `le-francais.online` (or check if already staged at `SECRETS_DIR/cloudflare.ini`), and write `SECRETS_DIR/cloudflare.ini` with mode `0600` (never echoing the token value in command output):
```ini
dns_cloudflare_api_token = <CLOUDFLARE_DNS_API_TOKEN>
```

- [ ] **Step 2: Issue all 4 `.le-francais.online` Let's Encrypt certificates via DNS-01 (zero live DNS `A` record change)**

Run on `files-le-francais-online`:
```bash
EMAIL="support@le-francais.ru"
CF_CRED="SECRETS_DIR/cloudflare.ini"
chmod 0600 "$CF_CRED"

certbot certonly --non-interactive --agree-tos -m "$EMAIL" \
  --dns-cloudflare --dns-cloudflare-credentials "$CF_CRED" --dns-cloudflare-propagation-seconds 20 \
  --cert-name le-francais.online -d le-francais.online -d www.le-francais.online

certbot certonly --non-interactive --agree-tos -m "$EMAIL" \
  --dns-cloudflare --dns-cloudflare-credentials "$CF_CRED" --dns-cloudflare-propagation-seconds 20 \
  --cert-name courses.le-francais.online -d courses.le-francais.online

certbot certonly --non-interactive --agree-tos -m "$EMAIL" \
  --dns-cloudflare --dns-cloudflare-credentials "$CF_CRED" --dns-cloudflare-propagation-seconds 20 \
  --cert-name files.le-francais.online -d files.le-francais.online

certbot certonly --non-interactive --agree-tos -m "$EMAIL" \
  --dns-cloudflare --dns-cloudflare-credentials "$CF_CRED" --dns-cloudflare-propagation-seconds 20 \
  --cert-name chat.le-francais.online -d chat.le-francais.online -d www.chat.le-francais.online
```
Expected: All 4 certificates issued under `/etc/letsencrypt/live/<cert-name>/`.

- [ ] **Step 3: Set up temporary `OLD_HOST_IP` -> `FILES_HOST_IP` migration SSH key & transfer `.ru` mail bootstrap certs + DKIM keys**

Generate an Ed25519 migration keypair `MIGRATION_KEY` on `files-le-francais-online` (`FILES_HOST_IP`), authorize its `.pub` key on `OLD_HOST_IP`, and pull `OLD_MAIL_TLS_DIR/{mail.le-francais.ru.crt,mail.le-francais.ru.key,le-francais.ru.crt,le-francais.ru.key,le-francais.ru.private,mail.le-francais.ru.private}` directly from `OLD_HOST_IP` to `FILES_HOST_IP` without printing private key contents into agent logs:

1. On `files-le-francais-online`:
```bash
test -f MIGRATION_KEY || ssh-keygen -t ed25519 -N "" -C "temp-online-migration-20261211" -f MIGRATION_KEY
cat MIGRATION_KEY.pub
```
2. Append that public key line to the authorized keys on `files-le-francais-ru` (`OLD_HOST_IP`).
3. On `files-le-francais-online`, pull the mail TLS & DKIM files over SSH:
```bash
SSH_OPTS="-i MIGRATION_KEY -o StrictHostKeyChecking=accept-new"
scp $SSH_OPTS SSH_USER@OLD_HOST_IP:OLD_MAIL_TLS_DIR/mail.le-francais.ru.crt MAIL_TLS_DIR/mail.le-francais.ru.crt
scp $SSH_OPTS SSH_USER@OLD_HOST_IP:OLD_MAIL_TLS_DIR/mail.le-francais.ru.key MAIL_TLS_DIR/mail.le-francais.ru.key
scp $SSH_OPTS SSH_USER@OLD_HOST_IP:OLD_MAIL_TLS_DIR/le-francais.ru.crt MAIL_TLS_DIR/le-francais.ru.crt
scp $SSH_OPTS SSH_USER@OLD_HOST_IP:OLD_MAIL_TLS_DIR/le-francais.ru.key MAIL_TLS_DIR/le-francais.ru.key
scp $SSH_OPTS SSH_USER@OLD_HOST_IP:OLD_MAIL_TLS_DIR/le-francais.ru.private MAIL_TLS_DIR/dkim/le-francais.ru.private
scp $SSH_OPTS SSH_USER@OLD_HOST_IP:OLD_MAIL_TLS_DIR/mail.le-francais.ru.private MAIL_TLS_DIR/dkim/mail.le-francais.ru.private
chmod 0644 MAIL_TLS_DIR/*.crt
chmod 0600 MAIL_TLS_DIR/*.key MAIL_TLS_DIR/dkim/*.private
```

- [ ] **Step 4: Install Certbot deploy hook and verify all certificates & DKIM public key fingerprints**

Upload `/etc/letsencrypt/renewal-hooks/deploy/reload-services.sh` via `ssh-mcp:sftp-upload`:
```bash
#!/usr/bin/env bash
set -euo pipefail
if systemctl is-active --quiet nginx; then
    nginx -t && systemctl reload nginx
fi
if [ -f /opt/stalwart/compose.yaml ] && docker ps --format '{{.Names}}' | grep -qx 'stalwart'; then
    if [ -f /etc/letsencrypt/live/mail.le-francais.ru/fullchain.pem ]; then
        cp -f /etc/letsencrypt/live/mail.le-francais.ru/fullchain.pem MAIL_TLS_DIR/mail.le-francais.ru.crt
        cp -f /etc/letsencrypt/live/mail.le-francais.ru/privkey.pem MAIL_TLS_DIR/mail.le-francais.ru.key
        chmod 0644 MAIL_TLS_DIR/mail.le-francais.ru.crt
        chmod 0600 MAIL_TLS_DIR/mail.le-francais.ru.key
    fi
    docker restart stalwart >/dev/null
fi
```

Run verification on `files-le-francais-online`:
```bash
chmod 0755 /etc/letsencrypt/renewal-hooks/deploy/reload-services.sh
certbot certificates
openssl x509 -in MAIL_TLS_DIR/mail.le-francais.ru.crt -noout -subject -dates
openssl x509 -in MAIL_TLS_DIR/le-francais.ru.crt -noout -subject -dates
openssl rsa -in MAIL_TLS_DIR/dkim/le-francais.ru.private -pubout -outform PEM 2>/dev/null | grep -v '^---' | tr -d '\n' | head -c 48 && echo " (le-francais.ru dkim pub prefix ok)"
openssl rsa -in MAIL_TLS_DIR/dkim/mail.le-francais.ru.private -pubout -outform PEM 2>/dev/null | grep -v '^---' | tr -d '\n' | head -c 48 && echo " (mail.le-francais.ru dkim pub prefix ok)"
certbot renew --dry-run
```
Expected: All 4 `.online` certs + both `.ru` bootstrap certs valid, both RSA DKIM public prefixes match G-Core DNS `dkim_isp._domainkey`, and `certbot renew --dry-run` exits `0`.

---

### Task 3: Nginx `1.28.3` Global Layer (Native `X25519MLKEM768`, HTTP/3 QUIC, Gzip, Cache, Rate-Limits) & Render Reverse Proxies (`www` & `courses`)

**Files (Remote on `FILES_HOST_IP`, LF `\n` line endings):**
- Modify: `/etc/nginx/nginx.conf`
- Create: `/etc/nginx/conf.d/cache-and-limits.conf`
- Create: `/etc/nginx/conf.d/upstreams.conf`
- Create: `/etc/nginx/sites-available/le-francais.online.conf`
- Create: `/etc/nginx/sites-available/courses.le-francais.online.conf`

**Interfaces:**
- Consumes: Let's Encrypt certificates under `/etc/letsencrypt/live/{le-francais.online,courses.le-francais.online}/` from Task 2; Ubuntu `26.04` `nginx` (`1.28.3`) + `libnginx-mod-http-js` (`0.9.4`) linked against `libssl3t64` (`3.5.5`).
- Produces:
  - Global `RENDER_CACHE` (`1g` at `/var/cache/nginx`), `ddos_limit` (`2r/s`), `$files_online_cors_origin`, `$connection_upgrade`, and dynamic DNS keepalive upstreams `render_main` (`hidden-refuge-27954.onrender.com:443`) & `render_courses` (`courses-le-francais.onrender.com:443`).
  - Live HTTPS + HTTP/3 vhosts for `le-francais.online`, `www.le-francais.online`, and `courses.le-francais.online` verified via `--resolve *:443:FILES_HOST_IP`.

- [ ] **Step 1: Install `nginx` and `libnginx-mod-http-js` (verifying zero Apache/PHP packages)**

Run on `files-le-francais-online`:
```bash
export DEBIAN_FRONTEND=noninteractive
apt-get install -y nginx libnginx-mod-http-js
rm -f /etc/nginx/sites-enabled/default
mkdir -p /var/cache/nginx /etc/nginx/njs
chown -R www-data:www-data /var/cache/nginx
nginx -V 2>&1
dpkg -l | grep -E 'apache2|php' || echo "CLEAN: zero apache2/php packages"
```
Expected: `nginx/1.28.3`, `built with OpenSSL 3.5.5`, `--with-http_v3_module`, `/etc/nginx/modules-enabled/50-mod-http-js.conf` present, and `CLEAN: zero apache2/php packages`.

- [ ] **Step 2: Upload `/etc/nginx/nginx.conf` (native OpenSSL 3.5 PQ TLS, `main_pqc` `$ssl_curve` logging, Gzip, dynamic DNS resolver)**

Upload `/etc/nginx/nginx.conf` via `ssh-mcp:sftp-upload` *(note: `include /etc/nginx/modules-enabled/*.conf;` already loads `ngx_http_js_module.so` — do NOT add a duplicate `load_module` line)*:
```nginx
user www-data;
worker_processes auto;
worker_cpu_affinity auto;
pid /run/nginx.pid;
error_log /var/log/nginx/error.log warn;
include /etc/nginx/modules-enabled/*.conf;

events {
    worker_connections 2048;
    multi_accept on;
}

http {
    sendfile on;
    tcp_nopush on;
    tcp_nodelay on;
    types_hash_max_size 2048;
    server_tokens off;
    client_max_body_size 128m;

    include /etc/nginx/mime.types;
    default_type application/octet-stream;

    # Dynamic upstream DNS resolver for Render Cloudflare anycast endpoints
    resolver 1.1.1.1 8.8.8.8 valid=60s ipv6=off;
    resolver_timeout 5s;

    # TLS 1.2 & TLS 1.3 only; OpenSSL 3.5.5 negotiates X25519MLKEM768 natively first
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_prefer_server_ciphers off;
    ssl_session_cache shared:SSL:20m;
    ssl_session_timeout 1d;
    ssl_session_tickets off;

    log_format main_pqc '$remote_addr - $host [$time_local] "$request" $status $body_bytes_sent '
                        '"$http_referer" "$http_user_agent" rt=$request_time '
                        'tls=$ssl_protocol/$ssl_cipher curve=$ssl_curve cache=$upstream_cache_status';

    access_log /var/log/nginx/access.log main_pqc;

    # Gzip compression (previously disabled on OLD_HOST_IP)
    gzip on;
    gzip_vary on;
    gzip_proxied any;
    gzip_comp_level 5;
    gzip_min_length 1024;
    gzip_types
        text/plain
        text/css
        text/javascript
        application/javascript
        application/x-javascript
        application/json
        application/xml
        application/xml+rss
        application/atom+xml
        image/svg+xml;

    include /etc/nginx/conf.d/*.conf;
    include /etc/nginx/sites-enabled/*.conf;
}
```

- [ ] **Step 3: Upload `/etc/nginx/conf.d/cache-and-limits.conf` and `/etc/nginx/conf.d/upstreams.conf`**

Upload `/etc/nginx/conf.d/cache-and-limits.conf` via `ssh-mcp:sftp-upload`:
```nginx
proxy_cache_path /var/cache/nginx levels=1:2 keys_zone=RENDER_CACHE:10m max_size=1g inactive=60m use_temp_path=off;
proxy_cache_key "$scheme://$host$request_uri";

map $request_uri $limit_key {
    default $binary_remote_addr;
    ~^/static/ "";
}

limit_req_zone $limit_key zone=ddos_limit:10m rate=2r/s;

map $http_upgrade $connection_upgrade {
    default upgrade;
    ''      close;
}

map $http_origin $files_online_cors_origin {
    default "*";
    "https://photo-voting-930f3.web.app"   $http_origin;
    "https://voting.le-francais.online"    $http_origin;
    "https://www.le-francais.online"       $http_origin;
    "https://courses.le-francais.online"   $http_origin;
}
```

Upload `/etc/nginx/conf.d/upstreams.conf` via `ssh-mcp:sftp-upload`:
```nginx
upstream render_main {
    zone render_main_zone 64k;
    server hidden-refuge-27954.onrender.com:443 resolve;
    keepalive 16;
}

upstream render_courses {
    zone render_courses_zone 64k;
    server courses-le-francais.onrender.com:443 resolve;
    keepalive 8;
}
```

- [ ] **Step 4: Upload `/etc/nginx/sites-available/le-francais.online.conf` and `/etc/nginx/sites-available/courses.le-francais.online.conf`**

Upload `/etc/nginx/sites-available/le-francais.online.conf` via `ssh-mcp:sftp-upload` *(note: this primary vhost owns the single `reuseport` on `443 quic`)*:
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

Upload `/etc/nginx/sites-available/courses.le-francais.online.conf` via `ssh-mcp:sftp-upload`:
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

- [ ] **Step 5: Enable `le-francais.online` & `courses.le-francais.online` sites and reload Nginx**

Run on `files-le-francais-online`:
```bash
ln -sfn /etc/nginx/sites-available/le-francais.online.conf /etc/nginx/sites-enabled/le-francais.online.conf
ln -sfn /etc/nginx/sites-available/courses.le-francais.online.conf /etc/nginx/sites-enabled/courses.le-francais.online.conf
nginx -t
systemctl enable --now nginx
systemctl reload nginx
```
Expected: `nginx: configuration file /etc/nginx/nginx.conf test is successful`.

- [ ] **Step 6: Verify native `X25519MLKEM768` handshake, TLS 1.1 rejection, single-hop `301`s, Gzip, `Alt-Svc`, and `RENDER_CACHE` against `FILES_HOST_IP`**

1. On `files-le-francais-online`, verify PQ TLS 1.3 group negotiation and TLS 1.1 rejection:
```bash
openssl s_client -connect 127.0.0.1:443 -servername www.le-francais.online -tls1_3 -groups X25519MLKEM768 </dev/null 2>&1 | grep -E "Protocol|Negotiated TLS1.3 group|Server Temp Key"
if openssl s_client -connect 127.0.0.1:443 -servername www.le-francais.online -tls1_1 </dev/null >/dev/null 2>&1; then
    echo "FAIL: TLSv1.1 accepted"; exit 1
else
    echo "PASS: TLSv1.1 rejected"
fi
```
Expected: `Negotiated TLS1.3 group: X25519MLKEM768` (or `Server Temp Key: X25519MLKEM768`) and `PASS: TLSv1.1 rejected`.

2. From local Windows PowerShell, verify `--resolve` responses on `FILES_HOST_IP`:
```powershell
curl.exe -sI --resolve le-francais.online:80:FILES_HOST_IP "http://le-francais.online/conjugaison/avoir/?x=1" | Select-String "HTTP/|Location:"
curl.exe -sI --resolve le-francais.online:80:FILES_HOST_IP "http://le-francais.online/.well-known/acme-challenge/ping" | Select-String "HTTP/"
curl.exe -sI --resolve le-francais.online:443:FILES_HOST_IP "https://le-francais.online/conjugaison/avoir/?x=1" | Select-String "HTTP/|Location:|Alt-Svc:"
curl.exe -sI --compressed --resolve www.le-francais.online:443:FILES_HOST_IP "https://www.le-francais.online/" | Select-String "HTTP/|Content-Encoding:|Alt-Svc:"
curl.exe -sI --resolve www.le-francais.online:443:FILES_HOST_IP "https://www.le-francais.online/robots.txt" | Select-String "HTTP/"
curl.exe -sI --resolve www.le-francais.online:443:FILES_HOST_IP "https://www.le-francais.online/ads.txt" | Select-String "HTTP/"
curl.exe -sI --resolve www.le-francais.online:443:FILES_HOST_IP "https://www.le-francais.online/static/js/forum-editor.js" | Select-String "HTTP/|X-Proxy-Cache:"
curl.exe -sI --resolve www.le-francais.online:443:FILES_HOST_IP "https://www.le-francais.online/static/js/forum-editor.js" | Select-String "HTTP/|X-Proxy-Cache:"
curl.exe -sI --resolve courses.le-francais.online:443:FILES_HOST_IP "https://courses.le-francais.online/" | Select-String "HTTP/|Alt-Svc:"
```
Expected:
- `http://le-francais.online/conjugaison/avoir/?x=1` -> `301` directly to `https://www.le-francais.online/conjugaison/avoir/?x=1` (no `:443`).
- `/.well-known/acme-challenge/ping` -> `404` (not `301`).
- `https://www.le-francais.online/` -> `200`, `Content-Encoding: gzip`, `Alt-Svc: h3=":443"; ma=86400`.
- Second `/static/js/forum-editor.js` request -> `X-Proxy-Cache: HIT`.
- `/var/log/nginx/access.log` on `FILES_HOST_IP` records `curve=X25519MLKEM768` (or `0x11ec`).

---

### Task 4: `files.le-francais.online` (`37 GB` Media Sync + Zero-PHP Nginx `njs` Audio Entitlement Gate)

**Files (Remote on `FILES_HOST_IP`, LF `\n` line endings):**
- Create: `/etc/nginx/njs/listen.js`
- Create: `/etc/nginx/sites-available/files.le-francais.online.conf`
- Create: `ADMIN_HOME/test_listen_njs.py` (automated parity & security verification harness)

**Interfaces:**
- Consumes: `render_main` upstream & `$files_online_cors_origin` map from Task 3; `/etc/letsencrypt/live/files.le-francais.online/` cert from Task 2; `/var/www/files.le-francais.online` directory (`UPLOAD_UID:UPLOAD_UID`) and `MIGRATION_KEY` SSH key from Tasks 1–2.
- Produces:
  - Full `37 GB` static media tree at `/var/www/files.le-francais.online` (`www-root:www-root`) with zero `.php` files on disk.
  - Exact-match `njs` handlers for `GET /listen_v2.php` and `GET /listen_test.php` backed by keepalive subrequests to Render and byte-range-capable internal audio redirects `/_protected_audio/lecons/...`.

- [ ] **Step 1: Launch server-to-server `rsync` of the `37 GB` media tree from `OLD_HOST_IP` to `FILES_HOST_IP` (excluding all 6 legacy PHP files)**

Run on `files-le-francais-online`:
```bash
rsync -aH --stats \
  -e "ssh -i MIGRATION_KEY -o StrictHostKeyChecking=accept-new" \
  --exclude='/path.php' \
  --exclude='/listen.php' \
  --exclude='/listen_disabled.php' \
  --exclude='/stream.php' \
  --exclude='/listen_v2.php' \
  --exclude='/listen_test.php' \
  SSH_USER@OLD_HOST_IP:/var/www/www-root/data/www/files.le-francais.ru/ \
  /var/www/files.le-francais.online/
chown -R www-root:www-root /var/www/files.le-francais.online
du -sh /var/www/files.le-francais.online
find /var/www/files.le-francais.online -maxdepth 2 -name '*.php'
```
Expected: `~37G /var/www/files.le-francais.online` and **empty** output for `find ... -name '*.php'`.

- [ ] **Step 2: Write `/etc/nginx/njs/listen.js` implementing `handleListenV2` and `handleListenTest`**

Upload `/etc/nginx/njs/listen.js` via `ssh-mcp:sftp-upload`:
```javascript
function extractListenV2Ip(r) {
    // Matches legacy listen_v2.php priority: direct client IP first (prevents XFF spoofing on Grey Cloud)
    if (r.remoteAddress) {
        return r.remoteAddress;
    }
    var h = r.headersIn;
    return h['X-Forwarded-For'] || h['X-Forwarded'] || h['Forwarded-For'] || h['Forwarded'] || h['Client-IP'] || 'UNKNOWN';
}

function extractListenTestIps(r) {
    var h = r.headersIn;
    var xff = h['X-Forwarded-For'] || '';
    var remote = r.remoteAddress || '';
    var xf = h['X-Forwarded'] || '';
    var cip = h['Client-IP'] || '';
    var ff = h['Forwarded-For'] || '';
    var fwd = h['Forwarded'] || '';

    var primary = xff || remote || xf || cip || ff || fwd || 'UNKNOWN';
    var all = [];
    if (xff) all.push('HTTP_X_FORWARDED_FOR:' + xff);
    if (remote) all.push('REMOTE_ADDR:' + remote);
    if (xf) all.push('HTTP_X_FORWARDED:' + xf);
    if (cip) all.push('HTTP_CLIENT_IP:' + cip);
    if (ff) all.push('HTTP_FORWARDED_FOR:' + ff);
    if (fwd) all.push('HTTP_FORWARDED:' + fwd);
    return { ipaddress: primary, all_ips_json: JSON.stringify(all) };
}

function encodeForm(fields) {
    var parts = [];
    for (var k in fields) {
        parts.push(encodeURIComponent(k) + '=' + encodeURIComponent(fields[k]));
    }
    return parts.join('&');
}

async function handleListenV2(r) {
    var number = String(r.args.number || '').trim();
    // LessonPage.lesson_number is SmallIntegerField; strict digits prevent path traversal & header injection
    if (!/^\d+$/.test(number)) {
        r.return(404);
        return;
    }

    var key = String(r.args.key || '');
    var hasDownload = Object.prototype.hasOwnProperty.call(r.args, 'download');
    var ipaddress = extractListenV2Ip(r);
    var ipListJson = JSON.stringify(ipaddress.split(',').slice(0, 3));

    // CRITICAL: home/views.py:184 checks `if request.POST.get('download'):` — must send '' when false, never 'false'
    var postBody = encodeForm({
        key: key,
        number: number,
        ipaddress_list: ipListJson,
        ipaddress: ipaddress,
        download: hasDownload ? '1' : ''
    });

    var sub;
    try {
        sub = await r.subrequest('/_internal_api_listen', {
            method: 'POST',
            body: postBody
        });
    } catch (e) {
        r.error('listen_v2 subrequest error: ' + e);
        r.return(502);
        return;
    }

    // CRITICAL: home/views.py:162,202 returns HttpResponse('short', status=403); inspect body regardless of 200/403
    var result = String(sub.responseText || '').trim();
    var filename = '';
    var relPath = '';

    if (result === 'full') {
        filename = 'french-' + number + '.mp3';
        relPath = 'lecons/' + filename;
    } else if (result === 'short') {
        filename = 'french-' + number + '_coupe.mp3';
        relPath = 'lecons/coupe/' + filename;
    } else if (result === 'false') {
        r.headersOut['Ip-address'] = ipaddress;
        r.return(403);
        return;
    } else {
        r.headersOut['Ip-address'] = ipaddress;
        r.return(404);
        return;
    }

    r.variables.mp3_client_ip = ipaddress;
    r.variables.mp3_disposition = (hasDownload ? 'attachment' : 'inline') + '; filename="' + filename + '"';
    r.internalRedirect('/_protected_audio/' + relPath);
}

async function handleListenTest(r) {
    var number = String(r.args.number || '').trim();
    if (!/^\d+$/.test(number)) {
        r.return(404);
        return;
    }

    var key = String(r.args.key || '');
    var hasDownload = Object.prototype.hasOwnProperty.call(r.args, 'download');
    var ipInfo = extractListenTestIps(r);

    var postBody = encodeForm({
        key: key,
        number: number,
        ipaddress: ipInfo.ipaddress,
        download: hasDownload ? '1' : '',
        ipaddress_list: ipInfo.all_ips_json
    });

    var sub;
    try {
        sub = await r.subrequest('/_internal_api_check_listen', {
            method: 'POST',
            body: postBody
        });
    } catch (e) {
        r.error('listen_test subrequest error: ' + e);
        r.return(502);
        return;
    }

    r.headersOut['Ip-address'] = ipInfo.ipaddress;
    r.headersOut['Access-Control-Allow-Origin'] = '*';
    r.headersOut['Content-Type'] = 'application/json';
    // Preserve double-JSON encoding expected by home/views.py:219 JSON.parse(JSON.parse(xhr.responseText))
    r.return(200, JSON.stringify(String(sub.responseText || '')));
}

export default { handleListenV2, handleListenTest };
```

- [ ] **Step 3: Write `/etc/nginx/sites-available/files.le-francais.online.conf` and reload Nginx**

Upload `/etc/nginx/sites-available/files.le-francais.online.conf` via `ssh-mcp:sftp-upload`:
```nginx
js_path "/etc/nginx/njs/";
js_import listen from listen.js;

server {
    listen 80;
    listen [::]:80;
    server_name files.le-francais.online;

    location ^~ /.well-known/acme-challenge/ {
        root /var/www/acme;
        default_type "text/plain";
    }

    location / {
        return 301 https://files.le-francais.online$request_uri;
    }
}

server {
    listen 443 ssl;
    listen [::]:443 ssl;
    listen 443 quic;
    listen [::]:443 quic;
    http2 on;
    server_name files.le-francais.online;

    ssl_certificate /etc/letsencrypt/live/files.le-francais.online/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/files.le-francais.online/privkey.pem;

    root /var/www/files.le-francais.online;
    index index.html;
    disable_symlinks if_not_owner from=/var/www/files.le-francais.online;
    subrequest_output_buffer_size 64k;

    js_var $mp3_disposition "";
    js_var $mp3_client_ip "";

    add_header 'Access-Control-Allow-Origin' $files_online_cors_origin always;
    add_header 'Vary' 'Origin' always;
    add_header Alt-Svc 'h3=":443"; ma=86400' always;

    # Exact-match njs audio entitlement endpoints (zero PHP on server)
    location = /listen_v2.php {
        js_content listen.handleListenV2;
    }

    location = /listen_test.php {
        js_content listen.handleListenTest;
    }

    # Internal keepalive subrequests to Render Django entitlement views
    location = /_internal_api_listen {
        internal;
        proxy_pass https://render_main/api/listen/;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Content-Type "application/x-www-form-urlencoded";
        proxy_set_header Host hidden-refuge-27954.onrender.com;
        proxy_ssl_server_name on;
        proxy_ssl_name hidden-refuge-27954.onrender.com;
        proxy_set_header X-Forwarded-Host www.le-francais.online;
        proxy_set_header X-Forwarded-Proto https;
    }

    location = /_internal_api_check_listen {
        internal;
        proxy_pass https://render_main/api/check_listen/;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Content-Type "application/x-www-form-urlencoded";
        proxy_set_header Host hidden-refuge-27954.onrender.com;
        proxy_ssl_server_name on;
        proxy_ssl_name hidden-refuge-27954.onrender.com;
        proxy_set_header X-Forwarded-Host www.le-francais.online;
        proxy_set_header X-Forwarded-Proto https;
    }

    # Internal location serving entitled full/short MP3s with sendfile + HTTP 206 byte-range support
    location ^~ /_protected_audio/ {
        internal;
        alias /var/www/files.le-francais.online/;
        default_type audio/mpeg;
        add_header Content-Disposition $mp3_disposition always;
        add_header Ip-address $mp3_client_ip always;
        add_header 'Access-Control-Allow-Origin' $files_online_cors_origin always;
        add_header 'Vary' 'Origin' always;
        add_header Alt-Svc 'h3=":443"; ma=86400' always;
    }

    # Block direct external requests to full lesson MP3s (e.g. /lecons/french-12.mp3)
    location ~* ^/.*french-\d+\.mp3$ {
        internal;
    }

    # Block dotfiles and any other .php paths
    location ~* /\.(?!well-known) {
        deny all;
    }

    location ~* \.php$ {
        return 404;
    }

    location / {
        try_files $uri $uri/ =404;
    }
}
```

Enable and reload on `files-le-francais-online`:
```bash
ln -sfn /etc/nginx/sites-available/files.le-francais.online.conf /etc/nginx/sites-enabled/files.le-francais.online.conf
nginx -t && systemctl reload nginx
```
Expected: `nginx -t` passes and reloads with zero errors.

- [ ] **Step 4: Write `ADMIN_HOME/test_listen_njs.py` pinning all `Review Focus` `listen.js` edge cases against real Nginx**

Upload `ADMIN_HOME/test_listen_njs.py` via `ssh-mcp:sftp-upload`:
```python
#!/usr/bin/env python3
import json
import ssl
import urllib.error
import urllib.request

CTX = ssl.create_default_context(cafile='/etc/letsencrypt/live/files.le-francais.online/fullchain.pem')
CTX.check_hostname = False


def req(path, headers=None):
    h = {'Host': 'files.le-francais.online'}
    if headers:
        h.update(headers)
    r = urllib.request.Request('https://127.0.0.1' + path, headers=h)
    try:
        with urllib.request.urlopen(r, context=CTX, timeout=15) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


# 1. Direct access to full lesson MP3 MUST return 404 (internal;)
st, _, _ = req('/lecons/french-1.mp3')
assert st == 404, f'Expected 404 on direct french-1.mp3, got {st}'

# 2. Retired / arbitrary PHP paths MUST return 404
for bad_php in ('/path.php?file=<script>', '/listen.php', '/stream.php', '/lecons/evil.php'):
    st, _, _ = req(bad_php)
    assert st == 404, f'Expected 404 on {bad_php}, got {st}'

# 3. Path traversal & CRLF injection on number MUST return 404 immediately
for bad_num in ('../etc/passwd', '1%0d%0aX-Injected:1', 'abc', ''):
    st, _, _ = req(f'/listen_v2.php?number={bad_num}&key=invalid')
    assert st == 404, f'Expected 404 on bad number {bad_num!r}, got {st}'

# 4. Free lesson (lesson 1 -> Render returns 200 "full") inline + byte-range 206 + attachment download
st, hdrs, body = req('/listen_v2.php?number=1&key=invalid', {'Range': 'bytes=0-1023', 'Origin': 'https://www.le-francais.online'})
assert st == 206, f'Expected 206 Partial Content on lesson 1 range, got {st}'
assert len(body) == 1024, f'Expected 1024 bytes, got {len(body)}'
assert 'inline; filename="french-1.mp3"' in hdrs.get('Content-Disposition', ''), hdrs
assert hdrs.get('Access-Control-Allow-Origin') == 'https://www.le-francais.online', hdrs
assert hdrs.get('Ip-address') == '127.0.0.1', hdrs

st_dl, hdrs_dl, _ = req('/listen_v2.php?number=1&key=invalid&download=1', {'Range': 'bytes=0-63'})
assert st_dl == 206 and 'attachment; filename="french-1.mp3"' in hdrs_dl.get('Content-Disposition', ''), hdrs_dl

# 5. Paid lesson without valid session (lesson 20 -> Render returns HTTP 403 body "short" -> must serve 206 _coupe.mp3!)
st_paid, hdrs_paid, body_paid = req('/listen_v2.php?number=20&key=invalid', {'Range': 'bytes=0-511'})
assert st_paid == 206, f'Expected 206 on paid lesson short preview (despite upstream 403), got {st_paid}'
assert len(body_paid) == 512, len(body_paid)
assert 'inline; filename="french-20_coupe.mp3"' in hdrs_paid.get('Content-Disposition', ''), hdrs_paid

# 6. listen_test.php double-JSON contract (must parse cleanly with json.loads(json.loads(text)))
st_t, hdrs_t, body_t = req('/listen_test.php?number=1&key=invalid')
assert st_t == 200, f'Expected 200 on listen_test.php, got {st_t}'
assert 'application/json' in hdrs_t.get('Content-Type', ''), hdrs_t
first_decode = json.loads(body_t.decode('utf-8'))
assert isinstance(first_decode, str), f'Expected outer JSON string for double-parse parity, got {type(first_decode)}'

print('ALL 6 FILES/NJS PARITY & SECURITY CHECKS PASSED')
```

- [ ] **Step 5: Run `ADMIN_HOME/test_listen_njs.py` on `FILES_HOST_IP`**

Run on `files-le-francais-online`:
```bash
python3 ADMIN_HOME/test_listen_njs.py
```
Expected: `ALL 6 FILES/NJS PARITY & SECURITY CHECKS PASSED`.

- [ ] **Step 6: Run external Windows PowerShell `--resolve` verification on `files.le-francais.online`**

Run locally in Windows PowerShell:
```powershell
curl.exe -sI --resolve files.le-francais.online:443:FILES_HOST_IP -H "Origin: https://www.le-francais.online" "https://files.le-francais.online/lecons/coupe/french-20_coupe.mp3" | Select-String "HTTP/|Access-Control-Allow-Origin:|Vary:|Accept-Ranges:"
curl.exe -sI --resolve files.le-francais.online:443:FILES_HOST_IP "https://files.le-francais.online/lecons/french-20.mp3" | Select-String "HTTP/"
curl.exe -sI --resolve files.le-francais.online:443:FILES_HOST_IP -H "Range: bytes=0-1023" "https://files.le-francais.online/listen_v2.php?number=20&key=invalid" | Select-String "HTTP/|Content-Disposition:|Content-Range:|Ip-address:"
curl.exe -sI --resolve files.le-francais.online:443:FILES_HOST_IP "https://files.le-francais.online/path.php" | Select-String "HTTP/"
```
Expected:
- `_coupe.mp3` -> `200`, `Access-Control-Allow-Origin: https://www.le-francais.online`, `Vary: Origin`, `Accept-Ranges: bytes`.
- Direct `/lecons/french-20.mp3` -> `404`.
- `/listen_v2.php?number=20&key=invalid` with `Range: bytes=0-1023` -> `206 Partial Content`, `Content-Disposition: inline; filename="french-20_coupe.mp3"`, `Content-Range: bytes 0-1023/...`.
- `/path.php` -> `404`.

---

### Task 5: `chat.le-francais.online` (Docker Engine + Zulip `13.2` Binary Image Stream, Loopback Hardening & Warm Staging Sync)

**Files (Remote on `FILES_HOST_IP`, LF `\n` line endings):**
- Create: `ZULIP_DIR/` (synced from `OLD_HOST_IP:ZULIP_DIR/`, `.env` `0600`)
- Modify: `ZULIP_DIR/compose.override.yaml`
- Create: `/etc/nginx/sites-available/chat.le-francais.online.conf`

**Interfaces:**
- Consumes: `MIGRATION_KEY` SSH key & `/etc/letsencrypt/live/chat.le-francais.online/` cert from Task 2; `$connection_upgrade` map from Task 3.
- Produces:
  - Docker Engine `29.1.3` + Compose `2.40.3` running `ZULIP_DIR` with `zulip-server-yandex:13.2-0` bound strictly to `127.0.0.1:64080->80/tcp` and `(healthy)` status on warm staging data.
  - Host Nginx `chat.le-francais.online` (`www.chat.le-francais.online`) proxying HTTPS/HTTP/3 + WebSockets to `http://127.0.0.1:64080`.

- [ ] **Step 1: Install Docker Engine + Compose v2 and stream `zulip-server-yandex:13.2-0` (`2.69 GB`) from `OLD_HOST_IP`**

Run on `files-le-francais-online`:
```bash
export DEBIAN_FRONTEND=noninteractive
apt-get install -y docker.io docker-compose-v2
systemctl enable --now docker

ssh -i MIGRATION_KEY -o StrictHostKeyChecking=accept-new SSH_USER@OLD_HOST_IP \
  "docker save zulip-server-yandex:13.2-0 | zstd -T0" | unzstd | docker load

docker images zulip-server-yandex:13.2-0
```
Expected: `zulip-server-yandex 13.2-0 b6de95c7a21b ... 2.69GB` loaded with exact matching image ID `b6de95c7a21b`.

- [ ] **Step 2: Sync `ZULIP_DIR` project directory and harden `compose.override.yaml`**

Run on `files-le-francais-online`:
```bash
mkdir -p ZULIP_DIR
rsync -a \
  -e "ssh -i MIGRATION_KEY -o StrictHostKeyChecking=accept-new" \
  --exclude='.git' \
  SSH_USER@OLD_HOST_IP:ZULIP_DIR/ \
  ZULIP_DIR/
chmod 0600 ZULIP_DIR/.env
```

Edit `ZULIP_DIR/compose.override.yaml` on `FILES_HOST_IP` so:
1. `ports: !override` binds strictly to loopback:
   `- "127.0.0.1:64080:80"` (replacing `- "64080:80"`).
2. `SETTING_NAVIGATION_TOUR_VIDEO_URL` points to `.online`:
   `SETTING_NAVIGATION_TOUR_VIDEO_URL: "https://files.le-francais.online/videos/zulip-introduction-translated.mp4"`

Verify with `cd ZULIP_DIR && docker compose config --services` (without printing `.env` secrets).

- [ ] **Step 3: Perform Phase A warm staging sync (`100 MB` `/data` + `84 MB` PostgreSQL 14 dump) and verify Zulip `(healthy)`**

Run on `files-le-francais-online`:
```bash
cd ZULIP_DIR
docker compose pull database memcached rabbitmq redis
docker compose up -d database memcached rabbitmq redis
for i in $(seq 1 30); do
    docker compose exec -T database pg_isready -U zulip -d zulip && break
    sleep 2
done

docker volume create docker-zulip-13_zulip >/dev/null
rsync -aH --delete \
  -e "ssh -i MIGRATION_KEY -o StrictHostKeyChecking=accept-new" \
  SSH_USER@OLD_HOST_IP:/var/lib/docker/volumes/docker-zulip-13_zulip/_data/ \
  /var/lib/docker/volumes/docker-zulip-13_zulip/_data/

ssh -i MIGRATION_KEY SSH_USER@OLD_HOST_IP \
  "docker exec docker-zulip-13-database-1 pg_dump -Fc -U zulip zulip" \
  | docker compose exec -T database pg_restore -U zulip -d zulip --clean --if-exists --no-owner

docker compose up -d zulip
for i in $(seq 1 40); do
    st=$(docker inspect -f '{{.State.Health.Status}}' docker-zulip-13-zulip-1 2>/dev/null || echo starting)
    echo "zulip health: $st"
    [ "$st" = "healthy" ] && break
    sleep 5
done
curl -fsSI http://127.0.0.1:64080/health
ss -tlnp | grep 64080
```
Expected: `zulip health: healthy`, `HTTP/1.1 200 OK` from `http://127.0.0.1:64080/health`, and `ss -tlnp` showing `127.0.0.1:64080` ONLY (never `0.0.0.0:64080` or `[::]:64080`).

- [ ] **Step 4: Upload `/etc/nginx/sites-available/chat.le-francais.online.conf`, enable, and test via `--resolve`**

Upload `/etc/nginx/sites-available/chat.le-francais.online.conf` via `ssh-mcp:sftp-upload`:
```nginx
server {
    listen 80;
    listen [::]:80;
    server_name chat.le-francais.online www.chat.le-francais.online;

    location ^~ /.well-known/acme-challenge/ {
        root /var/www/acme;
        default_type "text/plain";
    }

    location / {
        return 301 https://$host$request_uri;
    }
}

server {
    listen 443 ssl;
    listen [::]:443 ssl;
    listen 443 quic;
    listen [::]:443 quic;
    http2 on;
    server_name chat.le-francais.online www.chat.le-francais.online;

    ssl_certificate /etc/letsencrypt/live/chat.le-francais.online/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/chat.le-francais.online/privkey.pem;

    client_max_body_size 128m;

    add_header Content-Security-Policy "default-src 'self' 'unsafe-inline'; img-src 'self' files.le-francais.online files.le-francais.ru secure.gravatar.com; style-src 'self' 'unsafe-inline'" always;
    add_header Referrer-Policy "strict-origin" always;
    add_header Alt-Svc 'h3=":443"; ma=86400' always;

    location / {
        proxy_pass http://127.0.0.1:64080;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection $connection_upgrade;
        proxy_redirect off;
        proxy_connect_timeout 30s;
        proxy_send_timeout 120s;
        proxy_read_timeout 20m;
        proxy_buffering off;
    }
}
```

Enable, reload, and verify from local Windows PowerShell:
```bash
ln -sfn /etc/nginx/sites-available/chat.le-francais.online.conf /etc/nginx/sites-enabled/chat.le-francais.online.conf
nginx -t && systemctl reload nginx
```
```powershell
curl.exe -sI --resolve chat.le-francais.online:443:FILES_HOST_IP "https://chat.le-francais.online/login/" | Select-String "HTTP/|Content-Security-Policy:|Alt-Svc:"
```
Expected: `HTTP/2 200`, `Content-Security-Policy` includes `files.le-francais.online`, and `Alt-Svc: h3=":443"; ma=86400`.

---

### Task 6: `.ru` Mailboxes (`le-francais.ru` & `mail.le-francais.ru`) on Stalwart Mail Server (`v1`) + `vandelay` Maildir Import & Sieve

**Files (Remote on `FILES_HOST_IP`, LF `\n` line endings):**
- Create: `/opt/stalwart/compose.yaml`
- Create: `/etc/nginx/sites-available/mail.le-francais.ru.conf`
- Create: `ADMIN_HOME/provision_stalwart.py` (`chmod 0700`)

**Interfaces:**
- Consumes: Bootstrap TLS certs `MAIL_TLS_DIR/{mail.le-francais.ru,le-francais.ru}.{crt,key}` & DKIM RSA keys `MAIL_TLS_DIR/dkim/{le-francais.ru,mail.le-francais.ru}.private` from Task 2; `OLD_HOST_IP:OLD_MAIL_PASSWORD_FILE` & `OLD_MAILDIR_ROOT/` via `MIGRATION_KEY`.
- Produces:
  - Running `stalwart` container (`stalwartlabs/stalwart:v1`) listening on `25, 465, 587, 993, 995, 143, 110` publicly and `127.0.0.1:8080` + `127.0.0.1:4190` locally, with Web Admin UI served over HTTPS at `https://mail.le-francais.ru`.
  - Provisioned domains `le-francais.ru` & `mail.le-francais.ru`, `Dkim1RsaSha256` keys (`selector: "dkim_isp"`), accounts `support@le-francais.ru` (alias `PERSONAL_ALIAS@le-francais.ru`) & `support@mail.le-francais.ru` (alias `PERSONAL_ALIAS@mail.le-francais.ru`) with preserved `$6$` crypt hashes, imported `8.8 MB` Maildirs via `vandelay`, and active Sieve `fileinto` rules.

- [ ] **Step 1: Deploy `stalwartlabs/stalwart:v1` Docker Compose stack and Nginx `mail.le-francais.ru` Web Admin vhost**

Upload `/opt/stalwart/compose.yaml` via `ssh-mcp:sftp-upload`:
```yaml
services:
  stalwart:
    image: stalwartlabs/stalwart:v1
    container_name: stalwart
    init: true
    restart: unless-stopped
    hostname: mail.le-francais.ru
    ports:
      - "25:25"
      - "465:465"
      - "587:587"
      - "993:993"
      - "995:995"
      - "143:143"
      - "110:110"
      - "127.0.0.1:8080:8080"
      - "127.0.0.1:4190:4190"
    volumes:
      - /opt/stalwart/etc:/etc/stalwart
      - /opt/stalwart/data:/var/lib/stalwart
      - MAIL_TLS_DIR:MAIL_TLS_DIR:ro
      - /etc/letsencrypt:/etc/letsencrypt:ro
```

Upload `/etc/nginx/sites-available/mail.le-francais.ru.conf` via `ssh-mcp:sftp-upload`:
```nginx
server {
    listen 80;
    listen [::]:80;
    server_name mail.le-francais.ru;

    location ^~ /.well-known/acme-challenge/ {
        root /var/www/acme;
        default_type "text/plain";
    }

    location / {
        return 301 https://mail.le-francais.ru$request_uri;
    }
}

server {
    listen 443 ssl;
    listen [::]:443 ssl;
    listen 443 quic;
    listen [::]:443 quic;
    http2 on;
    server_name mail.le-francais.ru;

    ssl_certificate MAIL_TLS_DIR/mail.le-francais.ru.crt;
    ssl_certificate_key MAIL_TLS_DIR/mail.le-francais.ru.key;

    add_header Strict-Transport-Security "max-age=31536000" always;
    add_header Alt-Svc 'h3=":443"; ma=86400' always;

    location / {
        limit_req zone=ddos_limit burst=80 nodelay;
        limit_req_status 429;

        proxy_pass http://127.0.0.1:8080;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection $connection_upgrade;
    }
}
```

Start Stalwart, capture its initial bootstrap `admin` password into `SECRETS_DIR/stalwart_admin_password` (`chmod 0600`, **without printing it to stdout**), and reload Nginx on `files-le-francais-online`:
```bash
mkdir -p /opt/stalwart/etc /opt/stalwart/data
cd /opt/stalwart && docker compose up -d
sleep 5
docker logs stalwart 2>&1 | sed -n "s/.*account is 'admin' with password '\([^']*\)'.*/\1/p" | tail -n 1 > SECRETS_DIR/stalwart_admin_password
chmod 0600 SECRETS_DIR/stalwart_admin_password
test -s SECRETS_DIR/stalwart_admin_password && echo "PASS: Stalwart admin password captured"

ln -sfn /etc/nginx/sites-available/mail.le-francais.ru.conf /etc/nginx/sites-enabled/mail.le-francais.ru.conf
nginx -t && systemctl reload nginx
```
Expected: `stalwart` container running, `PASS: Stalwart admin password captured`, and `curl.exe -skI --resolve mail.le-francais.ru:443:FILES_HOST_IP https://mail.le-francais.ru/` returns `200` / `302`.

- [ ] **Step 2: Configure Stalwart TLS certificates (`mail.le-francais.ru` default + `le-francais.ru` SNI) & mail listeners**

Inspect `/opt/stalwart/etc/` (`config.toml` or `config.json` generated on first boot) and configure Stalwart's server hostname (`mail.le-francais.ru`) plus TLS certificates pointing to `MAIL_TLS_DIR/mail.le-francais.ru.{crt,key}` (default) and `MAIL_TLS_DIR/le-francais.ru.{crt,key}` (via `x:TlsCertificate/set` or `[certificate.*]` + `[server.listener.*]` covering `smtp` `:25`, `submission` `:587`, `submissions` `:465` `tls.implicit = true`, `imap` `:143`, `imaptls` `:993` `tls.implicit = true`, `pop3` `:110`, `pop3s` `:995` `tls.implicit = true`, `sieve` `:4190`, `http` `:8080`). Restart `stalwart` and verify IMAPS `:993`, SMTPS `:465`, and SMTP `:25` STARTTLS present the valid Let's Encrypt certificate:
```bash
openssl s_client -connect 127.0.0.1:993 -servername mail.le-francais.ru </dev/null 2>&1 | grep -E "subject=|Verify return code"
openssl s_client -connect 127.0.0.1:465 -servername mail.le-francais.ru </dev/null 2>&1 | grep -E "subject=|Verify return code"
openssl s_client -connect 127.0.0.1:25 -starttls smtp -servername mail.le-francais.ru </dev/null 2>&1 | grep -E "subject=|Verify return code"
```
Expected: `Verify return code: 0 (ok)` and `CN=mail.le-francais.ru` on `:993`, `:465`, and `:25` STARTTLS.

- [ ] **Step 3: Pull Dovecot password file & `8.8 MB` Maildirs from `OLD_HOST_IP` and provision domains, `$6$` accounts, aliases & `dkim_isp` RSA keys via JMAP**

1. Sync `OLD_MAIL_PASSWORD_FILE` and `OLD_MAILDIR_ROOT/` into `MAIL_WORKDIR/` (`chmod 0700`) on `files-le-francais-online`:
```bash
install -d -m 0700 MAIL_WORKDIR
scp -i MIGRATION_KEY SSH_USER@OLD_HOST_IP:OLD_MAIL_PASSWORD_FILE MAIL_WORKDIR/OLD_MAIL_PASSWORD_FILE
chmod 0600 MAIL_WORKDIR/OLD_MAIL_PASSWORD_FILE
rsync -aH --delete \
  -e "ssh -i MIGRATION_KEY" \
  SSH_USER@OLD_HOST_IP:OLD_MAILDIR_ROOT/ \
  MAIL_WORKDIR/email/
```

2. Upload `ADMIN_HOME/provision_stalwart.py` (`chmod 0700`) via `ssh-mcp:sftp-upload`:
```python
#!/usr/bin/env python3
import base64
import json
import re
import urllib.request

ADMIN_PASS = open('SECRETS_DIR/stalwart_admin_password').read().strip()
AUTH_HDR = 'Basic ' + base64.b64encode(f'admin:{ADMIN_PASS}'.encode()).decode()

req_sess = urllib.request.Request('http://127.0.0.1:8080/.well-known/jmap', headers={'Authorization': AUTH_HDR})
with urllib.request.urlopen(req_sess, timeout=10) as r:
    session = json.loads(r.read().decode())
API_URL = session.get('apiUrl', 'http://127.0.0.1:8080/jmap')
if API_URL.startswith('/'):
    API_URL = 'http://127.0.0.1:8080' + API_URL
elif not API_URL.startswith('http://127.0.0.1'):
    API_URL = 'http://127.0.0.1:8080/jmap'


def jmap(calls):
    payload = json.dumps({
        'using': ['urn:ietf:params:jmap:core', 'urn:stalwart:jmap'],
        'methodCalls': calls,
    }).encode()
    req = urllib.request.Request(
        API_URL,
        data=payload,
        headers={'Authorization': AUTH_HDR, 'Content-Type': 'application/json'},
        method='POST',
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode())
    for name, res, tag in data.get('methodResponses', []):
        if name == 'error' or res.get('notCreated') or res.get('notUpdated'):
            raise RuntimeError(f'JMAP error in {tag} ({name}): {json.dumps(res)}')
    return data['methodResponses']


hashes = {}
with open('MAIL_WORKDIR/OLD_MAIL_PASSWORD_FILE') as f:
    for line in f:
        line = line.strip()
        if not line or ':' not in line:
            continue
        parts = line.split(':')
        user = parts[0].strip().lower()
        raw_hash = re.sub(r'^\{[A-Z0-9_-]+\}', '', parts[1].strip())
        assert raw_hash.startswith('$'), f'Unexpected hash prefix for {user}'
        hashes[user] = raw_hash

assert 'support@le-francais.ru' in hashes and 'support@mail.le-francais.ru' in hashes

existing_doms = {}
resp_dom_q = jmap([['x:Domain/get', {'ids': None}, 'dget']])[0][1]
for d in resp_dom_q.get('list', []):
    existing_doms[d['name']] = d['id']

for dname in ('le-francais.ru', 'mail.le-francais.ru'):
    if dname not in existing_doms:
        res = jmap([['x:Domain/set', {'create': {'d1': {'name': dname, 'dkimManagement': 'Manual'}}}, 'dset']])[0][1]
        existing_doms[dname] = res['created']['d1']['id']

print('Domains ready:', existing_doms)

existing_dkim = jmap([['x:DkimSignature/get', {'ids': None}, 'kget']])[0][1].get('list', [])
have_dkim_domains = {k.get('domainId') for k in existing_dkim if k.get('selector') == 'dkim_isp'}

for dname, key_file in (
    ('le-francais.ru', 'MAIL_TLS_DIR/dkim/le-francais.ru.private'),
    ('mail.le-francais.ru', 'MAIL_TLS_DIR/dkim/mail.le-francais.ru.private'),
):
    dom_id = existing_doms[dname]
    if dom_id not in have_dkim_domains:
        pem = open(key_file).read().strip()
        jmap([[
            'x:DkimSignature/set',
            {
                'create': {
                    'k1': {
                        '@type': 'Dkim1RsaSha256',
                        'domainId': dom_id,
                        'selector': 'dkim_isp',
                        'privateKey': {'@type': 'Text', 'secret': pem},
                    }
                }
            },
            f'dkim_{dname}',
        ]])
print('DKIM keys ready (selector=dkim_isp)')

existing_accts = {
    (a.get('name'), a.get('domainId')): a['id']
    for a in jmap([['x:Account/get', {'ids': None}, 'aget']])[0][1].get('list', [])
}

specs = [
    ('support', 'le-francais.ru', 'support@le-francais.ru', 'PERSONAL_ALIAS'),
    ('support', 'mail.le-francais.ru', 'support@mail.le-francais.ru', 'PERSONAL_ALIAS'),
]
for uname, dname, full_email, alias_local in specs:
    dom_id = existing_doms[dname]
    if (uname, dom_id) not in existing_accts:
        jmap([[
            'x:Account/set',
            {
                'create': {
                    'u1': {
                        '@type': 'User',
                        'name': uname,
                        'domainId': dom_id,
                        'description': full_email,
                        'credentials': {
                            '0': {'@type': 'Password', 'secret': hashes[full_email]}
                        },
                        'aliases': {
                            '0': {'name': alias_local, 'domainId': dom_id}
                        },
                    }
                }
            },
            f'acct_{full_email}',
        ]])
print('Accounts & aliases ready: support@le-francais.ru (+PERSONAL_ALIAS@), support@mail.le-francais.ru (+PERSONAL_ALIAS@)')
```

Run `ADMIN_HOME/provision_stalwart.py` on `files-le-francais-online`:
```bash
chmod 0700 ADMIN_HOME/provision_stalwart.py
python3 ADMIN_HOME/provision_stalwart.py
```
Expected: `Domains ready`, `DKIM keys ready (selector=dkim_isp)`, and `Accounts & aliases ready` printed cleanly.

- [ ] **Step 4: Install `vandelay`, import both `8.8 MB` Maildirs into Stalwart, and activate both Sieve `fileinto` scripts**

1. Install `vandelay` on `files-le-francais-online` and import/export both Maildirs:
```bash
curl --proto '=https' --tlsv1.2 -LsSf https://github.com/stalwartlabs/vandelay/releases/latest/download/vandelay-installer.sh | sh
export PATH="$HOME/.cargo/bin:/usr/local/bin:$PATH"
vandelay --version

ADMIN_PASS="$(cat SECRETS_DIR/stalwart_admin_password)"
rm -f MAIL_WORKDIR/support-ru.db MAIL_WORKDIR/support-mail-ru.db

# Decode Dovecot listescape '\2e' -> '.' so Vandelay imports clean IMAP folder names
python3 - <<'PY'
import os, shutil

src_root = 'MAIL_WORKDIR/email'
dst_root = 'MAIL_WORKDIR/email-clean'
if os.path.exists(dst_root):
    shutil.rmtree(dst_root)

for dom, acct in (('le-francais.ru', 'support'), ('mail.le-francais.ru', 'support')):
    s_md = os.path.join(src_root, dom, acct, '.maildir')
    d_md = os.path.join(dst_root, f'{acct}@{dom}')
    os.makedirs(d_md, exist_ok=True)
    for entry in os.listdir(s_md):
        clean_entry = entry.replace('\\2e', '.')
        s_path = os.path.join(s_md, entry)
        d_path = os.path.join(d_md, clean_entry)
        if os.path.isdir(s_path):
            shutil.copytree(s_path, d_path)
        else:
            shutil.copy2(s_path, d_path)
print('Normalized Maildirs ready under', dst_root)
PY

vandelay import maildir MAIL_WORKDIR/email-clean/support@le-francais.ru MAIL_WORKDIR/support-ru.db
vandelay export \
  --url http://127.0.0.1:8080/.well-known/jmap \
  --auth-basic admin \
  --auth-password "$ADMIN_PASS" \
  --account-name support@le-francais.ru \
  MAIL_WORKDIR/support-ru.db

vandelay import maildir MAIL_WORKDIR/email-clean/support@mail.le-francais.ru MAIL_WORKDIR/support-mail-ru.db
vandelay export \
  --url http://127.0.0.1:8080/.well-known/jmap \
  --auth-basic admin \
  --auth-password "$ADMIN_PASS" \
  --account-name support@mail.le-francais.ru \
  MAIL_WORKDIR/support-mail-ru.db
```

2. Upload and activate the two user Sieve scripts via JMAP `SieveScript/set` (`urn:ietf:params:jmap:sieve`, RFC 9661):
   - For `support@le-francais.ru`:
     ```sieve
     require ["fileinto", "mailbox"];
     if header :contains ["To", "Cc"] ["PERSONAL_ALIAS@le-francais.ru"] {
         fileinto :create "PERSONAL_ALIAS@le-francais.ru";
     }
     ```
   - For `support@mail.le-francais.ru`:
     ```sieve
     require ["fileinto", "mailbox"];
     if header :contains ["To", "Cc"] ["PERSONAL_ALIAS"] {
         fileinto :create "PERSONAL_ALIAS";
     }
     ```

- [ ] **Step 5: Verify outbound `:25` / AWS SES fallback, alias + Sieve delivery, JMAP mailbox counts, and DKIM alignment**

1. Test outbound TCP `:25` connectivity from `FILES_HOST_IP` (`nc -zv -w 5 gmail-smtp-in.l.google.com 25`). If Contabo filters direct outbound `:25` on the new VPS, configure Stalwart's outbound relay route to `email-smtp.eu-west-1.amazonaws.com:587` (STARTTLS using the existing AWS SES SMTP credentials from `ZULIP_DIR/.env` / `SETTING_EMAIL_HOST_USER` + `ZULIP__EMAIL_PASSWORD`, which are already SPF-authorized for both `le-francais.ru` and `mail.le-francais.ru` via `include:amazonses.com`).
2. Deliver a local SMTP test message to alias `PERSONAL_ALIAS@le-francais.ru` on `127.0.0.1:25` and verify via JMAP `Mailbox/get` + `Email/query` that:
   - Both accounts have their imported historical messages + folders (`INBOX`, `PERSONAL_ALIAS@le-francais.ru`, `PERSONAL_ALIAS`).
   - The test message addressed to `PERSONAL_ALIAS@le-francais.ru` landed inside `support@le-francais.ru`'s `PERSONAL_ALIAS@le-francais.ru` folder, and delete the synthetic test message afterward so the user's inbox remains clean.

---

### Task 7: Atomic Production Cutover (Final `files` & Zulip Sync, Render SFTP Switch, Cloudflare `.online` DNS Flip, G-Core Mail DNS + Post-TTL Delta)

**Files / External Resources Modified:**
- Render service `srv-cg4vrp7dvk4n2c1ivpig` (`hidden-refuge-27954`): `SFTP_FILES_LE_FRANCAIS_HOSTNAME`, `SFTP_FILES_LE_FRANCAIS_USERNAME`, `SFTP_FILES_LE_FRANCAIS_PASSWORD`
- Cloudflare zone `le-francais.online` (`CLOUDFLARE_ZONE_ID`): 5 `A` records (`DNS_RECORD_ID_1`, `DNS_RECORD_ID_2`, `DNS_RECORD_ID_3`, `DNS_RECORD_ID_4`, `DNS_RECORD_ID_5`)
- G-Core DNS (`le-francais.ru`): `mail.le-francais.ru` `A` record (`OLD_HOST_IP` -> `FILES_HOST_IP`) & Contabo Panel PTR (`FILES_HOST_IP` -> `mail.le-francais.ru`)

**Interfaces:**
- Consumes: Passing pre-cutover verification gates from Tasks 1–6 (`FILES_HOST_IP` 100% ready while live traffic is still on `OLD_HOST_IP`).
- Produces: Live `.le-francais.online` traffic and `.ru` mailboxes served by `FILES_HOST_IP`, Render SFTP uploads pointed to `FILES_HOST_IP`, `.ru` `301` redirects + `.ru` payment webhooks untouched on `OLD_HOST_IP`, and documented 60-second rollback commands.

- [ ] **Step 1: Final `files` delta `rsync` and Render `SFTP_FILES_LE_FRANCAIS_*` environment variable update**

1. Run final delta `rsync` on `files-le-francais-online`:
```bash
rsync -aH --delete --stats \
  -e "ssh -i MIGRATION_KEY" \
  --exclude='/path.php' \
  --exclude='/listen.php' \
  --exclude='/listen_disabled.php' \
  --exclude='/stream.php' \
  --exclude='/listen_v2.php' \
  --exclude='/listen_test.php' \
  SSH_USER@OLD_HOST_IP:/var/www/www-root/data/www/files.le-francais.ru/ \
  /var/www/files.le-francais.online/
chown -R www-root:www-root /var/www/files.le-francais.online
```
2. Update `SFTP_FILES_LE_FRANCAIS_HOSTNAME=FILES_HOST_IP`, `SFTP_FILES_LE_FRANCAIS_USERNAME=UPLOAD_USER`, and `SFTP_FILES_LE_FRANCAIS_PASSWORD` (from `SECRETS_DIR/sftp_files_password`) on Render service `srv-cg4vrp7dvk4n2c1ivpig` via `render:update_environment_variables` (**without** `replace: true`, preserving all existing variables; if `SFTP_FILES_LE_FRANCAIS_*` live inside a Render Environment Group, ask the user to update those 3 keys in the Render Dashboard Environment Group).

- [ ] **Step 2: Execute Phase B (<2-minute) Zulip cutover freeze & final DB/uploads sync**

1. On `files-le-francais-ru` (`OLD_HOST_IP`), stop only the Zulip app container so zero new messages are written while Postgres stays up for final dump:
```bash
cd ZULIP_DIR && docker compose stop zulip
```
2. On `files-le-francais-online` (`FILES_HOST_IP`), stop `zulip`, run final delta `rsync` + `pg_dump`/`pg_restore`, and bring `zulip` back to `(healthy)`:
```bash
cd ZULIP_DIR
docker compose stop zulip
rsync -aH --delete \
  -e "ssh -i MIGRATION_KEY" \
  SSH_USER@OLD_HOST_IP:/var/lib/docker/volumes/docker-zulip-13_zulip/_data/ \
  /var/lib/docker/volumes/docker-zulip-13_zulip/_data/

ssh -i MIGRATION_KEY SSH_USER@OLD_HOST_IP \
  "docker exec docker-zulip-13-database-1 pg_dump -Fc -U zulip zulip" \
  | docker compose exec -T database pg_restore -U zulip -d zulip --clean --if-exists --no-owner

docker compose up -d zulip
for i in $(seq 1 30); do
    st=$(docker inspect -f '{{.State.Health.Status}}' docker-zulip-13-zulip-1)
    [ "$st" = "healthy" ] && break
    sleep 3
done
curl -fsSI http://127.0.0.1:64080/health
```
Expected: `HTTP/1.1 200 OK` within ~30–60 seconds.

- [ ] **Step 3: Atomic Cloudflare DNS `A` record cutover (`OLD_HOST_IP` -> `FILES_HOST_IP`, Grey Cloud `proxied: false`)**

Execute via `cloudflare-api:execute` on zone `CLOUDFLARE_ZONE_ID`:
```javascript
async () => {
  const zoneId = "CLOUDFLARE_ZONE_ID";
  const records = [
    { id: "DNS_RECORD_ID_1", name: "le-francais.online" },
    { id: "DNS_RECORD_ID_2", name: "www.le-francais.online" },
    { id: "DNS_RECORD_ID_3", name: "courses.le-francais.online" },
    { id: "DNS_RECORD_ID_4", name: "files.le-francais.online" },
    { id: "DNS_RECORD_ID_5", name: "chat.le-francais.online" },
  ];
  const updated = [];
  for (const rec of records) {
    const res = await cloudflare.request({
      method: "PATCH",
      path: `/zones/${zoneId}/dns_records/${rec.id}`,
      body: {
        type: "A",
        name: rec.name,
        content: "FILES_HOST_IP",
        proxied: false,
        ttl: 300,
      },
    });
    updated.push({ name: res.result.name, content: res.result.content, proxied: res.result.proxied, ttl: res.result.ttl });
  }
  const ech = await cloudflare.request({
    method: "GET",
    path: `/zones/${zoneId}/settings/ech`,
  });
  return { updated, ech: ech.result };
}
```
Expected: All 5 `A` records report `content: "FILES_HOST_IP"`, `proxied: false`, `ttl: 300`, and `ech.value: "off"`.

- [ ] **Step 4: Run live post-DNS verification across `.online` and `.ru` `301` redirects**

Run from local Windows PowerShell (against public DNS `1.1.1.1` + live HTTPS):
```powershell
nslookup www.le-francais.online 1.1.1.1
nslookup courses.le-francais.online 1.1.1.1
nslookup files.le-francais.online 1.1.1.1
nslookup chat.le-francais.online 1.1.1.1
curl.exe -sI "https://www.le-francais.online/" | Select-String "HTTP/|Alt-Svc:"
curl.exe -sI "https://courses.le-francais.online/" | Select-String "HTTP/|Alt-Svc:"
curl.exe -sI -H "Range: bytes=0-1023" "https://files.le-francais.online/listen_v2.php?number=20&key=invalid" | Select-String "HTTP/|Content-Disposition:"
curl.exe -sI "https://chat.le-francais.online/login/" | Select-String "HTTP/|Alt-Svc:"
curl.exe -sI "https://www.le-francais.ru/conjugaison/avoir/" | Select-String "HTTP/|Location:"
```
Expected:
- All 4 `.online` subdomains resolve to `FILES_HOST_IP` and return `200` / `206` with `Alt-Svc: h3=":443"; ma=86400`.
- `https://www.le-francais.ru/conjugaison/avoir/` (still on `OLD_HOST_IP`) returns `301` -> `https://www.le-francais.online/conjugaison/avoir/`.

- [ ] **Step 5: Coordinate G-Core `mail.le-francais.ru` DNS + Contabo PTR cutover, issue auto-renewing Let's Encrypt cert, and run `+15 min` post-TTL Maildir delta sync**

1. Prompt the user to:
   - Set Contabo reverse DNS PTR for `FILES_HOST_IP` -> `mail.le-francais.ru`.
   - Update `mail.le-francais.ru` `A` record in G-Core DNS from `OLD_HOST_IP` -> `FILES_HOST_IP` (leaving all other `.ru` `A` records on `OLD_HOST_IP`).
2. Once `dig A mail.le-francais.ru @ns1.gcorelabs.net +short` returns `FILES_HOST_IP`, issue the auto-renewing Let's Encrypt certificate on `FILES_HOST_IP` and wire `/etc/nginx/sites-available/mail.le-francais.ru.conf` + `MAIL_TLS_DIR/mail.le-francais.ru.{crt,key}` via the deploy hook:
```bash
certbot certonly --non-interactive --agree-tos -m support@le-francais.ru \
  --webroot -w /var/www/acme --cert-name mail.le-francais.ru -d mail.le-francais.ru
/etc/letsencrypt/renewal-hooks/deploy/reload-services.sh
```
3. After 15 minutes (`1.5x` old `600s` TTL), run one final idempotent delta `rsync` of `OLD_HOST_IP:OLD_MAILDIR_ROOT/` -> `MAIL_WORKDIR/email/`, normalize `\2e` folder names, and re-run `vandelay import maildir` + `vandelay export` for both `support@le-francais.ru` and `support@mail.le-francais.ru` so any straggler messages delivered to `OLD_HOST_IP` during DNS TTL propagation are imported with zero duplicates.
4. Remove the temporary SSH key from `OLD_HOST_IP` and delete `MIGRATION_KEY*` and `MAIL_WORKDIR/OLD_MAIL_PASSWORD_FILE` on `FILES_HOST_IP`.

- [ ] **Step 6: Record 60-second per-subdomain rollback reference (7-day bake period on `OLD_HOST_IP`)**

Keep `OLD_HOST_IP` `.online` Nginx configs, `37 GB` `/var/www/www-root/data/www/files.le-francais.ru`, `ZULIP_DIR` (with `zulip` container stopped), and `exim4`/`dovecot` intact for 7 days. If any individual `.online` subdomain needs emergency rollback within 60 seconds, patch only that record's `content` back to `"OLD_HOST_IP"` (`proxied: false`) via `cloudflare-api:execute` (and run `docker compose start zulip` on `OLD_HOST_IP` if rolling back `chat.le-francais.online`).
