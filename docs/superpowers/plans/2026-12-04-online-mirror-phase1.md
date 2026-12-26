# Le-Francais `.online` Mirror & Week 1 Readiness (Phase 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stand up a complete, dual-homed `.le-francais.online` mirror across `www`, `courses`, `files`, `chat`, `video`, `volontaire`, and `voting` on the existing Render services, FirstVDS Nginx/ISPmanager, Orange Pi Caddy, and Firebase Hosting—with Cloudflare TLS ECH disabled, AdFinity `2789` wired on `.online`, and a two-stage moderation gate (Stage A QA → Stage B AdSense/RSYa moderation) without disturbing live `.le-francais.ru` traffic or mutating shared PostgreSQL content rows.

**Architecture:** Request-scoped dual-domain middleware in both `le-francais` (Django 1.11 / Wagtail 2.1 — Python 3.9.16 in production Heroku-20 Docker, Python 3.7 syntax floor for local dev) and `courses-le-francais` (Django 6.1 / Wagtail 8.0, Python 3.12 Docker) inspects `request.get_host()` (`X-Forwarded-Host` from `<firstvds-ip>` Nginx) to rewrite response cookie domains (`.le-francais.ru` → `.le-francais.online`) and targeted HTML/JSON subdomain URLs at render time, while keeping `wagtailcore_site` and `django_site` single-row `.ru` until Day X. Cloudflare serves `le-francais.online` in Grey-Cloud (`proxied: false`) DNS-only mode with TLS ECH disabled, fronting ISPmanager-registered Nginx vhosts on `<firstvds-ip>` (with an `http {}` `geo`/`map` two-stage moderation gate) and Caddy vhosts on `<orange-pi-ip>`.

**Tech Stack:** Django 1.11.29 / Wagtail 2.1 (production: Render multi-stage Docker `ghcr.io/renderinc/heroku-app-builder:v4-heroku-20` → `heroku-app-runner:v4-heroku-20` with `heroku/python` `3.9.16`; local Windows dev/tests: Python `3.7.16` via Micromamba), Django 6.1.1 / Wagtail 8.0 (Docker Python 3.12 via `uv`), Django 4.2.6 (`myvideosite` Docker), `PyJWT` (`2.8.0+` / `2.15.1`, RS256), PostgreSQL 15/16 (Render), ISPmanager 6 (`mgrctl`) + Nginx 1.26.3 + Apache 2.4 PHP CGI 8.3 (`<firstvds-ip>`), Caddy + Docker (`<orange-pi-ip>:<ssh-port>`), Cloudflare API MCP, Render MCP, Firebase Hosting.

**Spec:** `C:\Users\anton\PycharmProjects\le-francais\docs\superpowers\specs\2026-12-04-online-mirror-phase1-design.md`

## Global Constraints

