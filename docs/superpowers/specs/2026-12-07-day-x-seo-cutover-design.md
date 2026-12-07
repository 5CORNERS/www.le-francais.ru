# Day X SEO Cutover (`www.le-francais.ru` -> `www.le-francais.online`) — Design Specification

**Date:** 2026-12-07
**Status:** Design Approved — Implementation Plan Pending Review
**Predecessor:** `docs\superpowers\specs\2026-12-04-online-mirror-phase1-design.md` (Phase 1 complete; `.le-francais.online` live in Stage B `"moderation"`, AdFinity `2789` whitelisted for `le-francais.online` & `.*\.le-francais\.online`, GSC & OAuth consoles configured)

---

## 1. Purpose, Scope & Non-Goals

### 1.1 Goals
1. **Promote `www.le-francais.online` to primary canonical domain** and initiate the 3–6 week Google & Yandex SEO weight transfer while `.ru` domain delegation is intact.
2. **Preserve 100% of existing URL shapes, trailing slashes, and canonical query parameters** (including `/forum/topic/<pk>/?page=1`) so Google maps old `.ru` canonicals `1:1` to `.online` without losing TOP-2 rankings or Google AI Overviews citations.
3. **Fix audited SEO, rendering, and cross-domain bugs before opening `.online` to search engines:**
   - Remove render-blocking `Disallow: /static/components/` in `robots.txt` (currently preventing Googlebot from loading `bootstrap.css`, `font-awesome.css`, and `jquery.js`), and add explicit `User-agent: Mediapartners-Google` `Disallow` rules so AdSense stops crawling 150+ `/accounts/login/?next=...` screens.
   - Fix broken Unicode curly-quote `noindex` tags (`<meta name=”robots” content=”noindex” />`) across 6 Wagtail page templates and add the missing `show_in_sitemap` check to `article_page_without_sightbar.html`.
   - Add OpenGraph (`og:*`) metadata and site-level Schema.org JSON-LD (`@graph`: `EducationalOrganization` with official `sameAs` links + `WebSite` with `SearchAction`) on `base.html` and `forum.html`, and fix the copied `languageguide.org` JSON-LD + missing canonical in `le_nombres`.
   - Fix `.ru` leaks in Forum Atom feeds (`application/atom+xml`), `mass_mailer`, transactional email URLs (`http://` -> `https://` + `ACCOUNT_DEFAULT_HTTP_PROTOCOL = 'https'`), `courses-le-francais` flashcard template tag (`words_count_for_review`) and Wagtail block (`flash_cards_table_block.html`), and `le-francais-eu` cross-domain `<link rel="canonical">`.
4. **Uncloak OAuth and align brand copy on `.online`:** Remove the RU GeoIP Google/Facebook mouse-move cloak in `oauth-buttons.html` and update visible UI brand text (`Le-Francais.ru` -> `Le-Francais` / `Le-Francais.online`).
5. **Deploy single-hop `1:1` `301` redirects across `.ru` vhosts without breaking payments, SSO, audio, or SSL renewals:**
   - All 4 `.ru` main variants (`http://le-francais.ru`, `http://www.le-francais.ru`, `https://le-francais.ru`, `https://www.le-francais.ru`) and `http://le-francais.online` redirect in **1 hop** directly to `https://www.le-francais.online$request_uri`.
   - Place `return 301` inside `location / {}` so ISPmanager's `location ^~ /.well-known/acme-challenge/` continues auto-renewing `.ru` Let's Encrypt certificates for 12+ months.
   - Exempt server-to-server `POST` and RS256 `Authorization: Bearer` endpoints on `.ru` `:443` (`/tinkoff/notification/`, `/payments/wallet_one/`, `/django-admin/django-ses/`, `/api/listen/`, `/api/check_listen/`, `/api/auth/`, `/dictionary/api/`, `/dictionary/verbs/` on `www.le-francais.ru`, and `/payments/webhook/tbank/`, `/ses/event-webhook/`, `/flashcards/` on `courses.le-francais.ru`).
6. **Unblock Google AdSense site approval on `le-francais.online`:** Opening Stage B (`"moderation"` -> `"open"`) + turning on `1:1` `.ru` `301` redirects resolves the Smartphone `Googlebot` `401` rejection observed on 2026-12-06 `03:07–03:23`.

