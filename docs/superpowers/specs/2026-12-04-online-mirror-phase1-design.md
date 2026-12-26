# Le-Francais `.online` Mirror & Week 1 Readiness (Phase 1) — Design Specification

**Date:** 2026-12-04  
**Strategy Source:** `C:\Users\anton\PycharmProjects\le_francais_2026.md` (§5 Step 1 + §6 Week 1)  
**Target Repositories & Hosts:**
- Main portal (`www`): `C:\Users\anton\PycharmProjects\le-francais` (branch base: `render`, Render service `srv-cg4vrp7dvk4n2c1ivpig` / `hidden-refuge-27954.onrender.com`, Postgres `dpg-cg5l6cvdvk4pls5mu300-a`)
- Courses portal (`courses`): `C:\Users\anton\PycharmProjects\courses-le-francais` (branch base: `master`, Render service `srv-cu2j245ds78s73dtts20` / `courses-le-francais.onrender.com`, Postgres `dpg-cu2j0mpopnds738kl5vg-a`)
- Video server (`video`): `C:\Users\anton\PycharmProjects\myvideosite` deployed at `/root/myvideosite` on Orange Pi (`<ssh-user>@<orange-pi-ip>`, SSH port `<ssh-port>`) behind Caddy (`:443 -> localhost:8082`)
- Volontaire (`volontaire`): Rocket.Chat snap (`localhost:3000`) on Orange Pi (`<ssh-user>@<orange-pi-ip>:<ssh-port>`) behind Caddy
- Reverse proxy, static/PHP media & Zulip chat (`www`, `courses`, `files`, `chat`): FirstVDS (`<ssh-user>@<firstvds-ip>`, ISPmanager 6 + Nginx `1.26.3` + Apache `127.0.0.1:8080` + Docker Zulip `127.0.0.1:64080`)
- Voting app (`voting`): Firebase Hosting (`photo-voting-930f3`)
- DNS & Edge: Cloudflare (`le-francais.online`, zone ID `732fceb76dca6208fdace40dff7765ba`) and Gcore (`le-francais.ru`, active production DNS)

---

## 1. Purpose, Scope & Explicit Non-Goals

### 1.1. Goal
Stand up a complete, production-identical, dual-homed `.le-francais.online` mirror across all public subdomains (`www`, `courses`, `files`, `chat`, `video`, `volontaire`, `voting`) backed by the existing servers and PostgreSQL databases, disable Cloudflare TLS ECH, verify Russian ISP delivery without 16 KB throttling, wire the new AdFinity tag (`2789`) on `.online`, and gate `.online` in two stages (Stage A strict QA → Stage B AdSense & RSYa moderation window) with zero impact on live `.le-francais.ru` traffic and zero duplicate Google Search indexing prior to Day X.

### 1.2. Explicit Non-Goals (Deferred to Later Phases)
1. **No Revolut removal in Phase 1:** `revolut.me/vikadumova`, `bank_details.json`, `BANK_TRANSFER_DATA_V2`, and `EU_SITE_DOMAIN` (`www.le-francais.eu`) remain unchanged until foreign Merchant-of-Record (MoR) onboarding is completed.
2. **No 301 redirects from `.ru` to `.online` yet:** `.le-francais.ru` remains the live canonical user-facing domain throughout Phase 1. Per-page `301` redirects, GSC Change of Address submissions, RU Google OAuth JS bot-evasion removal, `django_site`/`wagtailcore_site` primary hostname flips, and Rocket.Chat `siteurl` cutover happen in the Day X plan (§5 Step 3–4 / §6 Week 3).
3. **No FirstVDS-to-Hetzner/R2 server migration or `pay.le-francais.ru` split yet:** Covered in Week 2 (§6).
4. **Keep `courses` `noindex` intact:** `<meta name="robots" content="noindex">` in `courses-le-francais` (`courses/templates/courses/base.html:9`) is intentional because `courses` has not officially launched.

---