- **Shell & Pathing (Windows Host):** Use Windows PowerShell 5.1 syntax exclusively (`Set-Location`, `$env:VAR`, `;`, backslash `\` paths). Never use `&&`, `||`, `grep`, `cat`, or `rm -rf` in local PowerShell commands. Use CRLF line endings for generated repo files.
- **`le-francais` Production vs. Local Python Runtime (`Dockerfile`, `runtime.txt`, `AGENTS.md`):** Production runs in a multi-stage Docker container built with Render's Heroku-20 buildpack runner (`ghcr.io/renderinc/heroku-app-builder:v4-heroku-20` → `heroku-app-runner:v4-heroku-20`, `python-3.9.16` in `runtime.txt`). Micromamba (`Python 3.7.16`) is used **only** for local Windows development/test execution (`AGENTS.md`), so keep source syntax Python 3.7-compatible (no `:=`, no `match/case`, no positional-only `/`) and run local Windows test commands via `$env:MAMBA_ROOT_PREFIX = "C:\Users\anton\PycharmProjects\le-francais\tools\mamba_root"; C:\Users\anton\PycharmProjects\le-francais\tools\bin\micromamba.exe run -p C:\Users\anton\PycharmProjects\le-francais\tools\env python ...`.
- **Git Branch & Commit Rules (`AGENTS.md`):** Primary branch in `le-francais` is **`render`** (not `master`); primary branch in `courses-le-francais` and `myvideosite` is **`master`**. Never use `git add .` or `git add -A` (stage explicit file paths only), and only commit/push when authorized by the user.
- **Database Non-Mutation in Phase 1:** Do **not** add a second row to `wagtailcore_site` or `django_site`, do **not** unset `SITE_ID = 1`, and do **not** run bulk `UPDATE` statements on `polly_pollytask` (`59,393` rows), `videos_video` (`12` rows), Wagtail pages (`153` rows), or `pybb_post` (`1,483` rows) prior to Day X.
- **Preserved Production Behaviors in Phase 1:** Keep Revolut (`revolut.me/vikadumova`, `bank_details.json`, `BANK_TRANSFER_DATA_V2`), `EU_SITE_DOMAIN` (`www.le-francais.eu`), the RU Google OAuth JS bot-evasion template (`oauth-buttons.html`), and `<meta name="robots" content="noindex">` in `courses-le-francais` (`courses\templates\courses\base.html:9`) unchanged.
- **ISPmanager UI Synchronization (`<firstvds-ip>`):** Register all new webdomains and Let's Encrypt certs through `/usr/local/mgr5/sbin/mgrctl -m ispmgr` and place custom proxy/gate directives in `/etc/nginx/vhosts-resources/<domain>/*.conf` and `/etc/nginx/conf.d/*.conf`.

## Review Focus

1. **Uppercase or port-suffixed `Host` headers (`WWW.LE-FRANCAIS.ONLINE:443`, `le-francais.online:8000`):** Must classify as `'online'`, rewrite `.le-francais.ru` cookies to `.le-francais.online`, and never trigger `EnforceCustomDomainMiddleware` redirect to `.ru` (tested in Task 1 & Task 4).
2. **Emails and non-migrated `.ru` hosts inside HTML/JSON (`support@le-francais.ru`, `PERSONAL_ALIAS@mail.le-francais.ru`, `https://pay.le-francais.ru/?order=LF-1`, `https://www.le-francais.eu/payments/`):** Must remain byte-for-byte untouched when `DualDomainMiddleware` rewrites `.online` responses (tested in Task 1 & Task 4).
3. **Streaming, binary, or empty redirect responses (`StreamingHttpResponse`, `audio/mpeg`, `302` without body):** `DualDomainMiddleware` must never consume iterators or raise decode errors on binary payloads, while still rewriting `Set-Cookie` domains on redirects (tested in Task 1 & Task 4).
4. **Logout cookie deletion (`response.delete_cookie('sessionid', domain='.le-francais.ru')` with `Max-Age=0`):** Must emit `Domain=.le-francais.online` on `.online` responses so browsers actually delete the cookie on logout (tested in Task 1 & Task 4).
5. **Server-to-server `Authorization: Bearer <RS256 JWT>` and `listen_v2.php` calls during Stage A Basic Auth:** Nginx `gate.conf` must exempt `/api/auth/`, `/api/listen/`, `/dictionary/api/`, `/dictionary/verbs/` on `www.le-francais.online` and `/flashcards/` API paths on `courses.le-francais.online` so Nginx `auth_basic` never intercepts Bearer tokens or PHP audio verification (tested in Task 7 & Task 8).

---

## File Structure

### Repository 1: `C:\Users\anton\PycharmProjects\le-francais`
- **Create:** `le_francais\domains.py` — Pure Python 3.7 helpers for host classification (`get_request_tld`, `is_online_host`), dynamic URL builders (`get_courses_base_url`, `get_files_base_url`, `get_portal_domain`, `get_courses_domain`), and safe subdomain regex rewriter (`rewrite_ru_urls_for_online`).
- **Create:** `le_francais\sitemaps.py` — Host-aware wrappers `sitemap_index_view` and `sitemap_section_view` around `django.contrib.sitemaps.views` plus `static_sitemap_view` so `.online` sitemaps emit `https://www.le-francais.online/...` without adding a second `wagtailcore_site` or `django_site` row.
- **Create:** `home\test_dual_domain.py` — Unit and client integration tests covering `domains.py`, `DualDomainMiddleware`, `FrameMiddleware`, `EnforceCustomDomainMiddleware`, SEO views (`robots.txt`, `sitemap.xml`, `topic.html` canonical), AdFinity `2789` tag, and RS256 JWT multi-domain verification.
- **Modify:** `le_francais\middleware.py` — Add `DualDomainMiddleware`, make `FrameMiddleware` emit TLD-aware `frame-ancestors`, and ensure `EnforceCustomDomainMiddleware` only redirects `onrender.com`.
- **Modify:** `le_francais\settings\base.py` — Register `DualDomainMiddleware` below `HtmlMinifyMiddleware` and above `CustomSessionMiddleware`; add `CSRF_TRUSTED_ORIGINS`, `.online` CORS origins/regex, and `SOCIAL_AUTH_ALLOWED_REDIRECT_HOSTS`.
- **Modify:** `le_francais\settings\production.py` — Append `'www.le-francais.online'` and `'le-francais.online'` to `ALLOWED_HOSTS`.
- **Modify:** `le_francais\adapter.py` — Add `.online` hosts to `AccountAdapter.is_safe_url`.
- **Modify:** `le_francais\context_processors.py` — Make `courses_base_url` return `https://courses.le-francais.online` on `.online` requests.
- **Modify:** `le_francais\courses_client.py` — Parameterize `iss` and `COURSES_BASE_URL` for active TLD while preserving backward-compatible defaults.
- **Modify:** `le_francais\permsissions.py` — Accept `['courses.le-francais.ru', 'courses.le-francais.online']` as `issuer` and `['www.le-francais.ru', 'www.le-francais.online']` as `audience`.
- **Modify:** `le_francais_dictionary\utils.py` — Accept both `.ru` and `.online` in standalone word-manager `jwt.decode`.
- **Modify:** `le_francais\urls.py` — Route `sitemap.xml`, `sitemap-<section>.xml`, and `update_sitemap.xml` through `le_francais.sitemaps`.
- **Modify:** `home\templates\robots.txt`, `home\templates\pybb\topic.html`, `home\templates\forum.html`, `home\templates\base.html`, `home\templates\account\silent_logout.html`, `home\templates\blocks\learning_apps_block.html`, `home\static\js\lessons.js`, `home\static\js\lessons.min.js` — Dynamic `request.get_host` SEO directives, AdFinity `2789` script on `.online`, and dynamic `.online` origins for `postMessage` / LearningApps / activation sound.

### Repository 2: `C:\Users\anton\PycharmProjects\courses-le-francais`
- **Create:** `courses_le_francais\domains.py` — `ContextVar`-backed active TLD state, `DualDomainMiddleware` (cookie morsel + HTML/JSON `.ru` → `.online` rewriter), and `get_le_francais_base_url()` / `get_courses_domain()` / `get_www_domain()` helpers.
- **Create:** `courses_user\tests_dual_domain.py` — Unit and middleware/JWT tests for `.online` cookie rewriting, logout `delete_cookie`, `LeFrancaisAPIClient` URL + JWT claims, `IsValidLeFrancais` multi-domain verification, and `Video` URL output rewriting.
- **Modify:** `courses_le_francais\settings.py` — Append `'courses.le-francais.online'` after `'courses.le-francais.ru'` in `ALLOWED_HOSTS` (preserving `ALLOWED_HOSTS[0]` for T-Bank), add `'https://*.le-francais.online'` to `CSRF_TRUSTED_ORIGINS`, add `.online` origins to `CORS_ALLOWED_ORIGINS`, and insert `courses_le_francais.domains.DualDomainMiddleware` after `WhiteNoiseMiddleware`.
- **Modify:** `courses_le_francais\le_francais_context_processors.py`, `courses_le_francais\le_francais_client.py`, `courses_le_francais\persmissions.py`, `courses_user\api_client.py`, `courses_user\middleware.py`, `courses_user\views.py`, `flash_cards\views.py`, `flash_cards\utils.py` — Use `domains.py` helpers for dynamic `.online` portal URLs, cookie domains, and dual-TLD RS256 JWT `iss`/`aud` claims.

### Repository 3: `C:\Users\anton\PycharmProjects\myvideosite` & Orange Pi (`<ssh-user>@<orange-pi-ip>:<ssh-port>`)
- **Create:** `authapp\tests_dual_domain.py` — Tests verifying `video.le-francais.online` host acceptance and CSRF origin configuration.
- **Modify:** `myvideosite\settings.py` & `nginx\nginx.conf` — Append `.le-francais.online` to `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, and all 4 `valid_referers` directives.
- **Modify (Remote `<orange-pi-ip>`):** `/etc/caddy/Caddyfile` — Add `video.le-francais.online` and `volontaire.le-francais.online` blocks.

### Infrastructure: Cloudflare, Firebase, Google Cloud & FirstVDS (`<ssh-user>@<firstvds-ip>`)
- **Cloudflare (`732fceb76dca6208fdace40dff7765ba`):** Disable `ech`, create Grey-Cloud `A`/verification `TXT` records.
- **FirstVDS (`<firstvds-ip>`):** `/etc/nginx/conf.d/render_cache.conf`, `/etc/nginx/conf.d/online-gate-map.conf`, `/etc/nginx/online_qa.htpasswd`, ISPmanager `mgrctl` webdomains + Let's Encrypt certs + `/etc/nginx/vhosts-resources/{le-francais.online,courses.le-francais.online,files.le-francais.online}/*.conf`, `/var/www/www-root/data/www/files.le-francais.ru/listen_v2.php`, and `chat.le-francais.online` HTTP→HTTPS redirect + CSP `img-src`.

---

### Task 1: `le-francais` Dual-Domain Core, Cookie Morsel & Safe Body Rewriting

**Files:**
- Create: `C:\Users\anton\PycharmProjects\le-francais\le_francais\domains.py`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\le_francais\middleware.py:151-171`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\le_francais\settings\base.py:129-145,525-530,654-664`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\le_francais\settings\production.py:19-33`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\le_francais\adapter.py:5-12`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\utils.py:97-102`
- Create: `C:\Users\anton\PycharmProjects\le-francais\home\test_dual_domain.py`

**Interfaces:**
- Consumes: `django.http.HttpRequest.get_host()`, `django.http.HttpResponse`
- Produces (`le_francais.domains`):
  - `is_online_host(host)` -> `bool`
  - `get_request_tld(request=None)` -> `str` (`'online'` or `'ru'`)
  - `get_portal_domain(tld='ru')` -> `str` (`'www.le-francais.online'` or `'www.le-francais.ru'`)
  - `get_courses_domain(tld='ru')` -> `str` (`'courses.le-francais.online'` or `'courses.le-francais.ru'`)
  - `get_courses_base_url(request=None)` -> `str`
  - `get_files_base_url(request=None)` -> `str`
  - `rewrite_ru_urls_for_online(text)` -> `str`
- Produces (`le_francais.middleware.DualDomainMiddleware`): sets `request.active_tld` (`'online'` | `'ru'`) and `request.is_online_domain` (`bool`), rewrites `.le-francais.ru` cookie morsels to `.le-francais.online`, and rewrites HTML/JSON `.ru` subdomain URLs on `.online` responses.

- [ ] **Step 1: Write the failing unit & middleware tests in `home\test_dual_domain.py`**

Create `C:\Users\anton\PycharmProjects\le-francais\home\test_dual_domain.py`:

```python
# -*- coding: utf-8 -*-
from __future__ import unicode_literals

from django.http import HttpResponse, HttpResponseRedirect, StreamingHttpResponse
from django.test import RequestFactory, SimpleTestCase, override_settings

from le_francais.adapter import AccountAdapter
from le_francais.domains import (
    get_courses_base_url,
    get_files_base_url,
    get_request_tld,
    is_online_host,
    rewrite_ru_urls_for_online,
)
from le_francais.middleware import (
    DualDomainMiddleware,
    EnforceCustomDomainMiddleware,
    FrameMiddleware,
)


class DualDomainCoreTests(SimpleTestCase):
    def setUp(self):
        self.rf = RequestFactory()

    def test_host_classification_handles_case_and_ports(self):
        self.assertTrue(is_online_host('www.le-francais.online'))
        self.assertTrue(is_online_host('WWW.LE-FRANCAIS.ONLINE:443'))
        self.assertTrue(is_online_host('le-francais.online:8000'))
        self.assertFalse(is_online_host('www.le-francais.ru'))
        self.assertFalse(is_online_host('hidden-refuge-27954.onrender.com'))

        req_online = self.rf.get('/', HTTP_HOST='WWW.LE-FRANCAIS.ONLINE:443')
        req_ru = self.rf.get('/', HTTP_HOST='www.le-francais.ru')
        self.assertEqual(get_request_tld(req_online), 'online')
        self.assertEqual(get_request_tld(req_ru), 'ru')
        self.assertEqual(get_request_tld(None), 'ru')
        self.assertEqual(get_courses_base_url(req_online), 'https://courses.le-francais.online')
        self.assertEqual(get_files_base_url(req_online), 'https://files.le-francais.online')

    def test_rewrite_subdomains_preserves_emails_pay_mail_and_eu(self):
        raw = (
            '<a href="https://www.le-francais.ru/grammaire/">G</a> '
            '<audio src="https://files.le-francais.ru/conjugaison/polly/a.mp3"></audio> '
            '<a href="//courses.le-francais.ru/unit/">C</a> '
            '<a href="https://video.le-francais.ru/media/1.m3u8">V</a> '
            '<a href="https://chat.le-francais.ru/">Chat</a> '
            '<a href="https://voting.le-francais.ru/">Vote</a> '
            '<a href="https://volontaire.le-francais.ru/">Vol</a> '
            'mailto:support@le-francais.ru mailto:PERSONAL_ALIAS@mail.le-francais.ru '
            'user@www.le-francais.ru '
            'https://pay.le-francais.ru/?order=LF-1 '
            'https://mail.le-francais.ru/roundcube '
            'https://www.le-francais.eu/payments/'
        )
        rewritten = rewrite_ru_urls_for_online(raw)
        self.assertIn('https://www.le-francais.online/grammaire/', rewritten)
        self.assertIn('https://files.le-francais.online/conjugaison/polly/a.mp3', rewritten)
        self.assertIn('//courses.le-francais.online/unit/', rewritten)
        self.assertIn('https://video.le-francais.online/media/1.m3u8', rewritten)
        self.assertIn('https://chat.le-francais.online/', rewritten)
        self.assertIn('https://voting.le-francais.online/', rewritten)
        self.assertIn('https://volontaire.le-francais.online/', rewritten)
        self.assertIn('mailto:support@le-francais.ru', rewritten)
        self.assertIn('mailto:PERSONAL_ALIAS@mail.le-francais.ru', rewritten)
        self.assertIn('user@www.le-francais.ru', rewritten)
        self.assertIn('https://pay.le-francais.ru/?order=LF-1', rewritten)
        self.assertIn('https://mail.le-francais.ru/roundcube', rewritten)
        self.assertIn('https://www.le-francais.eu/payments/', rewritten)

    def test_middleware_rewrites_cookies_and_delete_cookie_on_online_only(self):
        from home.utils import files_le_francais_url
        seen_files_url = {}

        def get_response(request):
            seen_files_url['inside'] = files_le_francais_url('/test.mp3')
            resp = HttpResponse(
                '<a href="https://files.le-francais.ru/a.mp3">mp3</a>',
                content_type='text/html; charset=utf-8',
            )
            resp.set_cookie('sessionid', 'abc', domain='.le-francais.ru')
            resp.delete_cookie('old_sso', domain='.le-francais.ru')
            return resp

        mw = DualDomainMiddleware(get_response)

        req_online = self.rf.get('/', HTTP_HOST='www.le-francais.online')
        resp_online = mw(req_online)
        self.assertTrue(req_online.is_online_domain)
        self.assertEqual(seen_files_url['inside'], 'https://files.le-francais.online/test.mp3')
        self.assertEqual(files_le_francais_url('/test.mp3'), 'https://files.le-francais.ru/test.mp3')
        self.assertEqual(resp_online.cookies['sessionid']['domain'], '.le-francais.online')
        self.assertEqual(resp_online.cookies['old_sso']['domain'], '.le-francais.online')
        self.assertEqual(resp_online.cookies['old_sso']['max-age'], 0)
        self.assertIn('https://files.le-francais.online/a.mp3', resp_online.content.decode('utf-8'))

        req_ru = self.rf.get('/', HTTP_HOST='www.le-francais.ru')
        resp_ru = mw(req_ru)
        self.assertFalse(req_ru.is_online_domain)
        self.assertEqual(resp_ru.cookies['sessionid']['domain'], '.le-francais.ru')
        self.assertIn('https://files.le-francais.ru/a.mp3', resp_ru.content.decode('utf-8'))

    def test_middleware_skips_streaming_and_binary_responses_safely(self):
        chunks = [b'https://files.le-francais.ru/raw.mp3']

        def get_streaming(_request):
            resp = StreamingHttpResponse(iter(chunks), content_type='audio/mpeg')
            resp.set_cookie('sessionid', 'xyz', domain='.le-francais.ru')
            return resp

        mw = DualDomainMiddleware(get_streaming)
        req = self.rf.get('/audio.mp3', HTTP_HOST='www.le-francais.online')
        resp = mw(req)
        self.assertEqual(resp.cookies['sessionid']['domain'], '.le-francais.online')
        self.assertEqual(b''.join(resp.streaming_content), b'https://files.le-francais.ru/raw.mp3')

        mw_redirect = DualDomainMiddleware(lambda _r: HttpResponseRedirect('/login/'))
        resp_redir = mw_redirect(self.rf.get('/', HTTP_HOST='www.le-francais.online'))
        self.assertEqual(resp_redir.status_code, 302)

    @override_settings(DEBUG=False)
    def test_enforce_custom_domain_and_frame_middleware_support_online(self):
        enforce = EnforceCustomDomainMiddleware(lambda _r: HttpResponse('ok'))
        self.assertEqual(
            enforce(self.rf.get('/test/', HTTP_HOST='www.le-francais.online')).status_code,
            200,
        )
        redir = enforce(self.rf.get('/test/', HTTP_HOST='hidden-refuge-27954.onrender.com'))
        self.assertEqual(redir.status_code, 301)

        def inner(req):
            req.is_online_domain = is_online_host(req.get_host())
            return HttpResponse('framed')

        frame = FrameMiddleware(inner)
        resp_online = frame(self.rf.get('/', HTTP_HOST='www.le-francais.online'))
        self.assertEqual(
            resp_online['Content-Security-Policy'],
            "frame-ancestors 'self' https://courses.le-francais.online",
        )
        resp_ru = frame(self.rf.get('/', HTTP_HOST='www.le-francais.ru'))
        self.assertEqual(
            resp_ru['Content-Security-Policy'],
            "frame-ancestors 'self' https://courses.le-francais.ru",
        )

        adapter = AccountAdapter()
        self.assertTrue(adapter.is_safe_url('https://courses.le-francais.online/dashboard/'))
        self.assertTrue(adapter.is_safe_url('https://www.le-francais.online/'))
```

- [ ] **Step 2: Run the test suite to verify it fails**

Run in PowerShell:
```powershell
Set-Location C:\Users\anton\PycharmProjects\le-francais; $env:DJANGO_SETTINGS_MODULE = "le_francais.settings.dev"; $env:MAMBA_ROOT_PREFIX = "C:\Users\anton\PycharmProjects\le-francais\tools\mamba_root"; .\tools\bin\micromamba.exe run -p .\tools\env python -c "import django, unittest, sys; django.setup(); r = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromName('home.test_dual_domain')); sys.exit(0 if r.wasSuccessful() else 1)"
```
Expected: FAIL with `ModuleNotFoundError: No module named 'le_francais.domains'`.

- [ ] **Step 3: Implement `le_francais\domains.py`, middleware updates, settings, and `AccountAdapter`**

Create `C:\Users\anton\PycharmProjects\le-francais\le_francais\domains.py`:

```python
# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import re
import threading
from django.conf import settings

ONLINE_ROOT = 'le-francais.online'
RU_ROOT = 'le-francais.ru'
_THREAD_STATE = threading.local()

REWRITABLE_SUBDOMAINS = (
    'www',
    'courses',
    'files',
    'video',
    'chat',
    'voting',
    'volontaire',
)

_SUBDOMAIN_RE = re.compile(
    r'(?<![@\w.-])(' + '|'.join(REWRITABLE_SUBDOMAINS) + r')\.le-francais\.ru\b',
    re.IGNORECASE,
)


def normalize_host(host):
    if not host:
        return ''
    return host.split(':', 1)[0].strip().lower()


def is_online_host(host):
    clean = normalize_host(host)
    return clean == ONLINE_ROOT or clean.endswith('.' + ONLINE_ROOT)


def set_current_tld(tld):
    _THREAD_STATE.active_tld = tld


def get_request_tld(request=None):
    if request is None:
        return getattr(_THREAD_STATE, 'active_tld', 'ru')
    if getattr(request, 'active_tld', None) in ('online', 'ru'):
        return request.active_tld
    try:
        host = request.get_host()
    except Exception:
        host = request.META.get('HTTP_HOST', '')
    return 'online' if is_online_host(host) else 'ru'


def get_portal_domain(tld='ru'):
    return 'www.le-francais.online' if tld == 'online' else 'www.le-francais.ru'


def get_courses_domain(tld='ru'):
    return 'courses.le-francais.online' if tld == 'online' else 'courses.le-francais.ru'


def get_courses_base_url(request=None):
    if getattr(settings, 'DEBUG', False):
        return 'http://localhost:8081'
    tld = get_request_tld(request)
    return 'https://' + get_courses_domain(tld)


def get_files_base_url(request=None):
    tld = get_request_tld(request)
    scheme = 'https' if getattr(settings, 'FILES_LE_FRANCAIS_HTTPS', True) else 'http'
    if tld == 'online':
        return '{}://files.le-francais.online'.format(scheme)
    sitename = getattr(settings, 'FILES_LE_FRANCAIS_SITENAME', 'files.le-francais.ru')
    return '{}://{}'.format(scheme, sitename)


def rewrite_ru_urls_for_online(text):
    if not text or 'le-francais.ru' not in text.lower():
        return text
    return _SUBDOMAIN_RE.sub(lambda m: '{}.le-francais.online'.format(m.group(1)), text)
```

Update `C:\Users\anton\PycharmProjects\le-francais\le_francais\middleware.py` (`lines 151-171`):

```python
class DualDomainMiddleware:
    REWRITABLE_CONTENT_TYPES = ('text/html', 'application/json')

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from le_francais.domains import get_request_tld, rewrite_ru_urls_for_online, set_current_tld

        request.active_tld = get_request_tld(request)
        request.is_online_domain = (request.active_tld == 'online')
        set_current_tld(request.active_tld)
        try:
            response = self.get_response(request)
        finally:
            set_current_tld('ru')
        if not request.is_online_domain:
            return response

        for morsel in response.cookies.values():
            if morsel.get('domain') in ('.le-francais.ru', 'le-francais.ru'):
                morsel['domain'] = '.le-francais.online'

        if getattr(response, 'streaming', False):
            return response

        content_type = response.get('Content-Type', '').lower()
        if any(ct in content_type for ct in self.REWRITABLE_CONTENT_TYPES) and response.content:
            try:
                decoded = response.content.decode(response.charset or 'utf-8')
            except UnicodeDecodeError:
                return response
            rewritten = rewrite_ru_urls_for_online(decoded)
            if rewritten != decoded:
                response.content = rewritten.encode(response.charset or 'utf-8')
                if response.has_header('Content-Length'):
                    response['Content-Length'] = str(len(response.content))

        return response


class FrameMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if settings.DEBUG:
            response['Content-Security-Policy'] = "frame-ancestors 'self' http://localhost:8081"
        elif getattr(request, 'is_online_domain', False):
            response['Content-Security-Policy'] = "frame-ancestors 'self' https://courses.le-francais.online"
        else:
            response['Content-Security-Policy'] = "frame-ancestors 'self' https://courses.le-francais.ru"
        return response


class EnforceCustomDomainMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if 'onrender.com' in request.get_host().lower():
            new_url = "https://www.le-francais.ru{}".format(request.get_full_path())
            return HttpResponsePermanentRedirect(new_url)
        return self.get_response(request)
```

Update `C:\Users\anton\PycharmProjects\le-francais\le_francais\settings\base.py`:
- Insert `'le_francais.middleware.DualDomainMiddleware',` immediately after `'le_francais.middleware.EnforceCustomDomainMiddleware',` (`line 133` — below `GZipMiddleware` and `HtmlMinifyMiddleware`, above `WhiteNoiseMiddleware` and `CustomSessionMiddleware`).
- After `SESSION_COOKIE_DOMAIN = '.le-francais.ru'` (`line 172`), add:
  ```python
  CSRF_TRUSTED_ORIGINS = ['.le-francais.ru', '.le-francais.online']
  ```
- Update `SOCIAL_AUTH_ALLOWED_REDIRECT_HOSTS` (`lines 525-529`) to:
  ```python
  SOCIAL_AUTH_ALLOWED_REDIRECT_HOSTS = [
      'www.le-francais.ru',
      'courses.le-francais.ru',
      'chat.le-francais.ru',
      'www.le-francais.online',
      'courses.le-francais.online',
      'chat.le-francais.online',
  ]
  ```
- Update `CORS_ORIGIN_REGEX_WHITELIST` and `CORS_ALLOWED_ORIGINS` (`lines 654-663`) to:
  ```python
  CORS_ORIGIN_REGEX_WHITELIST = [
      r'^(https?:\/\/)?((([a-zA-Z0-9-]+\.)?le-francais\.(ru|online))|(localhost))(:\d{1,5})?$',
  ]
  CORS_ALLOW_CREDENTIALS = True

  CORS_ALLOW_HEADERS = list(default_headers) + [
      'X-SessionID',
  ]

  CORS_ALLOWED_ORIGINS = [
      "https://courses.le-francais.ru",
      "https://courses.le-francais.online",
  ]
  ```

Update `C:\Users\anton\PycharmProjects\le-francais\le_francais\settings\production.py` (`lines 19-24`):
```python
ALLOWED_HOSTS = [
    'hidden-refuge-27954.onrender.com',
    'www.le-francais.ru',
    'le-francais.ru',
    'www.le-francais.online',
    'le-francais.online',
]
```

Update `C:\Users\anton\PycharmProjects\le-francais\le_francais\adapter.py` (`lines 6-11`):
```python
    def is_safe_url(self, url):
        from django.utils.http import is_safe_url
        allowed_hosts = [
            'courses.le-francais.ru',
            'www.le-francais.ru',
            'video.le-francais.ru',
            'courses.le-francais.online',
            'www.le-francais.online',
            'video.le-francais.online',
        ]
        if settings.DEBUG:
            allowed_hosts += ['localhost', '127.0.0.1', 'localhost:8080', 'localhost:8081']
        return is_safe_url(url, allowed_hosts=allowed_hosts)
```

Update `C:\Users\anton\PycharmProjects\le-francais\home\utils.py` (`lines 97-102`):
```python
def files_le_francais_url(path='', request=None):
    from le_francais.domains import get_files_base_url
    return '{}{}'.format(get_files_base_url(request), path)
```

- [ ] **Step 4: Run tests and Django system check to verify pass**

Run in PowerShell:
```powershell
Set-Location C:\Users\anton\PycharmProjects\le-francais; $env:DJANGO_SETTINGS_MODULE = "le_francais.settings.dev"; $env:MAMBA_ROOT_PREFIX = "C:\Users\anton\PycharmProjects\le-francais\tools\mamba_root"; .\tools\bin\micromamba.exe run -p .\tools\env python -c "import django, unittest, sys; django.setup(); r = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromName('home.test_dual_domain')); sys.exit(0 if r.wasSuccessful() else 1)"; .\tools\bin\micromamba.exe run -p .\tools\env python manage.py check
```
Expected: PASS (`5` tests passing, `System check identified no issues`).

- [ ] **Step 5: Stage & commit on a feature branch off `render` (when authorized)**

```powershell
Set-Location C:\Users\anton\PycharmProjects\le-francais
git switch -c feat/online-mirror-phase1 origin/render
git add le_francais\domains.py le_francais\middleware.py le_francais\settings\base.py le_francais\settings\production.py le_francais\adapter.py home\utils.py home\test_dual_domain.py
git commit -m "feat(domains): add request-scoped .online cookie and URL middleware"
```

---

### Task 2: `le-francais` Host-Aware SEO (`robots.txt`, Sitemap XML Wrapper, Canonicals) & AdFinity `2789`

**Files:**
- Create: `C:\Users\anton\PycharmProjects\le-francais\le_francais\sitemaps.py`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\le_francais\urls.py:45-57`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\templates\robots.txt:15-18`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\templates\pybb\topic.html:8`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\templates\forum.html:38-43,76-81`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\templates\base.html:38-44`
- Test: `C:\Users\anton\PycharmProjects\le-francais\home\test_dual_domain.py`

**Interfaces:**
- Consumes: `le_francais.domains.is_online_host`, `django.contrib.sitemaps.views.{index, sitemap}`
- Produces (`le_francais.sitemaps`):
  - `sitemap_index_view(request, sitemaps, **kwargs)` -> `TemplateResponse` (rendered XML rewritten to `https://www.le-francais.online` on `.online`)
  - `sitemap_section_view(request, sitemaps, section=None, **kwargs)` -> `TemplateResponse` (rendered XML rewritten to `https://www.le-francais.online` on `.online`)
  - `static_sitemap_view(request)` -> `HttpResponse` (`application/xml`)

- [ ] **Step 1: Append failing SEO & AdFinity tests to `home\test_dual_domain.py`**

Append to `C:\Users\anton\PycharmProjects\le-francais\home\test_dual_domain.py`:

```python
from django.template.loader import render_to_string
from django.template.response import TemplateResponse
from le_francais.sitemaps import _finalize_sitemap_response


class DualDomainSeoAndAdsTests(SimpleTestCase):
    def setUp(self):
        self.rf = RequestFactory()

    def test_robots_txt_uses_request_host(self):
        req_online = self.rf.get('/robots.txt', HTTP_HOST='www.le-francais.online', secure=True)
        txt_online = render_to_string('robots.txt', {'request': req_online}, request=req_online)
        self.assertIn('Host: https://www.le-francais.online', txt_online)
        self.assertIn('sitemap: https://www.le-francais.online/sitemap.xml', txt_online)
        self.assertNotIn('le-francais.ru', txt_online)

        req_ru = self.rf.get('/robots.txt', HTTP_HOST='www.le-francais.ru', secure=True)
        txt_ru = render_to_string('robots.txt', {'request': req_ru}, request=req_ru)
        self.assertIn('Host: https://www.le-francais.ru', txt_ru)
        self.assertIn('sitemap: https://www.le-francais.ru/sitemap.xml', txt_ru)

    def test_sitemap_response_helper_rewrites_online_xml_without_touching_ru(self):
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<urlset><url><loc>http://www.le-francais.ru/conjugaison/avoir/</loc></url>'
            '<url><loc>https://www.le-francais.ru/grammaire/articles/</loc></url></urlset>'
        )
        req_online = self.rf.get('/sitemap-wagtail.xml', HTTP_HOST='www.le-francais.online', secure=True)
        resp_online = _finalize_sitemap_response(req_online, HttpResponse(xml, content_type='application/xml'))
        body_online = resp_online.content.decode('utf-8')
        self.assertIn('<loc>https://www.le-francais.online/conjugaison/avoir/</loc>', body_online)
        self.assertIn('<loc>https://www.le-francais.online/grammaire/articles/</loc>', body_online)
        self.assertNotIn('le-francais.ru', body_online)

        req_ru = self.rf.get('/sitemap-wagtail.xml', HTTP_HOST='www.le-francais.ru', secure=True)
        resp_ru = _finalize_sitemap_response(req_ru, HttpResponse(xml, content_type='application/xml'))
        self.assertIn('https://www.le-francais.ru/grammaire/articles/', resp_ru.content.decode('utf-8'))

    def test_adfinity_tag_switches_to_2789_on_online(self):
        with open('home/templates/base.html', encoding='utf-8') as f:
            base_tpl = f.read()
        with open('home/templates/forum.html', encoding='utf-8') as f:
            forum_tpl = f.read()
        self.assertIn('https://cdn.adfinity.pro/code/2789/adfinity.js', base_tpl)
        self.assertIn('https://cdn.adfinity.pro/code/le-francais.ru/adfinity.js', base_tpl)
        self.assertIn('https://cdn.adfinity.pro/code/2789/adfinity.js', forum_tpl)
        self.assertIn('https://cdn.adfinity.pro/code/le-francais.ru/adfinity.js', forum_tpl)

        with open('home/templates/pybb/topic.html', encoding='utf-8') as f:
            topic_tpl = f.read()
        self.assertNotIn('href="https://www.le-francais.ru{{', topic_tpl)
        self.assertIn('https://{{ request.get_host }}{{ topic.get_absolute_url }}', topic_tpl)
```

- [ ] **Step 2: Run tests to verify failure**

```powershell
Set-Location C:\Users\anton\PycharmProjects\le-francais; $env:DJANGO_SETTINGS_MODULE = "le_francais.settings.dev"; $env:MAMBA_ROOT_PREFIX = "C:\Users\anton\PycharmProjects\le-francais\tools\mamba_root"; .\tools\bin\micromamba.exe run -p .\tools\env python -c "import django, unittest, sys; django.setup(); r = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromName('home.test_dual_domain')); sys.exit(0 if r.wasSuccessful() else 1)"
```
Expected: FAIL with `ModuleNotFoundError: No module named 'le_francais.sitemaps'`.

- [ ] **Step 3: Create `le_francais\sitemaps.py` and update `urls.py` & SEO/AdFinity templates**

Create `C:\Users\anton\PycharmProjects\le-francais\le_francais\sitemaps.py`:

```python
# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import re
from django.contrib.sitemaps import views as sitemaps_views
from django.http import HttpResponse
from django.template.loader import render_to_string

from le_francais.domains import is_online_host

_SITEMAP_RU_RE = re.compile(r'https?://(?:www\.)?le-francais\.ru\b', re.IGNORECASE)


def _finalize_sitemap_response(request, response):
    if hasattr(response, 'render') and callable(response.render):
        response.render()
    if not is_online_host(request.get_host()):
        return response
    decoded = response.content.decode(response.charset or 'utf-8')
    rewritten = _SITEMAP_RU_RE.sub('https://www.le-francais.online', decoded)
    response.content = rewritten.encode(response.charset or 'utf-8')
    if response.has_header('Content-Length'):
        response['Content-Length'] = str(len(response.content))
    return response


def sitemap_index_view(request, sitemaps, **kwargs):
    response = sitemaps_views.index(request, sitemaps=sitemaps, **kwargs)
    return _finalize_sitemap_response(request, response)


def sitemap_section_view(request, sitemaps, section=None, **kwargs):
    response = sitemaps_views.sitemap(request, sitemaps=sitemaps, section=section, **kwargs)
    return _finalize_sitemap_response(request, response)


def static_sitemap_view(request):
    xml = render_to_string('static_sitemap.xml', {'request': request}, request=request)
    response = HttpResponse(xml, content_type='application/xml')
    return _finalize_sitemap_response(request, response)
```

Modify `C:\Users\anton\PycharmProjects\le-francais\le_francais\urls.py`:
- Import `from le_francais import sitemaps as lf_sitemaps` next to line 34.
- Replace lines 49–56 with:
```python
    url(r'^sitemap\.xml$', lf_sitemaps.sitemap_index_view, {'sitemaps': sitemaps}),
    url(r'^sitemap-(?P<section>.+)\.xml$', lf_sitemaps.sitemap_section_view,
        {'sitemaps': sitemaps},
        name='django.contrib.sitemaps.views.sitemap'),

    url(r'^update_sitemap\.xml$', lf_sitemaps.static_sitemap_view),
```

Modify `C:\Users\anton\PycharmProjects\le-francais\home\templates\robots.txt` (`lines 16-18`):
```text
Host: https://{{ request.get_host }}

sitemap: https://{{ request.get_host }}/sitemap.xml
```

Modify `C:\Users\anton\PycharmProjects\le-francais\home\templates\pybb\topic.html` (`line 8`):
```django
{% block canonical %}<link rel="canonical" href="https://{{ request.get_host }}{{ topic.get_absolute_url }}{% if page_obj.number %}?page={{ page_obj.number }}{% endif %}"/>{% endblock %}
```

Modify `C:\Users\anton\PycharmProjects\le-francais\home\templates\base.html` (`lines 40-42`):
```django
        {% block adfinity %}
            {% if request.is_online_domain %}
                <script src="https://cdn.adfinity.pro/code/2789/adfinity.js" async></script>
            {% else %}
                <script src="https://cdn.adfinity.pro/code/le-francais.ru/adfinity.js" charset="utf-8" async></script>
            {% endif %}
        {% endblock %}
```

Modify `C:\Users\anton\PycharmProjects\le-francais\home\templates\forum.html` (`lines 39-42` and `lines 77-80`):
```django
        {% block adfinity %}
            {% if request.is_online_domain %}
                <script src="https://cdn.adfinity.pro/code/2789/adfinity.js" async></script>
            {% else %}
                <script src="https://cdn.adfinity.pro/code/le-francais.ru/adfinity.js" charset="utf-8" async></script>
            {% endif %}
        {% endblock %}
```
and
```django
	{% block canonical %}<link rel="canonical" href="{% split_canonical full_path %}"/>{% endblock %}
```

- [ ] **Step 4: Run tests to verify pass**

```powershell
Set-Location C:\Users\anton\PycharmProjects\le-francais; $env:DJANGO_SETTINGS_MODULE = "le_francais.settings.dev"; $env:MAMBA_ROOT_PREFIX = "C:\Users\anton\PycharmProjects\le-francais\tools\mamba_root"; .\tools\bin\micromamba.exe run -p .\tools\env python -c "import django, unittest, sys; django.setup(); r = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromName('home.test_dual_domain')); sys.exit(0 if r.wasSuccessful() else 1)"
```
Expected: PASS (`8` tests passing).

- [ ] **Step 5: Stage & commit Task 2 files (when authorized)**

```powershell
Set-Location C:\Users\anton\PycharmProjects\le-francais
git add le_francais\sitemaps.py le_francais\urls.py home\templates\robots.txt home\templates\pybb\topic.html home\templates\base.html home\templates\forum.html home\test_dual_domain.py
git commit -m "feat(seo): make robots, sitemaps, topic canonical, and AdFinity host-aware"
```

---

### Task 3: `le-francais` Cross-Portal SSO, RS256 JWT Multi-Domain Claims & Frontend Origins

**Files:**
- Modify: `C:\Users\anton\PycharmProjects\le-francais\le_francais\context_processors.py:27-36`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\le_francais\courses_client.py:9-28`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\le_francais\permsissions.py:17-27`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\le_francais_dictionary\utils.py:138-146`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\templates\account\silent_logout.html:1-9`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\templates\blocks\learning_apps_block.html:3-22`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\static\js\lessons.js:117-127`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\static\js\lessons.min.js:1`
- Test: `C:\Users\anton\PycharmProjects\le-francais\home\test_dual_domain.py`

**Interfaces:**
- Consumes: `le_francais.domains.{get_courses_base_url, get_files_base_url, get_portal_domain, get_courses_domain}`
- Produces:
  - `le_francais.permsissions.IsValidCourses`: accepts RS256 JWTs with `iss in ['courses.le-francais.ru', 'courses.le-francais.online']` and `aud in ['www.le-francais.ru', 'www.le-francais.online']`
  - `le_francais.courses_client.get_signed_token(aud, tld='ru')` -> `str`
  - `le_francais.courses_client.get_courses_packets(user_id, cross_site_name, tld='ru')` -> `list`

- [ ] **Step 1: Append failing JWT, context processor, and frontend origin tests to `home\test_dual_domain.py`**

Append to `C:\Users\anton\PycharmProjects\le-francais\home\test_dual_domain.py`:

```python
import datetime
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from unittest.mock import mock_open, patch

from le_francais.context_processors import courses_base_url
from le_francais.courses_client import get_signed_token
from le_francais.permsissions import IsValidCourses


class DualDomainSsoAndFrontendTests(SimpleTestCase):
    def setUp(self):
        self.rf = RequestFactory()
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.priv_pem = key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode('utf-8')
        self.pub_pem = key.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode('utf-8')

    @override_settings(DEBUG=False)
    def test_courses_base_url_context_processor_follows_request_tld(self):
        req_online = self.rf.get('/', HTTP_HOST='www.le-francais.online')
        req_ru = self.rf.get('/', HTTP_HOST='www.le-francais.ru')
        self.assertEqual(
            courses_base_url(req_online),
            {'COURSES_BASE_URL': 'https://courses.le-francais.online'},
        )
        self.assertEqual(
            courses_base_url(req_ru),
            {'COURSES_BASE_URL': 'https://courses.le-francais.ru'},
        )

    def test_is_valid_courses_accepts_both_ru_and_online_jwt_claims(self):
        perm = IsValidCourses()
        for iss, aud in [
            ('courses.le-francais.ru', 'www.le-francais.ru'),
            ('courses.le-francais.online', 'www.le-francais.online'),
        ]:
            tok = jwt.encode(
                {
                    'iss': iss,
                    'aud': aud,
                    'exp': datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=5),
                },
                self.priv_pem,
                algorithm='RS256',
            )
            req = self.rf.get('/api/auth/session/1/', HTTP_AUTHORIZATION='Bearer ' + tok)
            with patch('builtins.open', mock_open(read_data=self.pub_pem)):
                self.assertTrue(perm.has_permission(req, None))

        with patch('builtins.open', mock_open(read_data=self.priv_pem)):
            out_tok = get_signed_token('courses.le-francais.online', tld='online')
        decoded = jwt.decode(
            out_tok,
            self.pub_pem,
            algorithms=['RS256'],
            issuer='www.le-francais.online',
            audience='courses.le-francais.online',
        )
        self.assertEqual(decoded['iss'], 'www.le-francais.online')

    def test_silent_logout_learning_apps_and_lessons_js_support_online(self):
        req_online = self.rf.get('/accounts/logout/?silent=1', HTTP_HOST='www.le-francais.online')
        req_online.is_online_domain = True
        logout_html = render_to_string(
            'account/silent_logout.html',
            {'COURSES_BASE_URL': 'https://courses.le-francais.online'},
            request=req_online,
        )
        self.assertIn("postMessage('logged_out', 'https://courses.le-francais.online')", logout_html)

        with open('home/templates/blocks/learning_apps_block.html', encoding='utf-8') as f:
            la_tpl = f.read()
        self.assertIn('files.le-francais.online', la_tpl)

        with open('home/static/js/lessons.js', encoding='utf-8') as f:
            lessons_js = f.read()
        with open('home/static/js/lessons.min.js', encoding='utf-8') as f:
            lessons_min = f.read()
        self.assertIn('files.le-francais.online', lessons_js)
        self.assertIn('files.le-francais.online', lessons_min)
```

- [ ] **Step 2: Run tests to verify failure**

```powershell
Set-Location C:\Users\anton\PycharmProjects\le-francais; $env:DJANGO_SETTINGS_MODULE = "le_francais.settings.dev"; $env:MAMBA_ROOT_PREFIX = "C:\Users\anton\PycharmProjects\le-francais\tools\mamba_root"; .\tools\bin\micromamba.exe run -p .\tools\env python -c "import django, unittest, sys; django.setup(); r = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromName('home.test_dual_domain')); sys.exit(0 if r.wasSuccessful() else 1)"
```
Expected: FAIL (`courses_base_url` returns `.ru` on `.online`; `IsValidCourses` rejects `.online` JWT).

- [ ] **Step 3: Update SSO, JWT, `files_le_francais_url`, templates, and `lessons.js` / `lessons.min.js`**

Modify `C:\Users\anton\PycharmProjects\le-francais\le_francais\context_processors.py` (`lines 27-36`):
```python
def courses_base_url(request):
    from le_francais.domains import get_courses_base_url
    return {
        'COURSES_BASE_URL': get_courses_base_url(request)
    }
```

Modify `C:\Users\anton\PycharmProjects\le-francais\le_francais\courses_client.py` (`lines 9-28`):
```python
def get_signed_token(aud, tld=None):
    from le_francais.domains import get_portal_domain, get_request_tld
    active_tld = tld or get_request_tld()
    with open('le_francais.pem', 'r') as key_file:
        private_key = key_file.read()
    payload = {
        'iss': get_portal_domain(active_tld),
        'aud': aud,
        'exp': datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=5)
    }
    token = jwt.encode(payload, private_key, algorithm='RS256')
    return token


def get_courses_packets(user_id, cross_site_name, tld=None):
    from le_francais.domains import get_courses_domain, get_request_tld
    if not user_id or not cross_site_name:
        return []
    try:
        active_tld = tld or get_request_tld()
        effective_aud = get_courses_domain(active_tld) if active_tld == 'online' else cross_site_name
        base_url = 'https://' + get_courses_domain(active_tld) if active_tld == 'online' else settings.COURSES_BASE_URL
        token = get_signed_token(effective_aud, tld=active_tld)
        headers = {'Authorization': 'Bearer {}'.format(token)}
        url = '{}{}'.format(base_url, settings.COURSES_FETCH_PACKETS_PATH.format(user_id))
        response = requests.get(url, headers=headers, timeout=5)
```

Modify `C:\Users\anton\PycharmProjects\le-francais\le_francais\permsissions.py` (`lines 18-24`):
```python
            payload = jwt.decode(
                token,
                public_key,
                algorithms=['RS256'],
                issuer=['courses.le-francais.ru', 'courses.le-francais.online'],
                audience=['www.le-francais.ru', 'www.le-francais.online'],
            )
```

Modify `C:\Users\anton\PycharmProjects\le-francais\le_francais_dictionary\utils.py` (`lines 138-144`):
```python
        payload = jwt.decode(
            token,
            public_key,
            algorithms=['RS256'],
            issuer=['courses.le-francais.ru', 'courses.le-francais.online'],
            audience=['www.le-francais.ru', 'www.le-francais.online'],
        )
```

Modify `C:\Users\anton\PycharmProjects\le-francais\home\templates\account\silent_logout.html`:
```html
<!DOCTYPE html>
<html>
<body>
    <script>
        // Notify the parent window (courses site) that logout is complete
        window.parent.postMessage('logged_out', '{{ COURSES_BASE_URL|default:"https://courses.le-francais.ru" }}');
    </script>
</body>
</html>
```

Modify `C:\Users\anton\PycharmProjects\le-francais\home\templates\blocks\learning_apps_block.html` (`lines 3-20`):
```django
<iframe
  src="https://{% if request.is_online_domain %}files.le-francais.online{% else %}files.le-francais.ru{% endif %}/learning-apps/{{ self.app_id }}/"
  class="learning-apps-iframe"
  data-app-id="{{ self.app_id }}"
  title="{{ self.title|default:'Interactive exercise' }}"
  loading="lazy"
  style="border: 0; width: {{ self.width }}; min-height: 280px; height: {{ self.height }}; transition: height 0.2s ease-out;">
</iframe>

<script>
if (!window._leFrancaisLaResizeInitialized) {
  window._leFrancaisLaResizeInitialized = true;

  const ALLOWED_ORIGIN = (window.location.hostname === 'le-francais.online' || window.location.hostname.endsWith('.le-francais.online'))
    ? 'https://files.le-francais.online'
    : 'https://files.le-francais.ru';
  const IFRAME_SELECTOR = 'iframe.learning-apps-iframe, iframe[src*="learning-apps"]';
```

Modify `C:\Users\anton\PycharmProjects\le-francais\home\static\js\lessons.js` (`line 120`):
```javascript
            let filesHost = (window.location.hostname === 'le-francais.online' || window.location.hostname.endsWith('.le-francais.online'))
                ? 'https://files.le-francais.online'
                : 'https://files.le-francais.ru';
            let src = (filesHost + '/sound/' + activateSounds[index]);
```

Modify `C:\Users\anton\PycharmProjects\le-francais\home\static\js\lessons.min.js` (`line 1`, exact substring replacement):
Replace `let src="https://files.le-francais.ru/sound/"+activateSounds[index];` with:
`let src=((window.location.hostname==="le-francais.online"||window.location.hostname.endsWith(".le-francais.online"))?"https://files.le-francais.online":"https://files.le-francais.ru")+"/sound/"+activateSounds[index];`

- [ ] **Step 4: Run all tests in `home.tests.test_dual_domain` + `manage.py check`**

```powershell
Set-Location C:\Users\anton\PycharmProjects\le-francais; $env:DJANGO_SETTINGS_MODULE = "le_francais.settings.dev"; $env:MAMBA_ROOT_PREFIX = "C:\Users\anton\PycharmProjects\le-francais\tools\mamba_root"; .\tools\bin\micromamba.exe run -p .\tools\env python -c "import django, unittest, sys; django.setup(); r = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromName('home.test_dual_domain')); sys.exit(0 if r.wasSuccessful() else 1)"; .\tools\bin\micromamba.exe run -p .\tools\env python manage.py check
```
Expected: PASS (`11` tests passing).

- [ ] **Step 5: Stage & commit Task 3 files (when authorized)**

```powershell
Set-Location C:\Users\anton\PycharmProjects\le-francais
git add le_francais\context_processors.py le_francais\courses_client.py le_francais\permsissions.py le_francais_dictionary\utils.py home\templates\account\silent_logout.html home\templates\blocks\learning_apps_block.html home\static\js\lessons.js home\static\js\lessons.min.js home\test_dual_domain.py
git commit -m "feat(sso): support .le-francais.online JWT claims, logout postMessage, and files origin"
```

---

### Task 4: `courses-le-francais` ContextVar Dual-Domain Middleware, Cookies & SSO JWTs

**Files:**
- Create: `C:\Users\anton\PycharmProjects\courses-le-francais\courses_le_francais\domains.py`
- Modify: `C:\Users\anton\PycharmProjects\courses-le-francais\courses_le_francais\settings.py:36-50,102-120,152-158,429-435`
- Modify: `C:\Users\anton\PycharmProjects\courses-le-francais\courses_le_francais\le_francais_context_processors.py:1-8`
- Modify: `C:\Users\anton\PycharmProjects\courses-le-francais\courses_le_francais\le_francais_client.py:8-23`
- Modify: `C:\Users\anton\PycharmProjects\courses-le-francais\courses_le_francais\persmissions.py:27-37`
- Modify: `C:\Users\anton\PycharmProjects\courses-le-francais\courses_user\api_client.py:14-24`
- Modify: `C:\Users\anton\PycharmProjects\courses-le-francais\courses_user\middleware.py:171-188`
- Modify: `C:\Users\anton\PycharmProjects\courses-le-francais\courses_user\views.py:59-80`
- Modify: `C:\Users\anton\PycharmProjects\courses-le-francais\flash_cards\views.py:561-578`
- Modify: `C:\Users\anton\PycharmProjects\courses-le-francais\flash_cards\utils.py:8-69`
- Create: `C:\Users\anton\PycharmProjects\courses-le-francais\courses_user\tests_dual_domain.py`

**Interfaces:**
- Produces (`courses_le_francais.domains`):
  - `get_active_tld(request=None)` -> `str` (`'online'` | `'ru'`)
  - `get_cookie_domain(request=None)` -> `str | None` (`'.le-francais.online'` on `.online`, else `settings.SESSION_COOKIE_DOMAIN`)
  - `get_le_francais_base_url(request=None)` -> `str` (`'https://www.le-francais.online'` on `.online`, else `settings.LE_FRANCAIS_URL`)
  - `get_www_domain(request=None)` -> `str`
  - `get_courses_domain(request=None)` -> `str`
  - `DualDomainMiddleware`: sets/resets `_ACTIVE_TLD` `ContextVar` around `get_response`, rewrites `.le-francais.ru` cookie morsels (including `delete_cookie` `Max-Age=0`), and rewrites `(www|courses|files|video|chat|voting|volontaire)\.le-francais\.ru` on `.online` HTML/JSON responses (covering `videos_video` URLs and navbar branding without touching `ALLOWED_HOSTS[0]` for T-Bank).

- [ ] **Step 1: Write failing tests in `courses_user\tests_dual_domain.py`**

Create `C:\Users\anton\PycharmProjects\courses-le-francais\courses_user\tests_dual_domain.py`:

```python
import datetime
from unittest.mock import mock_open, patch

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.conf import settings
from django.http import HttpResponse, StreamingHttpResponse
from django.test import RequestFactory, SimpleTestCase, override_settings

from courses_le_francais.domains import (
    DualDomainMiddleware,
    get_active_tld,
    get_cookie_domain,
    get_le_francais_base_url,
    rewrite_ru_urls_for_online,
)
from courses_le_francais.le_francais_client import get_signed_token
from courses_le_francais.le_francais_context_processors import le_francais_urls_processor
from courses_le_francais.persmissions import IsValidLeFrancais
from courses_user.api_client import LeFrancaisAPIClient


class CoursesDualDomainTests(SimpleTestCase):
    def setUp(self):
        self.rf = RequestFactory()
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.priv_pem = key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode('utf-8')
        self.pub_pem = key.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode('utf-8')

    def test_allowed_hosts_keeps_ru_at_index_zero_for_tbank_webhook(self):
        self.assertEqual(settings.ALLOWED_HOSTS[0], 'courses.le-francais.ru')
        self.assertIn('courses.le-francais.online', settings.ALLOWED_HOSTS)
        self.assertIn('https://*.le-francais.online', settings.CSRF_TRUSTED_ORIGINS)

    @override_settings(SESSION_COOKIE_DOMAIN='.le-francais.ru', LE_FRANCAIS_URL='https://www.le-francais.ru')
    def test_contextvar_cookie_morsels_logout_delete_and_video_url_rewrite(self):
        captured = {}

        def inner(request):
            captured['tld'] = get_active_tld()
            captured['api_base'] = LeFrancaisAPIClient().base_url
            captured['ctx'] = le_francais_urls_processor(request)
            resp = HttpResponse(
                '<video src="https://video.le-francais.ru/media/videos/processed/1/hls/master.m3u8"></video>'
                '<span>support@le-francais.ru https://pay.le-francais.ru/?order=1</span>',
                content_type='text/html; charset=utf-8',
            )
            resp.set_cookie('courses_sessionid', 's1', domain='.le-francais.ru')
            resp.delete_cookie('sessionid', domain='.le-francais.ru')
            return resp

        mw = DualDomainMiddleware(inner)
        req_online = self.rf.get('/', HTTP_HOST='COURSES.LE-FRANCAIS.ONLINE:443')
        resp_online = mw(req_online)

        self.assertEqual(captured['tld'], 'online')
        self.assertEqual(captured['api_base'], 'https://www.le-francais.online')
        self.assertEqual(captured['ctx']['LE_FRANCAIS_URL'], 'https://www.le-francais.online')
        self.assertEqual(get_active_tld(), 'ru')  # ContextVar reset after request!
        self.assertEqual(resp_online.cookies['courses_sessionid']['domain'], '.le-francais.online')
        self.assertEqual(resp_online.cookies['sessionid']['domain'], '.le-francais.online')
        self.assertEqual(resp_online.cookies['sessionid']['max-age'], 0)
        body = resp_online.content.decode('utf-8')
        self.assertIn('https://video.le-francais.online/media/videos/processed/1/hls/master.m3u8', body)
        self.assertIn('support@le-francais.ru', body)
        self.assertIn('https://pay.le-francais.ru/?order=1', body)

    def test_streaming_response_and_jwt_dual_domain_claims(self):
        mw = DualDomainMiddleware(
            lambda _r: StreamingHttpResponse(iter([b'https://video.le-francais.ru/seg.m4s']), content_type='video/iso.segment')
        )
        resp = mw(self.rf.get('/seg.m4s', HTTP_HOST='courses.le-francais.online'))
        self.assertEqual(b''.join(resp.streaming_content), b'https://video.le-francais.ru/seg.m4s')

        perm = IsValidLeFrancais()
        for iss, aud in [
            ('www.le-francais.ru', 'courses.le-francais.ru'),
            ('www.le-francais.online', 'courses.le-francais.online'),
        ]:
            tok = jwt.encode(
                {
                    'iss': iss,
                    'aud': aud,
                    'exp': datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=5),
                },
                self.priv_pem,
                algorithm='RS256',
            )
            req = self.rf.get('/flashcards/api/1/packets/', HTTP_AUTHORIZATION=f'Bearer {tok}')
            with patch('builtins.open', mock_open(read_data=self.pub_pem)):
                self.assertTrue(perm.has_permission(req, None))

        def check_online_token(_req):
            with patch('builtins.open', mock_open(read_data=self.priv_pem)):
                return HttpResponse(get_signed_token())

        tok_resp = DualDomainMiddleware(check_online_token)(
            self.rf.get('/', HTTP_HOST='courses.le-francais.online')
        )
        decoded = jwt.decode(
            tok_resp.content.decode('utf-8'),
            self.pub_pem,
            algorithms=['RS256'],
            issuer='courses.le-francais.online',
            audience='www.le-francais.online',
        )
        self.assertEqual(decoded['iss'], 'courses.le-francais.online')
```

- [ ] **Step 2: Run test suite in `courses-le-francais` to verify failure**

```powershell
Set-Location C:\Users\anton\PycharmProjects\courses-le-francais; uv run python manage.py test courses_user.tests_dual_domain --verbosity=2
```
Expected: FAIL with `ModuleNotFoundError: No module named 'courses_le_francais.domains'`.

- [ ] **Step 3: Implement `courses_le_francais\domains.py` and wire settings, SSO, and JWT modules**

Create `C:\Users\anton\PycharmProjects\courses-le-francais\courses_le_francais\domains.py`:

```python
import contextvars
import re
from django.conf import settings

ONLINE_ROOT = 'le-francais.online'
REWRITABLE_SUBDOMAINS = ('www', 'courses', 'files', 'video', 'chat', 'voting', 'volontaire')
_SUBDOMAIN_RE = re.compile(
    r'(?<![@\w.-])(' + '|'.join(REWRITABLE_SUBDOMAINS) + r')\.le-francais\.ru\b',
    re.IGNORECASE,
)

_ACTIVE_TLD: contextvars.ContextVar[str] = contextvars.ContextVar('active_tld', default='ru')


def is_online_host(host: str | None) -> bool:
    if not host:
        return False
    clean = host.split(':', 1)[0].strip().lower()
    return clean == ONLINE_ROOT or clean.endswith('.' + ONLINE_ROOT)


def get_active_tld(request=None) -> str:
    if request is not None:
        if getattr(request, 'active_tld', None) in ('online', 'ru'):
            return request.active_tld
        try:
            host = request.get_host()
        except Exception:
            host = request.META.get('HTTP_HOST', '')
        return 'online' if is_online_host(host) else 'ru'
    return _ACTIVE_TLD.get()


def get_www_domain(request=None) -> str:
    return 'www.le-francais.online' if get_active_tld(request) == 'online' else 'www.le-francais.ru'


def get_courses_domain(request=None) -> str:
    return 'courses.le-francais.online' if get_active_tld(request) == 'online' else 'courses.le-francais.ru'


def get_cookie_domain(request=None) -> str | None:
    default_domain = getattr(settings, 'SESSION_COOKIE_DOMAIN', None)
    if default_domain is None:
        return None
    return '.le-francais.online' if get_active_tld(request) == 'online' else default_domain


def get_le_francais_base_url(request=None) -> str:
    if get_active_tld(request) == 'online' and not getattr(settings, 'LOCAL_DEBUG', False):
        return 'https://www.le-francais.online'
    return settings.LE_FRANCAIS_URL.rstrip('/')


def rewrite_ru_urls_for_online(text: str) -> str:
    if not text or 'le-francais.ru' not in text.lower():
        return text
    return _SUBDOMAIN_RE.sub(lambda m: f'{m.group(1)}.le-francais.online', text)


class DualDomainMiddleware:
    REWRITABLE_CONTENT_TYPES = ('text/html', 'application/json')

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        tld = get_active_tld(request)
        request.active_tld = tld
        request.is_online_domain = (tld == 'online')
        token = _ACTIVE_TLD.set(tld)
        try:
            response = self.get_response(request)
        finally:
            _ACTIVE_TLD.reset(token)

        if not request.is_online_domain:
            return response

        for morsel in response.cookies.values():
            if morsel.get('domain') in ('.le-francais.ru', 'le-francais.ru'):
                morsel['domain'] = '.le-francais.online'

        if getattr(response, 'streaming', False):
            return response

        content_type = response.get('Content-Type', '').lower()
        if any(ct in content_type for ct in self.REWRITABLE_CONTENT_TYPES) and response.content:
            try:
                decoded = response.content.decode(response.charset or 'utf-8')
            except UnicodeDecodeError:
                return response
            rewritten = rewrite_ru_urls_for_online(decoded)
            if rewritten != decoded:
                response.content = rewritten.encode(response.charset or 'utf-8')
                if response.has_header('Content-Length'):
                    response['Content-Length'] = str(len(response.content))

        return response
```

Modify `C:\Users\anton\PycharmProjects\courses-le-francais\courses_le_francais\settings.py`:
- `ALLOWED_HOSTS` (`lines 36-38` — keep `'courses.le-francais.ru'` at index `0`):
  ```python
  ALLOWED_HOSTS = [
      'courses.le-francais.ru',
      'courses.le-francais.online',
      'courses-le-francais.onrender.com',
  ]
  ```
- `MIDDLEWARE` (`line 104`): Insert `'courses_le_francais.domains.DualDomainMiddleware',` immediately after `"whitenoise.middleware.WhiteNoiseMiddleware",`.
- `CSRF_TRUSTED_ORIGINS` (`line 152`):
  ```python
  CSRF_TRUSTED_ORIGINS = [
      'https://*.le-francais.ru',
      'https://*.le-francais.online',
      "https://courses-le-francais.s3.amazonaws.com",
      "https://courses-le-francais-pr-6.onrender.com/",
  ]
  ```
- `CORS_ALLOWED_ORIGINS` (`lines 429-434`):
  ```python
  CORS_ALLOWED_ORIGINS = [
      "https://courses-le-francais.s3.amazonaws.com",
      "https://files.le-francais.ru",
      "https://chat.le-francais.ru",
      "https://www.le-francais.ru",
      "https://files.le-francais.online",
      "https://chat.le-francais.online",
      "https://www.le-francais.online",
  ]
  ```

Modify `C:\Users\anton\PycharmProjects\courses-le-francais\courses_le_francais\le_francais_context_processors.py`:
```python
from django.conf import settings
from courses_le_francais.domains import get_active_tld, get_le_francais_base_url


def le_francais_urls_processor(request):
    base_url = get_le_francais_base_url(request)
    if get_active_tld(request) == 'online' and not getattr(settings, 'LOCAL_DEBUG', False):
        login_url = f'{base_url}/accounts/login/'
    else:
        login_url = settings.LE_FRANCAIS_LOGIN_URL
    return {
        'LE_FRANCAIS_URL': base_url,
        'LE_FRANCAIS_LOGIN_URL': login_url,
    }
```

Modify `C:\Users\anton\PycharmProjects\courses-le-francais\courses_le_francais\le_francais_client.py` (`lines 8-23`):
```python
def get_signed_token(aud=None):
    from courses_le_francais.domains import get_courses_domain, get_www_domain

    if aud is None:
        aud = get_www_domain()
    key_path = 'private.pem'
    if not os.path.exists(key_path):
        base_dir = getattr(settings, 'BASE_DIR', None)
        if base_dir and os.path.exists(os.path.join(base_dir, 'private.pem')):
            key_path = os.path.join(base_dir, 'private.pem')

    with open(key_path, 'r') as key_file:
        private_key = key_file.read()
    payload = {
        'iss': get_courses_domain(),
        'aud': aud,
        'exp': datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=5)
    }
    token = jwt.encode(payload, private_key, algorithm='RS256')
    return token
```

Modify `C:\Users\anton\PycharmProjects\courses-le-francais\courses_le_francais\persmissions.py` (`lines 28-34`):
```python
            payload = jwt.decode(
                token,
                public_key,
                algorithms=['RS256'],
                issuer=['www.le-francais.ru', 'www.le-francais.online'],
                audience=['courses.le-francais.ru', 'courses.le-francais.online'],
            )
```

Modify `C:\Users\anton\PycharmProjects\courses-le-francais\courses_user\api_client.py` (`lines 14-17`):
```python
class LeFrancaisAPIClient:
    def __init__(self, request=None):
        from courses_le_francais.domains import get_le_francais_base_url
        self.base_url = get_le_francais_base_url(request)
```

Modify `C:\Users\anton\PycharmProjects\courses-le-francais\courses_user\middleware.py` (`line 179`):
Replace `domain=getattr(settings, 'SESSION_COOKIE_DOMAIN', None),` with:
```python
                domain=get_cookie_domain(request),
```
(importing `from courses_le_francais.domains import get_cookie_domain` at top of `courses_user\middleware.py`).

Modify `C:\Users\anton\PycharmProjects\courses-le-francais\courses_user\views.py` (`lines 59-80`):
Use `get_le_francais_base_url(request)` in `logout_view` and `wagtail_logout_view` (`f"{get_le_francais_base_url(request)}/accounts/logout/"`), and `get_cookie_domain(request)` in `logout_finish_view` (`response.delete_cookie('sessionid', domain=get_cookie_domain(request))`).

Modify `C:\Users\anton\PycharmProjects\courses-le-francais\flash_cards\views.py` (`lines 571-572`):
```python
        'aud': getattr(settings, 'SSO_JWT_AUDIENCE', None) or get_www_domain(),
        'iss': getattr(settings, 'SSO_JWT_ISSUER', None) or get_courses_domain(),
```
(importing `from courses_le_francais.domains import get_courses_domain, get_www_domain`).

Modify `C:\Users\anton\PycharmProjects\courses-le-francais\flash_cards\utils.py` (`lines 14, 30, 47, 64`):
Import `from courses_le_francais.domains import get_le_francais_base_url` and replace `f'{settings.LE_FRANCAIS_URL}/...'` with `f'{get_le_francais_base_url()}/...'` at lines 14, 30, 47, and 64.

- [ ] **Step 4: Run tests and Django check in `courses-le-francais`**

```powershell
Set-Location C:\Users\anton\PycharmProjects\courses-le-francais; uv run python manage.py test courses_user.tests_dual_domain --verbosity=2; uv run python manage.py check
```
Expected: PASS (`3` tests passing, `System check identified no issues`).

- [ ] **Step 5: Stage & commit Task 4 files on a feature branch off `master` (when authorized)**

```powershell
Set-Location C:\Users\anton\PycharmProjects\courses-le-francais
git switch -c feat/online-mirror-phase1 origin/master
git add courses_le_francais\domains.py courses_le_francais\settings.py courses_le_francais\le_francais_context_processors.py courses_le_francais\le_francais_client.py courses_le_francais\persmissions.py courses_user\api_client.py courses_user\middleware.py courses_user\views.py flash_cards\views.py flash_cards\utils.py courses_user\tests_dual_domain.py
git commit -m "feat(domains): add dual-domain .le-francais.online middleware, cookies, and SSO JWT claims"
```

---

### Task 5: `myvideosite` & Orange Pi (`<orange-pi-ip>:<ssh-port>`) Dual-Domain Video & Volontaire Setup

**Files:**
- Modify: `C:\Users\anton\PycharmProjects\myvideosite\myvideosite\settings.py:28-42`
- Modify: `C:\Users\anton\PycharmProjects\myvideosite\nginx\nginx.conf:35,57,73,92`
- Create: `C:\Users\anton\PycharmProjects\myvideosite\authapp\tests_dual_domain.py`
- Modify (Remote `<ssh-user>@<orange-pi-ip>:<ssh-port>`): `/root/myvideosite/myvideosite/settings.py`, `/root/myvideosite/nginx/nginx.conf`, `/etc/caddy/Caddyfile`

**Interfaces:**
- Produces: `video.le-francais.online` and `volontaire.le-francais.online` TLS termination on Caddy `:443`, `myvideosite` Django host/CSRF acceptance, and Nginx `valid_referers` allowing embeds from `*.le-francais.online` alongside `*.le-francais.ru`.

- [ ] **Step 1: Write failing configuration test in `myvideosite\authapp\tests_dual_domain.py`**

Create `C:\Users\anton\PycharmProjects\myvideosite\authapp\tests_dual_domain.py`:

```python
from pathlib import Path
from django.conf import settings
from django.http.request import validate_host
from django.test import SimpleTestCase


class VideoDualDomainTests(SimpleTestCase):
    def test_allowed_hosts_and_csrf_origins_accept_online_and_ru(self):
        self.assertTrue(validate_host('video.le-francais.ru', settings.ALLOWED_HOSTS))
        self.assertTrue(validate_host('video.le-francais.online', settings.ALLOWED_HOSTS))
        self.assertIn('https://video.le-francais.online', settings.CSRF_TRUSTED_ORIGINS)
        self.assertIn('https://*.le-francais.online', settings.CSRF_TRUSTED_ORIGINS)

    def test_nginx_conf_allows_online_referers_in_all_four_locations(self):
        nginx_conf = (Path(settings.BASE_DIR) / 'nginx' / 'nginx.conf').read_text(encoding='utf-8')
        referer_lines = [
            line.strip()
            for line in nginx_conf.splitlines()
            if line.strip().startswith('valid_referers ')
        ]
        self.assertEqual(len(referer_lines), 4)
        for line in referer_lines:
            self.assertIn('*.le-francais.ru', line)
            self.assertIn('*.le-francais.online', line)
            self.assertIn('le-francais.online', line)
```

- [ ] **Step 2: Verify failure before editing `myvideosite`**

Run test inside Docker on `<orange-pi-ip>:<ssh-port>` (or local Python env if present):
```powershell
Set-Location C:\Users\anton\PycharmProjects\myvideosite; python -c "import pathlib; t = pathlib.Path('nginx/nginx.conf').read_text(); assert '*.le-francais.online' in t"
```
Expected: FAIL (`AssertionError`).

- [ ] **Step 3: Update `myvideosite\settings.py` and `nginx\nginx.conf` locally**

Modify `C:\Users\anton\PycharmProjects\myvideosite\myvideosite\settings.py` (`lines 28-42`):
```python
ALLOWED_HOSTS = [
    'web',
    'localhost',
    '127.0.0.1',
    '10.100.102.207',
    'video.le-francais.ru',
    'video.le-francais.online',
    '.le-francais.online',
    '192.168.0.135',
]
CSRF_TRUSTED_ORIGINS = [
    'http://10.100.102.207:8090',
    'http://10.100.102.208:8090',
    'http://localhost:8090',
    'http://localhost:8082',
    'https://localhost:8082',
    'http://127.0.0.1:8082',
    'https://127.0.0.1:8082',
    'http://127.0.0.1:8090',
    'http://video.le-francais.ru',
    'https://video.le-francais.ru',
    'https://video.le-francais.online',
    'https://*.le-francais.online',
    'http://192.168.0.135:8082',
]
```

Modify all 4 `valid_referers` lines (`lines 35, 57, 73, 92`) in `C:\Users\anton\PycharmProjects\myvideosite\nginx\nginx.conf`:
```nginx
        valid_referers none blocked server_names *.le-francais.ru le-francais.ru *.le-francais.online le-francais.online 127.0.0.1 courses-le-francais.onrender.com;
```

- [ ] **Step 4: Sync `myvideosite` & update `/etc/caddy/Caddyfile` on Orange Pi (`<orange-pi-ip>:<ssh-port>`) and run tests**

*(Note: Run Caddy reload **after** Task 6 Step 1 creates DNS `A` records for `video.le-francais.online` and `volontaire.le-francais.online` so Caddy's ACME HTTP-01 challenge succeeds immediately.)*

```powershell
scp -P <ssh-port> -i "<ssh-key>" C:\Users\anton\PycharmProjects\myvideosite\myvideosite\settings.py <ssh-user>@<orange-pi-ip>:/root/myvideosite/myvideosite/settings.py
scp -P <ssh-port> -i "<ssh-key>" C:\Users\anton\PycharmProjects\myvideosite\nginx\nginx.conf <ssh-user>@<orange-pi-ip>:/root/myvideosite/nginx/nginx.conf
scp -P <ssh-port> -i "<ssh-key>" C:\Users\anton\PycharmProjects\myvideosite\authapp\tests_dual_domain.py <ssh-user>@<orange-pi-ip>:/root/myvideosite/authapp/tests_dual_domain.py
ssh -p <ssh-port> -i "<ssh-key>" <ssh-user>@<orange-pi-ip> "docker exec myvideosite-web-1 python manage.py test authapp.tests_dual_domain -v 2 && docker exec myvideosite-nginx-1 nginx -t && docker exec myvideosite-nginx-1 nginx -s reload && docker restart myvideosite-web-1"
```

Append to `/etc/caddy/Caddyfile` on `<ssh-user>@<orange-pi-ip>:<ssh-port>` (preserving all existing `.ru` blocks):
```caddyfile
volontaire.le-francais.online {
	reverse_proxy localhost:3000
}

video.le-francais.online {
	reverse_proxy localhost:8082
}
```
Validate and reload Caddy:
```powershell
ssh -p <ssh-port> -i "<ssh-key>" <ssh-user>@<orange-pi-ip> "caddy validate --config /etc/caddy/Caddyfile && systemctl reload caddy"
```
Expected: `Valid configuration` and `Ran 2 tests ... OK`.

- [ ] **Step 5: Stage & commit `myvideosite` files locally (when authorized)**

```powershell
Set-Location C:\Users\anton\PycharmProjects\myvideosite
git switch -c feat/online-mirror-phase1 origin/master
git add myvideosite\settings.py nginx\nginx.conf authapp\tests_dual_domain.py
git commit -m "feat(domains): allow .le-francais.online hosts, CSRF origins, and video referers"
```

---

### Task 6: Cloudflare TLS ECH Disable, Grey-Cloud DNS, Firebase `voting` & Google Search Console / OAuth

**Files / External Systems:**
- Cloudflare Zone: `le-francais.online` (`732fceb76dca6208fdace40dff7765ba`) via `cloudflare-api:execute` MCP tool
- Firebase Hosting Console: project `photo-voting-930f3` (`voting.le-francais.online`)
- Google Search Console & Google Cloud Console OAuth Consent Screen / Credentials

**Interfaces:**
- Produces: Active DNS resolution (`proxied: false`) for `@`, `www`, `courses`, `files`, `chat` (`<firstvds-ip>`), `video`, `volontaire` (`<orange-pi-ip>`), and `voting` (`photo-voting-930f3`), `ech = "off"`, verified GSC Domain property `le-francais.online`, and Authorized Redirect URI `https://www.le-francais.online/complete/google-oauth2/`.

- [ ] **Step 1: Disable TLS ECH and create Grey-Cloud `A` / `CNAME` records in Cloudflare via MCP**

Execute via `cloudflare-api:execute`:
```javascript
async () => {
  const zoneId = '732fceb76dca6208fdace40dff7765ba';

  // 1. Disable TLS ECH
  const echResp = await cloudflare.request({
    method: 'PATCH',
    path: `/zones/${zoneId}/settings/ech`,
    body: { value: 'off' }
  });

  // 2. Ensure Grey-Cloud DNS records exist idempotently
  const existing = await cloudflare.request({
    method: 'GET',
    path: `/zones/${zoneId}/dns_records`,
    query: { per_page: 100 }
  });
  const byKey = new Map(
    (existing.result || []).map(r => [`${r.type}:${r.name}`, r])
  );

  const desired = [
    { type: 'A', name: 'le-francais.online', content: '<firstvds-ip>', proxied: false, ttl: 600 },
    { type: 'A', name: 'www.le-francais.online', content: '<firstvds-ip>', proxied: false, ttl: 600 },
    { type: 'A', name: 'courses.le-francais.online', content: '<firstvds-ip>', proxied: false, ttl: 600 },
    { type: 'A', name: 'files.le-francais.online', content: '<firstvds-ip>', proxied: false, ttl: 600 },
    { type: 'A', name: 'video.le-francais.online', content: '<orange-pi-ip>', proxied: false, ttl: 600 },
    { type: 'A', name: 'volontaire.le-francais.online', content: '<orange-pi-ip>', proxied: false, ttl: 600 },
    { type: 'CNAME', name: 'voting.le-francais.online', content: 'photo-voting-930f3.web.app', proxied: false, ttl: 600 },
    { type: 'TXT', name: 'voting.le-francais.online', content: 'hosting-site=photo-voting-930f3', ttl: 300 }
  ];

  const created = [];
  for (const rec of desired) {
    const key = `${rec.type}:${rec.name}`;
    if (!byKey.has(key)) {
      const res = await cloudflare.request({
        method: 'POST',
        path: `/zones/${zoneId}/dns_records`,
        body: rec
      });
      created.push(res.result);
    }
  }
  return { ech: echResp.result, createdCount: created.length, created };
}
```

- [ ] **Step 2: Verify ECH is `off` and DNS resolves publicly**

Run in PowerShell:
```powershell
foreach ($h in @('le-francais.online','www.le-francais.online','courses.le-francais.online','files.le-francais.online','chat.le-francais.online','video.le-francais.online','volontaire.le-francais.online','voting.le-francais.online')) {
  Resolve-DnsName -Name $h -Server 1.1.1.1 | Select-Object Name, Type, IPAddress, NameHost
}
```
Expected: `@`, `www`, `courses`, `files`, `chat` -> `<firstvds-ip>`; `video`, `volontaire` -> `<orange-pi-ip>`; `voting` -> `photo-voting-930f3.web.app`.

- [ ] **Step 3: Register `voting.le-francais.online` in Firebase Hosting Console (`photo-voting-930f3`)**

1. In Firebase Console → `photo-voting-930f3` → **Hosting → Add custom domain**, enter `voting.le-francais.online`.
2. If Firebase requests switching from `CNAME photo-voting-930f3.web.app` to `A 199.36.158.100` or provides an additional ACME `_acme-challenge.voting.le-francais.online` `TXT` token, update that exact record in Cloudflare via `cloudflare-api:execute` so Firebase finishes SSL provisioning (`Connected`).

- [ ] **Step 4: Verify `le-francais.online` in Google Search Console & authorize Google OAuth callback (strict order)**

1. Open Google Search Console (logged into the **Owner** Google account of `le-francais.ru`) → **Add property → Domain → `le-francais.online`**.
2. Copy the `google-site-verification=...` string and create a root `TXT` record on `le-francais.online` via `cloudflare-api:execute`, then click **Verify** in GSC.
3. Open Google Cloud Console (project owning `SOCIAL_AUTH_GOOGLE_OAUTH2_KEY`) → **APIs & Services → OAuth consent screen → Edit App → Authorized domains** → add `le-francais.online` and save.
4. Go to **APIs & Services → Credentials → OAuth 2.0 Client ID** → under **Authorized redirect URIs**, append `https://www.le-francais.online/complete/google-oauth2/` (keep `https://www.le-francais.ru/complete/google-oauth2/` intact) and save.

---

### Task 7: FirstVDS (`<firstvds-ip>`) ISPmanager Registration, Let's Encrypt, `files` / `listen_v2.php`, `chat`, and Two-Stage `gate.conf`

**Files (Remote `<ssh-user>@<firstvds-ip>`):**
- Modify: `/etc/nginx/conf.d/render_cache.conf`
- Create: `/etc/nginx/conf.d/online-gate-map.conf`
- Create: `/etc/nginx/online_qa.htpasswd`
- Register via `mgrctl -m ispmgr`: `le-francais.online` (alias `www.le-francais.online`), `courses.le-francais.online`, `files.le-francais.online` (`home=www/files.le-francais.ru`, `php_mode=php_mode_cgi`) + Let's Encrypt certs
- Create: `/etc/nginx/vhosts-resources/le-francais.online/proxy-and-gate.conf`
- Create: `/etc/nginx/vhosts-resources/courses.le-francais.online/proxy-and-gate.conf`
- Create: `/etc/nginx/vhosts-resources/files.le-francais.online/cors-and-internal.conf`
- Modify: `/var/www/www-root/data/www/files.le-francais.ru/listen_v2.php`
- Modify: `chat.le-francais.online` (`mgrctl` `redirect_http=on` + CSP `img-src` update)

**Interfaces:**
- Consumes: DNS `A` records pointing `@`, `www`, `courses`, `files`, `chat` `.le-francais.online` to `<firstvds-ip>` (from Task 6).
- Produces: ISPmanager-visible `.online` webdomains with auto-renewing Let's Encrypt certs, domain-isolated `RENDER_CACHE`, working `listen_v2.php` on both `.ru` and `.online`, and two-stage moderation gate (`$online_gate_stage` defaulting to `"qa"`).

- [ ] **Step 1: Harden `/etc/nginx/conf.d/render_cache.conf` and create `/etc/nginx/conf.d/online-gate-map.conf` + `/etc/nginx/online_qa.htpasswd`**

On `<ssh-user>@<firstvds-ip>`:

1. Update `/etc/nginx/conf.d/render_cache.conf`:
```nginx
proxy_cache_path /var/cache/nginx levels=1:2 keys_zone=RENDER_CACHE:10m max_size=1g inactive=60m use_temp_path=off;
proxy_cache_key "$scheme://$host$request_uri";
```

2. Create `/etc/nginx/conf.d/online-gate-map.conf` (`http {}` context — starts in `"qa"` Stage A):
```nginx
# Stage toggle: set to "qa" during Stage A testing, flip to "moderation" for Stage B (AdSense + RSYa review),
# and set to "open" on Day X.
map $host $online_gate_stage {
    default "qa";
}

# Optional IP allowlist that bypasses Stage A Basic Auth (add admin/tester IPs here if desired)
geo $online_qa_allow_ip {
    default 0;
    127.0.0.1/32 1;
    <firstvds-ip>/32 1;
}

# Search-engine web indexers blocked with 401 during Stage B moderation so zero duplicate .online pages
# are indexed in Google/Bing/Yandex Search prior to Day X (note: Mediapartners-Google & YandexPartner are NOT matched here!)
map $http_user_agent $is_search_indexer {
    default 0;
    "~*(Googlebot|Google-InspectionTool|GoogleOther|bingbot|YandexBot|YandexImages|YandexAccessibilityBot|DuckDuckBot|Applebot|PetalBot|Baiduspider|SemrushBot|AhrefsBot)" 1;
}

map "$online_gate_stage:$online_qa_allow_ip:$is_search_indexer" $online_auth_realm {
    "~^open:"          "off";
    "~^qa:1:"          "off";
    "~^qa:0:"          "Restricted QA";
    "~^moderation:1:"  "off";
    "~^moderation:0:0" "off";
    "~^moderation:0:1" "Restricted QA";
    default            "Restricted QA";
}

# Dynamic CORS origin map for files.le-francais.online
map $http_origin $files_online_cors_origin {
    default "*";
    "https://photo-voting-930f3.web.app"   $http_origin;
    "https://voting.le-francais.online"    $http_origin;
    "https://www.le-francais.online"       $http_origin;
    "https://courses.le-francais.online"   $http_origin;
}
```

3. Generate `/etc/nginx/online_qa.htpasswd` (using `openssl passwd -6` on `<firstvds-ip>` with a dedicated QA password):
```powershell
ssh <ssh-user>@<firstvds-ip> "umask 077; PASS=\$(openssl rand -base64 16); HASH=\$(openssl passwd -6 \"\$PASS\"); printf 'qa:%s\n' \"\$HASH\" > /etc/nginx/online_qa.htpasswd; chmod 640 /etc/nginx/online_qa.htpasswd; chown root:www-data /etc/nginx/online_qa.htpasswd; echo \"QA_USER=qa QA_PASS=\$PASS\""
```

- [ ] **Step 2: Register `le-francais.online`, `courses.le-francais.online`, and `files.le-francais.online` + Let's Encrypt certs via ISPmanager `mgrctl`**

Run on `<ssh-user>@<firstvds-ip>`:
```bash
# 1. Main site (le-francais.online + www.le-francais.online)
/usr/local/mgr5/sbin/mgrctl -m ispmgr webdomain.edit \
  owner=www-root name=le-francais.online aliases="www.le-francais.online" \
  home=www/le-francais.online ipsrc=manual ipaddrs=<firstvds-ip> \
  php=off secure=on redirect_http=on sok=ok

# 2. Courses site (courses.le-francais.online)
/usr/local/mgr5/sbin/mgrctl -m ispmgr webdomain.edit \
  owner=www-root name=courses.le-francais.online aliases="" \
  home=www/courses.le-francais.online ipsrc=manual ipaddrs=<firstvds-ip> \
  php=off secure=on redirect_http=on sok=ok

# 3. Files site (files.le-francais.online sharing /var/www/www-root/data/www/files.le-francais.ru + PHP CGI 8.3)
/usr/local/mgr5/sbin/mgrctl -m ispmgr webdomain.edit \
  owner=www-root name=files.le-francais.online aliases="" \
  home=www/files.le-francais.ru ipsrc=manual ipaddrs=<firstvds-ip> \
  php=on php_mode=php_mode_cgi php_cgi_version=isp-php83 secure=on redirect_http=on sok=ok

# 4. Enable HTTP->HTTPS redirect on existing chat.le-francais.online
/usr/local/mgr5/sbin/mgrctl -m ispmgr webdomain.edit \
  elid=chat.le-francais.online redirect_http=on sok=ok

# 5. Issue Let's Encrypt certificates via ISPmanager so auto-renewal cron manages them
/usr/local/mgr5/sbin/mgrctl -m ispmgr letsencrypt.generate \
  user=www-root domain=le-francais.online certname=le-francais.online_le1 \
  domain_name="le-francais.online www.le-francais.online" enable_cert=on sok=ok

/usr/local/mgr5/sbin/mgrctl -m ispmgr letsencrypt.generate \
  user=www-root domain=courses.le-francais.online certname=courses.le-francais.online_le1 \
  domain_name="courses.le-francais.online" enable_cert=on sok=ok

/usr/local/mgr5/sbin/mgrctl -m ispmgr letsencrypt.generate \
  user=www-root domain=files.le-francais.online certname=files.le-francais.online_le1 \
  domain_name="files.le-francais.online" enable_cert=on sok=ok
```
Verify all 4 `.online` sites and active Let's Encrypt certs appear in ISPmanager:
```powershell
ssh <ssh-user>@<firstvds-ip> "/usr/local/mgr5/sbin/mgrctl -m ispmgr webdomain | grep '\.online'; /usr/local/mgr5/sbin/mgrctl -m ispmgr sslcert | grep '\.online'"
```

- [ ] **Step 3: Configure ISPmanager-safe `/etc/nginx/vhosts-resources/<domain>/*.conf` proxy, gate, internal MP3, and `chat` CSP rules**

1. Create `/etc/nginx/vhosts-resources/le-francais.online/proxy-and-gate.conf` on `<firstvds-ip>` (note: remove the empty stub `location / {}` inside `/etc/nginx/vhosts/www-root/le-francais.online.conf` `:443` block if ISPmanager generated one, so this resource file owns `location /` cleanly):
```nginx
if ($scheme = https) {
    set $redirect_apex "${host}";
}
if ($redirect_apex = "le-francais.online") {
    return 301 https://www.le-francais.online$request_uri;
}

# Unauthenticated public & server-to-server endpoints (must never collide with Stage A Basic Auth)
location = /ads.txt {
    auth_basic off;
    proxy_pass https://hidden-refuge-27954.onrender.com;
    proxy_set_header Host hidden-refuge-27954.onrender.com;
    proxy_ssl_server_name on;
    proxy_ssl_name hidden-refuge-27954.onrender.com;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}

location = /robots.txt {
    auth_basic off;
    proxy_pass https://hidden-refuge-27954.onrender.com;
    proxy_set_header Host hidden-refuge-27954.onrender.com;
    proxy_ssl_server_name on;
    proxy_ssl_name hidden-refuge-27954.onrender.com;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}

location = /api/listen/ {
    auth_basic off;
    proxy_pass https://hidden-refuge-27954.onrender.com;
    proxy_set_header Host hidden-refuge-27954.onrender.com;
    proxy_ssl_server_name on;
    proxy_ssl_name hidden-refuge-27954.onrender.com;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}

location ^~ /api/auth/ {
    auth_basic off;
    proxy_pass https://hidden-refuge-27954.onrender.com;
    proxy_set_header Host hidden-refuge-27954.onrender.com;
    proxy_ssl_server_name on;
    proxy_ssl_name hidden-refuge-27954.onrender.com;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}

location ^~ /dictionary/api/ {
    auth_basic off;
    proxy_pass https://hidden-refuge-27954.onrender.com;
    proxy_set_header Host hidden-refuge-27954.onrender.com;
    proxy_ssl_server_name on;
    proxy_ssl_name hidden-refuge-27954.onrender.com;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}

location ^~ /dictionary/verbs/ {
    auth_basic off;
    proxy_pass https://hidden-refuge-27954.onrender.com;
    proxy_set_header Host hidden-refuge-27954.onrender.com;
    proxy_ssl_server_name on;
    proxy_ssl_name hidden-refuge-27954.onrender.com;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}

location / {
    auth_basic $online_auth_realm;
    auth_basic_user_file /etc/nginx/online_qa.htpasswd;

    limit_req zone=ddos_limit burst=150 nodelay;
    limit_req_status 429;

    proxy_pass https://hidden-refuge-27954.onrender.com/;
    proxy_set_header Host hidden-refuge-27954.onrender.com;
    proxy_ssl_server_name on;
    proxy_ssl_name hidden-refuge-27954.onrender.com;
    proxy_ssl_protocols TLSv1.2 TLSv1.3;
    proxy_ssl_ciphers HIGH:!aNULL:!MD5;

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
    add_header X-Proxy-Cache $upstream_cache_status;

    proxy_buffer_size 128k;
    proxy_buffers 4 256k;
    proxy_busy_buffers_size 256k;
}
```

2. Create `/etc/nginx/vhosts-resources/courses.le-francais.online/proxy-and-gate.conf` on `<firstvds-ip>`:
```nginx
# Exempt RS256 Bearer API endpoints called server-to-server by www.le-francais.online
location ^~ /flashcards/ {
    auth_basic off;
    proxy_pass https://courses-le-francais.onrender.com;
    proxy_set_header Host courses-le-francais.onrender.com;
    proxy_ssl_server_name on;
    proxy_ssl_name courses-le-francais.onrender.com;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}

location / {
    auth_basic $online_auth_realm;
    auth_basic_user_file /etc/nginx/online_qa.htpasswd;

    limit_req zone=ddos_limit burst=150 nodelay;
    limit_req_status 429;

    proxy_pass https://courses-le-francais.onrender.com;
    proxy_set_header Host courses-le-francais.onrender.com;
    proxy_ssl_server_name on;
    proxy_ssl_name courses-le-francais.onrender.com;
    proxy_ssl_protocols TLSv1.2 TLSv1.3;
    proxy_ssl_ciphers HIGH:!aNULL:!MD5;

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
    add_header X-Proxy-Cache $upstream_cache_status;

    proxy_buffer_size 128k;
    proxy_buffers 4 256k;
    proxy_busy_buffers_size 256k;
}
```

3. On `files.le-francais.online`, add `/etc/nginx/vhosts-resources/files.le-francais.online/cors-and-internal.conf` (and ensure `location ~* ^/.*french-\d+\.mp3$ { internal; }` + `<FilesMatch "french\-[0-9]{1,3}\.mp3"> Deny from all </FilesMatch>` in Apache match `files.le-francais.ru`):
```nginx
add_header 'Access-Control-Allow-Origin' $files_online_cors_origin always;
add_header 'Vary' 'Origin' always;

location ~* ^/.*french-\d+\.mp3$ {
    internal;
}
```

4. Update `/etc/nginx/vhosts/www-root/chat.le-francais.online.conf` CSP header to include `files.le-francais.online`:
```nginx
add_header Content-Security-Policy "default-src 'self' 'unsafe-inline'; img-src 'self' files.le-francais.ru files.le-francais.online secure.gravatar.com; style-src 'self' 'unsafe-inline'";
```

- [ ] **Step 4: Make `/var/www/www-root/data/www/files.le-francais.ru/listen_v2.php` host-aware**

Back up `listen_v2.php` (`cp -a listen_v2.php listen_v2.php.bak.20261204`) and replace line 32 (`$url = 'https://www.le-francais.ru/api/listen/';`) with:
```php
$is_online = stripos($_SERVER['HTTP_HOST'] ?? '', 'files.le-francais.online') === 0;
$url = $is_online
    ? 'https://www.le-francais.online/api/listen/'
    : 'https://www.le-francais.ru/api/listen/';
```

- [ ] **Step 5: Validate Nginx + Apache configs, reload, and verify Stage A gate & exemptions**

Run in PowerShell:
```powershell
ssh <ssh-user>@<firstvds-ip> "nginx -t && apache2ctl -t && systemctl reload apache2 && systemctl reload nginx"
ssh <ssh-user>@<firstvds-ip> "echo '--- HTML Stage A (expect 401) ---'; curl -s -o /dev/null -w '%{http_code}\n' https://www.le-francais.online/; echo '--- ads.txt (expect 200) ---'; curl -s -o /dev/null -w '%{http_code}\n' https://www.le-francais.online/ads.txt; echo '--- robots.txt (expect 200) ---'; curl -s -o /dev/null -w '%{http_code}\n' https://www.le-francais.online/robots.txt; echo '--- apex 301 (expect 301) ---'; curl -s -o /dev/null -w '%{http_code}\n' https://le-francais.online/; echo '--- chat http 301 (expect 301) ---'; curl -s -o /dev/null -w '%{http_code}\n' http://chat.le-francais.online/; echo '--- direct french-1.mp3 blocked (expect 404/403) ---'; curl -s -o /dev/null -w '%{http_code}\n' https://files.le-francais.online/lecons/french-1.mp3"
```
Expected: `401`, `200`, `200`, `301`, `301`, `404` (internal location blocks direct MP3 access).

---

### Task 8: Deploy Render Services, Run Full Stage A QA, and Flip to Stage B for AdSense & RSYa Moderation

**Files / Systems:**
- Render web services: `srv-cg4vrp7dvk4n2c1ivpig` (`hidden-refuge-27954`, branch `render`) and `srv-cu2j245ds78s73dtts20` (`courses-le-francais`, branch `master`) via `render:trigger_deploy` / `render:get_deploy` MCP tools
- Optional `home\templates\ads.txt` update if AdFinity `2789` provides new seller lines
- FirstVDS `/etc/nginx/conf.d/online-gate-map.conf` (`"qa"` → `"moderation"`)

**Interfaces:**
- Consumes: Merged code from Tasks 1–5 and live DNS/Nginx/Caddy from Tasks 6–7.
- Produces: Verified `.le-francais.online` mirror in Stage B moderation mode ready for Google AdSense and Yandex RSYa review, with `.le-francais.ru` unaffected.

- [ ] **Step 1: Confirm `ads.txt` lines for AdFinity `2789`, merge PRs (`render` & `master`), and trigger Render deploys**

1. Check the AdFinity dashboard for site ID `2789` (`le-francais.online`); if any seller lines differ from `C:\Users\anton\PycharmProjects\le-francais\home\templates\ads.txt`, append them before deploying.
2. Once PRs are merged into `render` (`le-francais`, where `autoDeploy` is `no`) and `master` (`courses-le-francais`, where `autoDeploy` is `yes`), trigger `srv-cg4vrp7dvk4n2c1ivpig` via `render:trigger_deploy` and monitor both `srv-cg4vrp7dvk4n2c1ivpig` and `srv-cu2j245ds78s73dtts20` via `render:list_deploys` / `render:get_deploy` until status is `live`.

- [ ] **Step 2: Execute Stage A end-to-end QA smoke tests (using `qa:<QA_PASS>` Basic Auth)**

Run in PowerShell (substituting `$QA_CREDS = "qa:<QA_PASS>"`):
```powershell
# 1. Verify canonical, AdFinity 2789, and absence of .ru content URLs on www.le-francais.online
ssh <ssh-user>@<firstvds-ip> "curl -su '$QA_CREDS' 'https://www.le-francais.online/conjugaison/avoir/?test_gpt_disabled=1' | grep -E 'rel=\"canonical\"|adfinity|files\.le-francais'"

# 2. Verify robots.txt and sitemap.xml emit https://www.le-francais.online
ssh <ssh-user>@<firstvds-ip> "curl -s https://www.le-francais.online/robots.txt; curl -su '$QA_CREDS' https://www.le-francais.online/sitemap.xml"

# 3. Verify Set-Cookie domain on .online vs .ru (regression check on live .ru!)
ssh <ssh-user>@<firstvds-ip> "curl -sI -u '$QA_CREDS' https://www.le-francais.online/accounts/login/ | grep -i set-cookie; curl -sI https://www.le-francais.ru/accounts/login/ | grep -i set-cookie"

# 4. Verify >50 KB payload transfer size & HTTP 200 across subdomains
ssh <ssh-user>@<firstvds-ip> "curl -su '$QA_CREDS' -o /dev/null -w 'www bytes=%{size_download} code=%{http_code}\n' https://www.le-francais.online/conjugaison/etre/"
```
Expected:
- `canonical` is `https://www.le-francais.online/conjugaison/avoir/`, AdFinity tag is `https://cdn.adfinity.pro/code/2789/adfinity.js`, Polly MP3 URLs point to `https://files.le-francais.online/...`.
- `Set-Cookie` uses `Domain=.le-francais.online` on `.online` and `Domain=.le-francais.ru` on `.ru`.
- Also test in browser:
  1. Download a >50 KB verb/lesson page on `www.le-francais.online` from a Russian residential & mobile ISP (confirming zero 16 KB freeze).
  2. Play lesson audio via `files.le-francais.online/listen_v2.php` and HLS/DASH course video via `video.le-francais.online`.
  3. Sign in via **Google OAuth** on `www.le-francais.online`, navigate to `courses.le-francais.online` (confirm automatic SSO login + standalone word-manager iframe), and click **Logout** (confirm both `.le-francais.online` sessions clear).

- [ ] **Step 3: Flip `online-gate-map.conf` from `"qa"` to `"moderation"` (Stage B) and verify bot vs. browser access**

On `<ssh-user>@<firstvds-ip>`, edit `/etc/nginx/conf.d/online-gate-map.conf`:
```nginx
map $host $online_gate_stage {
    default "moderation";
}
```
Reload and verify Stage B rules:
```powershell
ssh <ssh-user>@<firstvds-ip> "nginx -t && systemctl reload nginx && echo '--- Chrome UA (expect 200) ---' && curl -s -o /dev/null -w '%{http_code}\n' -A 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0' https://www.le-francais.online/ && echo '--- Mediapartners-Google (expect 200) ---' && curl -s -o /dev/null -w '%{http_code}\n' -A 'Mediapartners-Google' https://www.le-francais.online/ && echo '--- YandexPartner (expect 200) ---' && curl -s -o /dev/null -w '%{http_code}\n' -A 'Mozilla/5.0 (compatible; YandexPartner/3.0)' https://www.le-francais.online/ && echo '--- Googlebot Search Indexer (expect 401) ---' && curl -s -o /dev/null -w '%{http_code}\n' -A 'Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)' https://www.le-francais.online/ && echo '--- YandexBot Search Indexer (expect 401) ---' && curl -s -o /dev/null -w '%{http_code}\n' -A 'Mozilla/5.0 (compatible; YandexBot/3.0; +http://yandex.com/bots)' https://www.le-francais.online/"
```
Expected: `200`, `200`, `200`, `401`, `401`.

- [ ] **Step 4: Submit `le-francais.online` to Google AdSense and Yandex RSYa**

1. **Google AdSense:** Sites → **Add site** → `le-francais.online` → verify `ads.txt` status shows **Authorized** and submit for review.
2. **Yandex RSYa (Рекламная сеть Яндекса):** Sites → **Add site** → `www.le-francais.online` → submit for moderation (live RSYa human moderators and `YandexPartner` receive `200 OK` under Stage B while `Googlebot` / `YandexBot` search indexers remain blocked with `401` until Day X).