### 1.2 Explicit Non-Goals (Handled in Subsequent Sub-Projects)
- **FirstVDS Infrastructure Exit** (migrating `files`, `chat`, and reverse proxy to Hetzner Cloud + Cloudflare R2/B2) is a separate sub-project.
- **Payments Restructuring** (replacing daughter's Revolut details with Gumroad/Polar.sh/Creem.io and standing up the isolated `pay.le-francais.ru` T-Bank microservice) is a separate sub-project.
- **Indexing `courses.le-francais.online`:** Keep `<meta name="robots" content="noindex">` in `courses-le-francais\courses\templates\courses\base.html:9` for now so `courses` is not newly indexed mid-migration (`courses.le-francais.ru` still `301`-redirects to `courses.le-francais.online`).
- **Changing URL structures or canonical query parameters** (e.g., `/forum/topic/<pk>/?page=1` stays `?page=1` to match `.ru` historical canonicals `1:1`).
- **Bulk rewriting historical database content rows** (`polly_pollytask`, `videos_video`, Wagtail RichText, `pybb_post`): `DualDomainMiddleware` continues rewriting legacy `.le-francais.ru` subdomain strings dynamically on `.online` responses.

---

## 2. Global Constraints

- **Python / Framework Floors:**
  - `le-francais`: Python **3.7.16** strict compatibility (no `:=`, no `match/case`, no positional-only `/`), Django **1.11.29**, Wagtail **2.1**. Production builds via Docker (`Dockerfile`, Heroku-based builder) on Render (`srv-cg4vrp7dvk4n2c1ivpig`, branch `render`). Local Windows tests run via Micromamba (`tools\bin\micromamba.exe run -p tools\env python ...`).
  - `courses-le-francais`: Python **3.12+**, Django **5.x**, Wagtail **6.x** on Render (`srv-cu2j245ds78s73dtts20`, branch `master`).
  - `le-francais-eu`: Static HTML/JS deployed via SFTP/SSH to Hestia (`158.101.170.105`, `/home/le-francais/web/le-francais.eu/public_html`). Never edit `.css` or `.min.js` directly; save modified HTML files with CRLF line endings.
- **Database Integrity:** Never insert a second `wagtailcore_site` row in Wagtail 2.1 (breaks relative RichText links); update the single existing `is_default_site = TRUE` row in place. Never run `manage.py migrate` on clean local DB in `le-francais`.
- **Single-Hop `301` Rule:** Every HTTP/HTTPS bare/www `.ru` entry point must resolve to its final `.online` HTTPS URL in `num_redirects = 1`.
- **Linux Config Uploads:** Write Nginx/Caddy configs locally with UTF-8 (no BOM) and LF (`\n`) line endings and upload via `scp`; never place `.conf` backups inside `/etc/nginx/conf.d/` or `/etc/nginx/vhosts-resources/<domain>/` (store all backups in `/root/dayX-backup/`).
- **Windows Tooling:** All local operator commands use Windows PowerShell 5.1 syntax (`;`, `$LASTEXITCODE`, `curl.exe`, backslashes `\` for local paths).
- **Git Guardrail:** Do not stage or commit without explicit user instruction; never stage `myvideosite\docker-compose.yml`.

---

## 3. Architecture & Component Design

### 3.1 `le-francais` SEO, OpenGraph, Schema.org & Primary Domain Flip
1. **`home\templates\robots.txt`:**
   - Remove `Disallow: /static/components/`.
   - Add explicit `User-agent: Mediapartners-Google` block disallowing `/accounts/`, `/comments`, `/payments/`, `/old_site/`, `/conjugation/`, `/conjugaison/polly/`, `/conjugaison/verbs_autocomplete/`.
   - Standardize `Sitemap: https://{{ request.get_host }}/sitemap.xml` (while keeping `Host: https://{{ request.get_host }}` and all existing `User-agent: *` disallows except `/static/components/`).
2. **Wagtail `noindex` ASCII Quote Fix:**
   - Replace `name=”robots” content=”noindex”` (`U+201D`) with `name="robots" content="noindex"` (`U+0022`) in `article_page.html`, `default_page.html`, `lesson_page.html`, `page_with_sidebar.html`, `page_with_sidebar_without_right_sidebar.html`, and `podcast_page.html`, and add the same `{% if not self.show_in_sitemap %}` guard to `article_page_without_sightbar.html`.
3. **OpenGraph & Schema.org JSON-LD (`home\templates\includes\seo_jsonld.html`, `base.html`, `forum.html`, `le_nombres`):**
   - `includes\seo_jsonld.html` renders a single valid `application/ld+json` `@graph` declaring:
     - `EducationalOrganization` (`@id: "https://{{ request.get_host }}/#organization"`, `name: "Le-Francais.online"`, `alternateName: "Le-Francais"`, `url: "https://{{ request.get_host }}/"`, `logo`, and `sameAs` containing the 5 verified social URLs from `footer.html`: VK, Facebook, Telegram, X/Twitter, YouTube).
     - `WebSite` (`@id: "https://{{ request.get_host }}/#website"`, `url: "https://{{ request.get_host }}/"`, `name: "Le-Francais.online"`, `inLanguage: "ru"`, `publisher`, and `SearchAction` targeting `/search/?query={search_term_string}`).
   - `base.html` and `forum.html` emit overrideable `{% block opengraph %}` (`og:type`, `og:site_name`, `og:locale`, `og:url` bound to `split_canonical`, `og:title`, `og:description`, `og:image`) and `{% block structured_data %}{% include 'includes/seo_jsonld.html' %}{% endblock %}`.
   - `le_nombres\templates\indexf18b.html` and `indexf18b_mobile.html` replace `LanguageGuide.org` title/JSON-LD with `Le-Francais.online` `BreadcrumbList` and add `<link rel="canonical" href="https://{{ request.get_host }}{{ request.path }}"/>`.
4. **Primary-Domain Default Flip (`domains.py`, `middleware.py`, `settings/`, emails, OAuth, UI copy):**
   - `le_francais\domains.py`: introduce `is_ru_host(host)` so explicit `*.le-francais.ru` requests resolve to `'ru'` (preserving `.ru` webhook compatibility), while `request is None` and `.online` / default fallbacks resolve to `'online'`.
   - `le_francais\middleware.py`: add `'application/atom+xml'` to `DualDomainMiddleware.REWRITABLE_CONTENT_TYPES`, reset thread-local TLD to `'online'` in `finally`, and point `EnforceCustomDomainMiddleware` `*.onrender.com` `301` directly to `https://www.le-francais.online{path}`.
   - `le_francais\settings\base.py`: `BASE_URL = 'https://www.le-francais.online'`, `ACCOUNT_DEFAULT_HTTP_PROTOCOL = 'https'`, `FILES_LE_FRANCAIS_SITENAME` default `'files.le-francais.online'`, `CROSS_SITE_KEYS_DOMAINS['courses'] = 'courses.le-francais.online'`, `COURSES_BASE_URL = 'https://courses.le-francais.online'`.
   - Update hardcoded `www.le-francais.ru` and `http://%s%s` email/notification URLs (`mass_mailer\models.py`, `after_payment.html/.txt`, `notifications\models.py`, `le_francais_dictionary\notifications.py`, `forum\utils.py`, `src\pybbm\pybb\subscription.py`, `account\silent_logout.html`).
   - Remove the RU GeoIP mouse-move cloak in `home\templates\account\oauth-buttons.html` so Google & Facebook OAuth render directly in SSR.
   - Update visible UI brand text (`top_menu.html`, `conjugation\_base.html`, `conjugation\index.html`, `404.html`, `410.html`, `post_template.html`, `forum\reactions.py`, `forum-reactions.js`, `quote_email_body-html.html`, `reply_email_body-html.html`).

### 3.2 `courses-le-francais` & `le-francais-eu` Updates
- **`courses-le-francais`:**
  - Fix `flash_cards\templatetags\flash_cards.py` (`words_count_for_review` -> `get_le_francais_base_url(context.get('request'))` + `timeout=5`).
  - Fix `flash_cards\templates\flash_cards\wagtail_blocks\flash_cards_table_block.html` (add `data-base-url="{{ LE_FRANCAIS_URL }}"`).
  - Flip `_ACTIVE_TLD` default in `courses_le_francais\domains.py` to `'online'`.
  - Flip `ALLOWED_HOSTS[0]` to `'courses.le-francais.online'` (keeping `'courses.le-francais.ru'` at index 1 so exempted `.ru` T-Bank webhooks for 14-day in-flight payments still pass `ALLOWED_HOSTS`), flip `LE_FRANCAIS_URL` and `WAGTAILADMIN_BASE_URL` defaults to `.online`, and update Render env vars `LE_FRANCAIS_BASE_URL` and `LICENSE_SERVER_URL`.
- **`le-francais-eu`:**
  - Update `index.html`, `payments\index.html`, and `payments\support\index.html` canonical, `files.le-francais.online` asset paths, and `www.le-francais.online` links; sync to Hestia `158.101.170.105`.

### 3.3 Atomic Cutover Order (Edge, Caddy & PostgreSQL)
1. Deploy and smoke-verify `le-francais`, `courses-le-francais`, and `le-francais-eu` **before** touching `.ru` `301`s.
2. Back up all FirstVDS Nginx configs (`/root/dayX-backup/`) and Orange Pi Caddyfile (`/etc/caddy/Caddyfile.bak.dayX`).
3. Open `.online`: flip `online-gate-map.conf` to `"open"`, make `http://le-francais.online` 1-hop `301` -> `https://www.le-francais.online$request_uri`, remove temporary `X-Robots-Tag` from `files.le-francais.online`, add `X-Robots-Tag: noindex, nofollow` on `video.le-francais.*` (keeping `video.le-francais.ru` proxying `:8082` for ClearKey `/license/` POSTs), and `301`-redirect `volontaire.le-francais.ru` -> `volontaire.le-francais.online`.
4. Update single-row `django_site` (`id = 1`) and `wagtailcore_site` (`is_default_site = TRUE`) in production `le-francais` and `courses` PostgreSQL databases to `www.le-francais.online:443` and `courses.le-francais.online:443`.
5. Enable single-hop `1:1` `301` redirects inside `location / {}` on `le-francais.ru.conf`, `courses.le-francais.ru.conf`, `files.le-francais.ru.conf`, and `chat.le-francais.ru.conf` while keeping `vhosts-includes/*.conf` (ACME) and `:443` POST/Bearer webhook proxy exemptions active.
6. Run full external `curl.exe` verification suite; if every check passes, execute GSC Change of Address, AdSense *Request review*, Yandex Webmaster *Move site*, Bing Webmaster sitemap import, GTM/GA4/Metrika checks, and social profile link updates. If any check fails before GSC submission, run the 60-second rollback restoring `/root/dayX-backup/*` and the 2 DB rows.