## 2. Architecture Overview

```mermaid
flowchart LR
    subgraph CF["Cloudflare DNS (le-francais.online, ECH=off, Grey Cloud)"]
        DNS_FVDS["@, www, courses, files, chat -> A <firstvds-ip>"]
        DNS_OPI["video, volontaire -> A <orange-pi-ip>"]
        DNS_FB["voting -> Firebase (photo-voting-930f3)"]
    end

    subgraph FVDS["FirstVDS <firstvds-ip> (ISPmanager 6 + Nginx 1.26.3)"]
        GATE["Nginx vhosts + online-gate-map.conf\n(Stage A QA -> Stage B Ad Moderation)"]
        FILES["files.le-francais.online\nDocroot: /var/www/www-root/data/www/files.le-francais.ru\nApache 127.0.0.1:8080 PHP CGI + X-Accel-Redirect"]
        ZULIP["chat.le-francais.online\nDocker Zulip 127.0.0.1:64080"]
    end

    subgraph RENDER["Render (Oregon, US) — Shared Dual-Domain Services"]
        WWW["hidden-refuge-27954\n(Django 1.11 / Wagtail 2.1, Heroku-20 Docker Python 3.9.16)"]
        COURSES["courses-le-francais\n(Django 6.1 / Wagtail 8.0, Python 3.12)"]
        DB1[("le-francais-database\n(59,393 Polly URLs, 1,636 HTML rows)")]
        DB2[("courses_database\n(12 Video URLs)")]
    end

    subgraph OPI["Orange Pi <orange-pi-ip> (Caddy :443)"]
        VIDEO["video.le-francais.online\nmyvideosite (:8082 Nginx + Django 4.2)"]
        VOL["volontaire.le-francais.online\nRocket.Chat (:3000)"]
    end

    DNS_FVDS --> GATE
    DNS_FVDS --> FILES
    DNS_FVDS --> ZULIP
    GATE -->|HTTPS + X-Forwarded-Host| WWW
    GATE -->|HTTPS + X-Forwarded-Host| COURSES
    WWW --> DB1
    COURSES --> DB2
    COURSES <-->|RS256 JWT + Shared TLD Cookie| WWW
    FILES -->|POST /api/listen/| WWW
    DNS_OPI --> VIDEO
    DNS_OPI --> VOL
```

---

## 3. Infrastructure, DNS, TLS & Moderation Gate Design

### 3.1. Cloudflare Zone Configuration (`le-francais.online`)
1. **Disable TLS ECH:** Execute `PATCH /zones/732fceb76dca6208fdace40dff7765ba/settings/ech` with `{"value": "off"}`. Verify AI bot blocking / managed `robots.txt` injection is disabled so `Google-Extended` stays allowed if any record ever uses Cloudflare proxy. *(Note: while records are `proxied: false` Grey Cloud, TLS and `robots.txt` are served directly by `<firstvds-ip>` and `<orange-pi-ip>`.)*
2. **DNS Records (`proxied: false`, IPv4 `A` only — neither origin has global public IPv6):**
   - `le-francais.online` → `A <firstvds-ip>`
   - `www.le-francais.online` → `A <firstvds-ip>`
   - `courses.le-francais.online` → `A <firstvds-ip>`
   - `files.le-francais.online` → `A <firstvds-ip>`
   - `chat.le-francais.online` → `A <firstvds-ip>` *(already exists)*
   - `video.le-francais.online` → `A <orange-pi-ip>`
   - `volontaire.le-francais.online` → `A <orange-pi-ip>`
   - `voting.le-francais.online` → Register custom domain `voting.le-francais.online` in Firebase Hosting project `photo-voting-930f3` and add the exact Firebase verification `TXT` (`hosting-site=photo-voting-930f3` / ACME challenge) + `A 199.36.158.100` (or `CNAME photo-voting-930f3.web.app` as prompted by Firebase Console). Confirmed zero `CAA` records exist on `le-francais.online`.
   - **Google Search Console verification:** Add `le-francais.online` as a Domain property in the same Google account that owns `le-francais.ru` and add its `google-site-verification=...` `TXT` record in Cloudflare DNS immediately (prerequisite for Google Cloud OAuth Consent Screen domain authorization).

### 3.2. FirstVDS (`<firstvds-ip>`) — ISPmanager 6 & Nginx Vhosts
All new domains on `<firstvds-ip>` MUST be created via `/usr/local/mgr5/sbin/mgrctl -m ispmgr` so they appear in the ISPmanager web UI with managed logs and daily Let's Encrypt renewal crons, and custom proxy/gate directives MUST live in `/etc/nginx/vhosts-resources/<domain>/*.conf` (or `/etc/nginx/conf.d/*.conf` for `http {}` maps) so GUI saves never overwrite them.

1. **`RENDER_CACHE` Key Hardening (`/etc/nginx/conf.d/render_cache.conf`):**
   - Add `proxy_cache_key "$scheme://$host$request_uri";` (and apply inside both `.ru` and `.online` Render proxy blocks) so cached `/static/` and `/media/` responses never collide or leak `Access-Control-Allow-Origin` headers across `.ru` and `.online`.
2. **`le-francais.online` (with `www.le-francais.online` alias):**
   - Register via `mgrctl -m ispmgr webdomain.edit` (`owner=www-root`, `ipaddr=<firstvds-ip>`, `php_mode=php_mode_nophp`, `secure=on`) + issue Let's Encrypt cert covering `le-francais.online` and `www.le-francais.online`.
   - Redirect HTTP `:80` → `https://$host$request_uri` (`301`) and apex `https://le-francais.online` → `https://www.le-francais.online$request_uri` (`301`).
   - Proxy `www.le-francais.online` to `https://hidden-refuge-27954.onrender.com/` with `Host hidden-refuge-27954.onrender.com`, `proxy_ssl_server_name on`, `proxy_ssl_name hidden-refuge-27954.onrender.com`, `X-Real-IP $remote_addr`, `X-Forwarded-Host $host`, `X-Forwarded-For $proxy_add_x_forwarded_for`, `X-Forwarded-Proto $scheme`, `RENDER_CACHE` (`$skip_cache = 1` except `^/(static|media)/`), `proxy_cache_key "$scheme://$host$request_uri"`, and `128k/256k` proxy buffers.
3. **`courses.le-francais.online`:**
   - Register via `mgrctl` + Let's Encrypt cert; proxy to `https://courses-le-francais.onrender.com` with `Host courses-le-francais.onrender.com`, `proxy_ssl_server_name on`, `proxy_ssl_name courses-le-francais.onrender.com`, `X-Forwarded-Host $host`, `X-Forwarded-Proto $scheme`, and `proxy_cache_key "$scheme://$host$request_uri"`.
4. **`files.le-francais.online` + `listen_v2.php`:**
   - Register via `mgrctl` pointing to the **existing shared docroot** `home=www/files.le-francais.ru` (`/var/www/www-root/data/www/files.le-francais.ru`) with **`php_mode=php_mode_cgi` (`PHP CGI 8.3.36 (alt)`)** so ISPmanager creates the matching Apache `127.0.0.1:8080` `<VirtualHost>` and `/php-bin/` CGI wrapper.
   - Mirror the `location ~* ^/.*french-\d+\.mp3$ { internal; }` rule from `files.le-francais.ru.conf` so direct MP3 downloads remain blocked and `X-Accel-Redirect` works identically.
   - Configure dynamic CORS map allowing `https://photo-voting-930f3.web.app`, `https://voting.le-francais.online`, `https://www.le-francais.online`, and `https://courses.le-francais.online` (default `*` for non-credentialed asset requests) plus `add_header Vary "Origin" always;`.
   - Update `/var/www/www-root/data/www/files.le-francais.ru/listen_v2.php` line 32 so `$url` resolves dynamically:
     ```php
     $is_online = stripos($_SERVER['HTTP_HOST'] ?? '', 'files.le-francais.online') === 0;
     $url = $is_online
         ? 'https://www.le-francais.online/api/listen/'
         : 'https://www.le-francais.ru/api/listen/';
     ```
5. **`chat.le-francais.online` (Minor Polish on Existing Working Zulip Proxy):**
   - Verified `https://chat.le-francais.online/` already proxies cleanly to Docker Zulip (`127.0.0.1:64080`).
   - Enable HTTP → HTTPS `301` redirect (`redirect_http=on` via `mgrctl` on `chat.le-francais.online`, since `http://chat.le-francais.online/` currently serves `200 OK` over plain HTTP where `__Host-csrftoken; Secure` is dropped by browsers), and append `files.le-francais.online` to `Content-Security-Policy` `img-src` (`'self' files.le-francais.ru files.le-francais.online secure.gravatar.com`).

### 3.3. Two-Stage Moderation-Safe Gate (`/etc/nginx/conf.d/online-gate-map.conf` + `gate.conf`)
Zero `<meta name="robots" content="noindex">` tags are added to `le-francais` templates. Instead, access to `www.le-francais.online` and `courses.le-francais.online` is controlled by an `http {}`-level Nginx `geo`/`map` file (`/etc/nginx/conf.d/online-gate-map.conf`) paired with `auth_basic $online_auth_realm; auth_basic_user_file /etc/nginx/online_qa.htpasswd;` inside `/etc/nginx/vhosts-resources/<domain>/gate.conf` (never using `satisfy any` + `deny all`, which returns `403` when `auth_basic` evaluates to `"off"`):

- **Always unauthenticated (`auth_basic off`) in both Stage A and Stage B:**
  - `location ^~ /.well-known/acme-challenge/` (Let's Encrypt renewals)
  - `location = /ads.txt` (AdSense / AdFinity / Yandex `ads.txt` verification)
  - `location = /robots.txt` (crawler pre-check before `/ads.txt` or page review)
  - `location = /api/listen/` (`listen_v2.php` server-to-server audio entitlement check)
  - `location ^~ /api/auth/` (`courses.le-francais.online` server-to-server RS256 JWT `Authorization: Bearer ...` calls, which would otherwise collide with HTTP `Authorization: Basic ...`)
- **Stage A — QA Mode (`$online_gate_stage = "qa"`):**
  - Allowlisted admin/tester IPs get `$online_auth_realm = "off"`; all other requests (browsers and bots alike) get `$online_auth_realm = "Restricted QA"` (`401 Unauthorized` until Basic Auth credentials are supplied).
- **Stage B — AdSense & RSYa Moderation Mode (`$online_gate_stage = "moderation"`):**
  - Switched on once Stage A QA passes and `le-francais.online` is submitted to Google AdSense and Yandex RSYa.
  - Real human browsers (required for live RSYa human moderators and AdSense Chromium checks) and ad crawlers (`Mediapartners-Google`, `Google-Display-Ads-Bot`, `AdsBot-Google`, `Google-adstxt`, `YandexPartner`, `YandexDirect`, `YandexMetrika`) receive `$online_auth_realm = "off"` (`200 OK`).
  - Web-search indexers (`Googlebot`, `Google-InspectionTool`, `GoogleOther`, `bingbot`, `YandexBot`, `YandexImages`, `DuckDuckBot`, `Applebot`, `PetalBot`, `Baiduspider`) receive `$online_auth_realm = "Restricted QA"` (`401 Unauthorized`), preventing duplicate search indexing on `.online` prior to Day X without emitting a cacheable `noindex` tag.

### 3.4. Orange Pi (`<orange-pi-ip>:<ssh-port>`) — Caddy, `myvideosite` & `volontaire`
1. **Caddy (`/etc/caddy/Caddyfile`):** Append `video.le-francais.online { reverse_proxy localhost:8082 }` and `volontaire.le-francais.online { reverse_proxy localhost:3000 }` alongside the existing `.ru` blocks and reload `caddy.service` so Let's Encrypt certificates auto-provision. *(Keep Rocket.Chat snap `siteurl=https://volontaire.le-francais.ru` unchanged until Day X.)*
2. **`myvideosite` (`C:\Users\anton\PycharmProjects\myvideosite` & `/root/myvideosite`):**
   - `myvideosite/settings.py`: Append `'.le-francais.online'` to `ALLOWED_HOSTS` (no scheme) and `'https://*.le-francais.online'`, `'https://le-francais.online'` to `CSRF_TRUSTED_ORIGINS` (with scheme, Django 4.2 requirement).
   - `nginx/nginx.conf`: Append `*.le-francais.online le-francais.online` to all four `valid_referers` directives (`lines 35, 57, 73, 92`) alongside `*.le-francais.ru`. *(Verified: `Access-Control-Allow-Origin: *` and relative `#EXT-X-KEY` / segment URIs are already in place in `authapp/views.py` and `nginx/nginx.conf`.)*

---

## 4. Application Dual-Domain Design (`le-francais` & `courses-le-francais`)

### 4.1. Domain Utility & Middleware Placement
Create a dedicated, Python-version-appropriate domain module in each repository:
- **`le-francais` (`le_francais/domains.py`, Python 3.7 compatible):**
  - `ONLINE_ROOT = 'le-francais.online'`, `RU_ROOT = 'le-francais.ru'`
  - `REWRITABLE_SUBDOMAINS = ('www', 'courses', 'files', 'video', 'chat', 'voting', 'volontaire')` *(explicitly excludes `pay`, `mail`, `EU_SITE_DOMAIN`, and email local-parts `@le-francais.ru`)*.
  - `get_request_tld(request=None)` → returns `'online'` when normalized `request.get_host()` equals `le-francais.online` or ends with `.le-francais.online`, else `'ru'`.
  - **`DualDomainMiddleware` placement in `le_francais/settings/base.py`:** Placed immediately after `EnforceCustomDomainMiddleware` (below `GZipMiddleware` and `HtmlMinifyMiddleware`, and **above** `WhiteNoiseMiddleware`, `CustomSessionMiddleware`, `FrameMiddleware`, `CorsMiddleware`, and `CsrfViewMiddleware`).
    - **Request phase:** Sets `request.active_tld = get_request_tld(request)` and `request.is_online_domain = (request.active_tld == 'online')`.
    - **Response cookie phase (`request.is_online_domain`):** Iterates over `response.cookies.values()` and rewrites `morsel['domain'] = '.le-francais.online'` whenever `morsel['domain'] in ('.le-francais.ru', 'le-francais.ru')`. Never mutates global `settings.SESSION_COOKIE_DOMAIN`, keeping multi-threaded workers race-free and ensuring `response.delete_cookie()` (`Max-Age=0`) clears `.le-francais.online` cookies on logout.
    - **Response body phase (`request.is_online_domain`, non-streaming `text/html` and `application/json`):** Applies targeted regex `(?<![@\w.-])(www|courses|files|video|chat|voting|volontaire)\.le-francais\.ru\b` → `\1.le-francais.online`. The negative lookbehind `(?<![@\w.-])` guarantees email addresses (`support@le-francais.ru`), un-listed subdomains (`pay.le-francais.ru`, `mail.le-francais.ru`), and suffixes are never touched, while automatically rewriting the `59,393` `polly_pollytask` audio URLs, `76` `LessonPage` bodies, `76` `ArticlePage` bodies, `1` `DefaultPage` body, and `1,483` `pybb_post.body_html` rows at render time without mutating PostgreSQL before Day X.
- **`courses-le-francais` (`courses_le_francais/domains.py`, Python 3.12):**
  - Thread/context-safe `contextvars.ContextVar` storing active request TLD (`'online'` vs `'ru'`, default `'ru'`), set by `DualDomainMiddleware` placed right after `WhiteNoiseMiddleware` (above `CorsMiddleware`, `SessionMiddleware`, `CsrfViewMiddleware`, and `AutomaticLoginByLeFrancaisSessionID`).
  - Rewrites `.le-francais.ru` cookie morsels in `response.cookies` to `.le-francais.online` on `.online` requests (plus updates `AutomaticLoginByLeFrancaisSessionID` / logout view cookie domain calls to use `get_cookie_domain(request)`).
  - Rewrites `(www|courses|files|video|chat|voting|volontaire)\.le-francais\.ru` on `.online` HTML/JSON responses (covering the `12` `videos_video` URLs stored in `courses_database` and navbar branding).

### 4.2. Host Allowlists, Framing, CORS & Redirect Guards
1. **`le-francais`:**
   - `le_francais/settings/production.py`: Append `'www.le-francais.online'` and `'le-francais.online'` to `ALLOWED_HOSTS`.
   - `le_francais/settings/base.py`:
     - Define `CSRF_TRUSTED_ORIGINS = ['.le-francais.ru', '.le-francais.online']` (Django 1.11 host-suffix format without scheme).
     - Update `CORS_ORIGIN_REGEX_WHITELIST` to match `le-francais\.(ru|online)` and append `'https://courses.le-francais.online'` to `CORS_ALLOWED_ORIGINS`.
     - Append `'www.le-francais.online'`, `'courses.le-francais.online'`, `'chat.le-francais.online'` to `SOCIAL_AUTH_ALLOWED_REDIRECT_HOSTS` and `'courses.le-francais.online'` to `CROSS_SITE_KEYS_DOMAINS`.
   - `le_francais/adapter.py`: Append `'courses.le-francais.online'`, `'www.le-francais.online'`, `'video.le-francais.online'` to `MyAccountAdapter.is_safe_url` `allowed_hosts`.
   - `le_francais/middleware.py`:
     - `EnforceCustomDomainMiddleware`: Only redirect `onrender.com` hosts; leave `*.le-francais.online` and `*.le-francais.ru` untouched.
     - `FrameMiddleware`: Emit `frame-ancestors 'self' https://courses.le-francais.online` when `request.is_online_domain`, else `frame-ancestors 'self' https://courses.le-francais.ru`.
   - `home/templates/account/silent_logout.html` & `home/templates/blocks/learning_apps_block.html`: Use active TLD (`https://courses.le-francais.online` and `https://files.le-francais.online` on `.online`).
   - `home/static/js/lessons.js` (+ `lessons.min.js`): Read `window.FILES_BASE_URL || 'https://files.le-francais.ru'` (injected in `base.html` from active TLD) instead of hardcoded `'https://files.le-francais.ru'`.
2. **`courses-le-francais`:**
   - `courses_le_francais/settings.py`:
     - Append `'courses.le-francais.online'` to `ALLOWED_HOSTS` **after** `'courses.le-francais.ru'` so `ALLOWED_HOSTS[0]` remains `'courses.le-francais.ru'` for existing T-Bank `NotificationURL` generation.
     - Append `'https://*.le-francais.online'` to `CSRF_TRUSTED_ORIGINS` (Django 6.1 scheme-prefixed format).
     - Append `'https://files.le-francais.online'`, `'https://chat.le-francais.online'`, `'https://www.le-francais.online'` to `CORS_ALLOWED_ORIGINS`.

### 4.3. Cross-Portal SSO, RS256 JWTs & Google OAuth
1. **Dynamic Portal Base URLs:**
   - In `le-francais`: Context processor (`COURSES_BASE_URL`) and `le_francais/courses_client.py` resolve `https://courses.le-francais.online` when active TLD is `'online'`, else `https://courses.le-francais.ru`.
   - In `courses-le-francais`: Context processor (`LE_FRANCAIS_URL`, `LE_FRANCAIS_LOGIN_URL`), `LeFrancaisAPIClient` (`courses_user/api_client.py`), central logout (`courses_user/views.py`), and `flash_cards` views/utils/template tags read `get_portal_base_url()` from the active `ContextVar` TLD (`https://www.le-francais.online` on `.online`, `settings.LE_FRANCAIS_URL` on `.ru`).
2. **RS256 JWT Multi-Domain Claims (`PyJWT 2.8.0` & `PyJWT 2.15.1`):**
   - `le_francais/permsissions.py` (`IsValidCourses`) & `le_francais_dictionary/utils.py` (`manage_words_standalone` JWT decode): Accept `issuer=['courses.le-francais.ru', 'courses.le-francais.online']` and `audience=['www.le-francais.ru', 'www.le-francais.online']`.
   - `courses_le_francais/persmissions.py` (`IsValidLeFrancais`): Accept `issuer=['www.le-francais.ru', 'www.le-francais.online']` and `audience=['courses.le-francais.ru', 'courses.le-francais.online']`.
   - Outbound token signers (`le_francais/courses_client.py`, `courses_le_francais/le_francais_client.py`, `flash_cards/views.py:get_word_manager_token`) emit `.online` `iss`/`aud` claims when called on an `.online` request.
3. **Google OAuth (`social-auth-app-django`):**
   - Sequence: (1) Verify `le-francais.online` in GSC via Cloudflare DNS TXT → (2) Add `le-francais.online` to Google Cloud Console **OAuth Consent Screen → Authorized domains** → (3) Add `https://www.le-francais.online/complete/google-oauth2/` to **Authorized redirect URIs** alongside the existing `.ru` callback.

### 4.4. SEO (`robots.txt`, `sitemap.xml`, `canonical`) Without `wagtailcore_site` / `django_site` Side Effects
1. **Database `Site` tables remain single-row `.ru` in Phase 1:**
   - Do **not** add a second row to `wagtailcore_site` (which would make `len(Page._get_site_root_paths()) == 2` in Wagtail 2.1 and break relative RichText `<a linktype="page">` links) and do **not** modify `SITE_ID = 1` or `django_site` before Day X.
2. **Dynamic `robots.txt` (`le_francais/urls.py` & `home/templates/robots.txt`):**
   - Render `Host: https://{{ request.get_host }}` and `sitemap: https://{{ request.get_host }}/sitemap.xml` dynamically from `request` (`www.le-francais.online` on `.online`, `www.le-francais.ru` on `.ru`).
3. **Host-Aware Sitemaps (`le_francais/sitemaps.py` / `le_francais/urls.py`):**
   - Wrap `/sitemap.xml` (`index`) and `/sitemap-<section>.xml` (`sitemap`) in custom view functions that:
     - Pass `RequestSite(request)` / `https` for `forum`, `topic`, and `conjugation` sitemaps, and
     - On `.online` requests, rewrite `https://www.le-francais.ru` → `https://www.le-francais.online` in rendered XML response output (including `WagtailSitemap`, which generates `page.full_url` from the single `wagtailcore_site` row, and `/update_sitemap.xml`).
4. **Canonical Tags:**
   - `home/templates/pybb/topic.html:8`: Replace hardcoded `https://www.le-francais.ru{{ topic.get_absolute_url }}` with `https://{{ request.get_host }}{{ topic.get_absolute_url }}{% if page_obj.number %}?page={{ page_obj.number }}{% endif %}`.
   - `home/templates/forum.html:78-80`: Strip accidental newline/whitespace inside `<link rel="canonical" href="...">`.

### 4.5. Advertising Readiness (`AdFinity`, `AdSense`, `RSYa`)
1. **AdFinity Script Switch (`home/templates/base.html:41` & `home/templates/forum.html:40`):**
   - On `.online` (`request.is_online_domain`): emit `<script src="https://cdn.adfinity.pro/code/2789/adfinity.js" async></script>`.
   - On `.ru`: preserve `<script src="https://cdn.adfinity.pro/code/le-francais.ru/adfinity.js" async></script>`.
2. **`/ads.txt` (`home/templates/ads.txt`):**
   - Verify whether AdFinity site ID `2789` requires any additional seller entries beyond the existing `#adfinitystart ... #adfinityend` and `google.com, pub-8102560651335796, DIRECT, f08c47fec0942fa0` lines before flipping `gate.conf` to Stage B.
3. **Pre-Moderation Submissions (Stage B):**
   - Once Stage A QA passes, switch `online-gate-map.conf` from `"qa"` to `"moderation"` and submit `le-francais.online` in Google AdSense and Yandex RSYa dashboards so crawlers and live RSYa moderators can inspect the live mirror while search indexers still receive `401`.

---

## 5. Error Handling, Rollback & Verification Criteria

### 5.1. Safety & Rollback Guarantees
- **Zero `.ru` regression:** All middleware cookie/body rewrites and AdFinity/URL switches are no-ops unless `request.get_host()` ends with `le-francais.online`.
- **Zero DB schema/data mutations:** Neither `le-francais-database` nor `courses_database` has rows altered in Phase 1. Rolling back `.online` at any point only requires flipping `$online_gate_stage` back to `"qa"` on `<firstvds-ip>` or reverting the Render deploy.

### 5.2. Automated & Live Verification Matrix
1. **Automated Unit/Integration Tests:**
   - `le-francais` (run via `tools\bin\micromamba.exe run -p tools\env python manage.py test ...` per `AGENTS.md`, Python 3.7 syntax):
     - `.online` vs `.ru` cookie domain rewriting (including `delete_cookie` `Max-Age=0`).
     - HTML/JSON subdomain rewrite (`www`, `courses`, `files`, `video`, `chat`, `voting`, `volontaire` rewritten on `.online`; `pay.le-francais.ru`, `mail.le-francais.ru`, and `support@le-francais.ru` preserved; untouched on `.ru`).
     - `robots.txt`, `sitemap.xml` (`wagtail`, `conjugation`, `forum`, `topic`), and `topic.html` canonical output on `.online` vs `.ru`.
     - RS256 JWT `IsValidCourses` & word-manager token verification for both `.ru` and `.online` claims.
     - AdFinity `2789` script rendered on `.online` (`RU` GeoIP) while `.ru` retains `code/le-francais.ru/adfinity.js`.
   - `courses-le-francais`:
     - `.online` vs `.ru` cookie domain morsel rewriting, dynamic `LE_FRANCAIS_URL` resolution, RS256 JWT `IsValidLeFrancais` dual-issuer/audience acceptance, and `Video.url` / `Video.hls_url` `.online` output rewrite.
   - `myvideosite`:
     - `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, and Nginx `valid_referers` acceptance of `*.le-francais.online`.
2. **Live Infrastructure & End-to-End QA (Stage A -> Stage B):**
   - Cloudflare `GET /zones/.../settings/ech` returns `"value": "off"`.
   - HTTPS TLS handshake & HTTP/2 verification on `www`, `courses`, `files`, `chat`, `video`, `volontaire`, and `voting` under `.le-francais.online`.
   - Download >50 KB conjugation/lesson pages over Russian residential & mobile ISPs to confirm zero 16 KB connection stalls.
   - Paid/free lesson MP3 playback via `files.le-francais.online/listen_v2.php` (`X-Accel-Redirect`), HLS/DASH video playback via `video.le-francais.online`, Google OAuth login on `www.le-francais.online`, and seamless cross-site SSO into `courses.le-francais.online` + word-manager iframe.
   - Stage A gate test (`curl` with normal UA → `401`; `/ads.txt` & `/robots.txt` → `200`; Basic Auth → `200`), followed by Stage B gate test (normal Chrome UA & `Mediapartners-Google` → `200`; `Googlebot` UA → `401`).
