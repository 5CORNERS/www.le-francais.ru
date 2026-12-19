# Session Bloat Elimination & Render Health Check Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Eliminate ~98% of anonymous database session bloat in `user_sessions_session` (currently 2,848,773 rows / 3,602 MB in production PostgreSQL 15), add a host-agnostic session-free `/healthz/` endpoint for Render health probes, and replace unbatched `clearsessions` and broken `ads_clean_sessions` with a memory-safe batched cleanup command.

**Architecture:** Place `HealthCheckMiddleware` at index `0` of `MIDDLEWARE` so `GET`/`HEAD` `/healthz` and `/healthz/` return `200 OK` without touching `ALLOWED_HOSTS`, `SECURE_SSL_REDIRECT`, `EnforceCustomDomainMiddleware`, or sessions. Replace eager DB session creation (`SESSION_SAVE_EVERY_REQUEST = False`) with `CustomSessionStoreMixin` (ephemeral `geoip`/`request_ips` outside `_session_cache`, lazy `load()` without upstream `self.create()` on expired cookies, `ensure_loaded_if_cookie()`, clean `clear()`/`flush()` state resets, and tiered 48h/31d TTL with one-time promotion for returning `ads_cappings` browsers plus 15-minute sliding refresh for authenticated users). Move passive anonymous `GET` ad-targeting flags (`was_on_conjugations`, `was_on_pages`) to compact client cookies (`le_francais/session_flags.py`) folded into the DB session on save, and rewrite `ads_clean_sessions` for batched PK deletes + keyset-streamed anonymous pruning using `psycopg2.extras.execute_values` so `last_activity` (`auto_now=True`) is never bumped.

**Tech Stack:**
- Local dev & tests: Windows PowerShell `5.1`, Python `3.7.16` via Micromamba (`$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"; tools\bin\micromamba.exe run -p tools\env python ...`), local PostgreSQL `16` on port `5433`.
- Production runtime: Python `3.9.25-slim-bookworm` on Render (`srv-cg4vrp7dvk4n2c1ivpig`), Django `1.11.29`, Wagtail `2.1`, `django-user-sessions==1.5.3`, `psycopg2==2.8.6`, Render PostgreSQL `15` (`dpg-cg5l6cvdvk4pls5mu300-a`).

**Spec:** `C:\Users\anton\PycharmProjects\le-francais\docs\superpowers\specs\2026-12-19-session-bloat-and-healthcheck-design.md`

## Global Constraints

- **Python `3.7.16` Compatibility (`AGENTS.md` §5.1):** All new and modified Python files MUST use strictly Python `3.7`-compatible syntax (no `:=`, no `match/case`, no positional-only `/`, no PEP 585 built-in generic annotations such as `list[str]`) and run exclusively via Micromamba:
  `$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"; tools\bin\micromamba.exe run -p tools\env python ...`
- **Local PostgreSQL `5433` Handling:** Never pipe `tools\pgsql\bin\pg_ctl.exe ... start` to `Out-Null` on Windows PowerShell (it holds the stdout pipe open). Run `tools\pgsql\bin\pg_ctl.exe -D tools\data -l tools\postgres.log -o "-p 5433" -w start` directly, and stop cleanly via `tools\pgsql\bin\pg_ctl.exe -D tools\data -m fast stop` when finished.
- **Django `1.11.29` `set_cookie` Signature:** `HttpResponse.set_cookie()` does NOT accept `samesite=`. Python `set_cookie()` calls MUST omit `samesite`; client-side JS `document.cookie` sets `SameSite=Lax` directly.
- **Settings Invariants:** `SESSION_SAVE_EVERY_REQUEST = False`, `CSRF_USE_SESSIONS = False`, `HealthCheckMiddleware` at `MIDDLEWARE[0]`. Do NOT modify `render.yaml` or upgrade Django / `django-user-sessions`.
- **Line Endings & Git Rules (`AGENTS.md` §5.5):** All Python, HTML, and Markdown files MUST be UTF-8 (no BOM) with `CRLF` (`\r\n`). Linux container shell script `bin\cull_logs.sh` MUST retain Unix `LF` (`\n`, zero `\r`). Never stage, commit, or push changes without explicit user instruction.
- **Subagent Model Constraint:** Pass `Model: "inherit"` whenever invoking subagents.

## Review Focus

1. **Unevaluated `SimpleLazyObject` (`request.user`) leaving `_loaded_from_db == False` when `GeoIpSessionMiddleware` or `session_flags` runs:** Returning browsers with a valid `sessionid` cookie must load the DB session via `ensure_loaded_if_cookie()` before checking `_loaded_from_db`, reusing cached `geoip` without a redundant MaxMind lookup while cookie-less requests perform `0` DB queries. *(Pinned by `test_returning_cookie_reuses_cached_geoip_before_request_user_is_evaluated` in Task 3.)*
2. **`django.contrib.auth.logout()` (`session.flush()`) re-inserting an `_ephemeral`-only 48h row or leaking 31-day authenticated state onto post-logout flash messages:** Silent `logout()` must delete the `sessionid` cookie and insert `0` DB rows; `logout()` followed by a flash message must save a **48-hour anonymous** session with `user_id=None`. *(Pinned by `test_logout_without_message_deletes_cookie_and_inserts_zero_rows` and `test_logout_with_flash_message_creates_48h_anonymous_session` in Task 3.)*
3. **Multi-page visitor stuck on 48h probation after first-page ad AJAX:** When a returning browser (`_loaded_from_db == True`) with non-empty `ads_cappings` and `< 25d` remaining TTL makes a passive `GET` (`session.modified == False`), `process_response` must promote both Postgres `expire_date` and `Set-Cookie` `Max-Age` to **31 days** once, then stay read-only (`0` writes, no `Set-Cookie`) on subsequent passive `GET`s. *(Pinned by `test_anonymous_ad_capping_48h_probation_promotes_once_to_31d_on_passive_get` in Task 3.)*
4. **Same-request `lf_woc`/`lf_wop` visibility, cookie size bloat, and redundant `Max-Age=0` delete headers:** `ads` readers must see flags queued earlier in the same HTML `GET`, `lf_wop` must cap at 10 recent slugs (<450 bytes signed), and `fold_queued_flags_into_session()` must only emit `delete_cookie` for cookie names actually present in `request.COOKIES`. *(Pinned by `test_same_request_visibility_ten_slug_cap_and_no_redundant_delete_cookies` in Task 2.)*
5. **`ads_clean_sessions` bumping `last_activity` (`auto_now=True`), crashing on empty `to_update`, or CRLF breaking `bin/cull_logs.sh`:** Phase 2 must guard `execute_values` with `if to_update:`, preserve `last_activity` verbatim on pruned retained rows, and `bin/cull_logs.sh` must use strict Unix `LF` (`\n`, zero `\r`). *(Pinned by `test_ads_clean_sessions_batches_preserves_last_activity_and_handles_empty_updates` and `test_cull_logs_sh_uses_lf_line_endings_and_invokes_ads_clean_sessions` in Task 4.)*

---

### Task 1: Top-of-Stack `HealthCheckMiddleware` & Session/CSRF Settings Baseline

**Files:**
- Create: `C:\Users\anton\PycharmProjects\le-francais\home\test_session_lifecycle.py`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\le_francais\middleware.py:1-35`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\le_francais\settings\base.py:125-180`

**Interfaces:**
- Consumes: `django.http.HttpResponse`.
- Produces:
  - `le_francais.middleware.HealthCheckMiddleware(get_response)` intercepting `GET`/`HEAD` on `/healthz` and `/healthz/` without calling `request.get_host()`.
  - `le_francais.settings.base.MIDDLEWARE[0] == 'le_francais.middleware.HealthCheckMiddleware'`.
  - `le_francais.settings.base.SESSION_SAVE_EVERY_REQUEST = False` and `le_francais.settings.base.CSRF_USE_SESSIONS = False`.

- [ ] **Step 1: Ensure local PostgreSQL `5433` is running for Django test execution**

Run in PowerShell:

```powershell
tools\pgsql\bin\pg_isready.exe -h 127.0.0.1 -p 5433
if ($LASTEXITCODE -ne 0) {
    tools\pgsql\bin\pg_ctl.exe -D tools\data -l tools\postgres.log -o "-p 5433" -w start
}
```

Expected: `127.0.0.1:5433 - accepting connections` (or `server started`).

- [ ] **Step 2: Create `C:\Users\anton\PycharmProjects\le-francais\home\test_session_lifecycle.py` with failing tests for `HealthCheckMiddleware` and settings**

Write `C:\Users\anton\PycharmProjects\le-francais\home\test_session_lifecycle.py` using `write_file`:

```python
# -*- coding: utf-8 -*-
from __future__ import unicode_literals

from django.conf import settings
from django.http import HttpResponse
from django.test import Client, RequestFactory, TestCase, override_settings
from user_sessions.models import Session


class HealthCheckAndSettingsTests(TestCase):
    def setUp(self):
        self.rf = RequestFactory()

    def test_session_and_csrf_settings_baseline(self):
        self.assertEqual(
            settings.MIDDLEWARE[0],
            'le_francais.middleware.HealthCheckMiddleware',
        )
        self.assertFalse(settings.SESSION_SAVE_EVERY_REQUEST)
        self.assertFalse(getattr(settings, 'CSRF_USE_SESSIONS', False))

    @override_settings(
        ALLOWED_HOSTS=['www.le-francais.online'],
        SECURE_SSL_REDIRECT=True,
    )
    def test_healthz_bypasses_ssl_redirect_disallowed_host_and_sessions(self):
        from le_francais.middleware import HealthCheckMiddleware

        called = []

        def inner(_request):
            called.append(True)
            return HttpResponse('inner', status=200)

        mw = HealthCheckMiddleware(inner)
        for path in ('/healthz', '/healthz/'):
            req_get = self.rf.get(path, HTTP_HOST='10.20.30.40:10000')
            with self.assertNumQueries(0):
                resp_get = mw(req_get)
            self.assertEqual(resp_get.status_code, 200)
            self.assertEqual(resp_get.content, b'ok')
            self.assertEqual(resp_get['Cache-Control'], 'no-store')
            self.assertTrue(resp_get['Content-Type'].startswith('text/plain'))
            self.assertFalse(resp_get.cookies)

            req_head = self.rf.head(path, HTTP_HOST='hidden-refuge-27954.onrender.com')
            with self.assertNumQueries(0):
                resp_head = mw(req_head)
            self.assertEqual(resp_head.status_code, 200)
            self.assertEqual(resp_head.content, b'')
            self.assertEqual(resp_head['Cache-Control'], 'no-store')

        self.assertEqual(called, [])
        self.assertEqual(Session.objects.count(), 0)

        # POST /healthz/ is not intercepted
        req_post = self.rf.post('/healthz/', HTTP_HOST='www.le-francais.online')
        resp_post = mw(req_post)
        self.assertEqual(resp_post.content, b'inner')
        self.assertEqual(called, [True])

    @override_settings(
        ALLOWED_HOSTS=['www.le-francais.online'],
        SECURE_SSL_REDIRECT=True,
        STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage',
    )
    def test_healthz_end_to_end_through_full_middleware_stack(self):
        client = Client()
        with self.assertNumQueries(0):
            resp = client.get('/healthz/', HTTP_HOST='10.20.30.40:10000')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.content, b'ok')
        self.assertEqual(resp['Cache-Control'], 'no-store')
        self.assertNotIn(settings.SESSION_COOKIE_NAME, resp.cookies)
        self.assertEqual(Session.objects.count(), 0)
```

- [ ] **Step 3: Run test to verify it fails**

Run in PowerShell:

```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
tools\bin\micromamba.exe run -p tools\env python manage.py test home.test_session_lifecycle.HealthCheckAndSettingsTests -v 2
```

Expected: FAIL (`ImportError: cannot import name 'HealthCheckMiddleware'`, `MIDDLEWARE[0]` mismatch, `SESSION_SAVE_EVERY_REQUEST` is `True`).

- [ ] **Step 4: Implement `HealthCheckMiddleware` in `le_francais\middleware.py` and update `le_francais\settings\base.py`**

In `C:\Users\anton\PycharmProjects\le-francais\le_francais\middleware.py`:
1. Update the `django.http` import to include `HttpResponse`:
   ```python
   from django.http import HttpResponse, HttpResponsePermanentRedirect
   ```
2. Add `HealthCheckMiddleware` right after `MiddlewareMixin`:
   ```python
   class HealthCheckMiddleware(object):
       HEALTHZ_PATHS = ('/healthz', '/healthz/')

       def __init__(self, get_response):
           self.get_response = get_response

       def __call__(self, request):
           if request.method in ('GET', 'HEAD') and request.path_info in self.HEALTHZ_PATHS:
               body = b'' if request.method == 'HEAD' else b'ok'
               response = HttpResponse(
                   body,
                   content_type='text/plain; charset=utf-8',
                   status=200,
               )
               response['Cache-Control'] = 'no-store'
               return response
           return self.get_response(request)
   ```

In `C:\Users\anton\PycharmProjects\le-francais\le_francais\settings\base.py`:
1. Insert `'le_francais.middleware.HealthCheckMiddleware',` as the first entry of `MIDDLEWARE` (before `'django.middleware.gzip.GZipMiddleware'`).
2. Update session settings block:
   ```python
   SESSION_ENGINE = 'user_sessions.backends.db'
   SESSION_SAVE_EVERY_REQUEST = False
   SESSION_COOKIE_AGE = 2678400
   SESSION_COOKIE_DOMAIN = '.le-francais.ru'
   CSRF_USE_SESSIONS = False
   CSRF_TRUSTED_ORIGINS = ['.le-francais.ru', '.le-francais.online']
   ```

- [ ] **Step 5: Run Task 1 tests to verify they pass**

Run in PowerShell:

```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
tools\bin\micromamba.exe run -p tools\env python manage.py test home.test_session_lifecycle.HealthCheckAndSettingsTests -v 2
```

Expected: `Ran 3 tests ... OK`.

---

### Task 2: Passive `GET` Flag Cookies (`le_francais/session_flags.py`) & EU Cookie Notice (`base.html`)

**Files:**
- Create: `C:\Users\anton\PycharmProjects\le-francais\le_francais\session_flags.py`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\conjugation\views.py:280-286`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\models.py:82-98`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\ads\views.py:235-245`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\ads\templatetags\ads.py:83-94`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\templates\base.html:258-272`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\test_session_lifecycle.py`

**Interfaces:**
- Consumes: `django.core.signing`, `django.utils.timezone`, `dateutil.parser.isoparse`.
- Produces (in `le_francais/session_flags.py`, consumed by Tasks 2 & 3):
  - `COOKIE_WAS_ON_CONJUGATIONS = 'lf_woc'`
  - `COOKIE_WAS_ON_PAGES = 'lf_wop'`
  - `PASSIVE_FLAG_COOKIE_AGE = 2678400`
  - `MAX_COOKIE_VISITED_PAGES = 10`
  - `is_auth_session(request, session) -> bool`
  - `ensure_session_loaded_if_cookie(session) -> None`
  - `mark_was_on_conjugations(request) -> None`
  - `mark_was_on_page(request, page_slug) -> None`
  - `get_was_on_conjugations(request) -> bool`
  - `get_was_on_pages(request) -> dict`
  - `fold_queued_flags_into_session(request) -> None`

- [ ] **Step 1: Add failing tests (`PassiveSessionFlagsAndCookieBannerTests`) to `home\test_session_lifecycle.py`**

Append to `C:\Users\anton\PycharmProjects\le-francais\home\test_session_lifecycle.py`:

```python
from django.contrib.auth.models import AnonymousUser
from django.template.loader import render_to_string


class PassiveSessionFlagsAndCookieBannerTests(TestCase):
    def setUp(self):
        self.rf = RequestFactory()

    def _make_anon_request(self, path='/', cookies=None):
        req = self.rf.get(path)
        req.user = AnonymousUser()
        if cookies:
            for k, v in cookies.items():
                req.COOKIES[k] = v

        class DummySession(dict):
            session_key = None
            _session_key = None
            _loaded_from_db = False
            modified = False
            user_id = None

        req.session = DummySession()
        return req

    def test_same_request_visibility_ten_slug_cap_and_no_redundant_delete_cookies(self):
        from le_francais.session_flags import (
            COOKIE_WAS_ON_CONJUGATIONS,
            COOKIE_WAS_ON_PAGES,
            fold_queued_flags_into_session,
            get_was_on_conjugations,
            get_was_on_pages,
            mark_was_on_conjugations,
            mark_was_on_page,
        )

        req = self._make_anon_request('/conjugaison/aller/')
        mark_was_on_conjugations(req)
        self.assertFalse(req.session.modified)
        self.assertTrue(get_was_on_conjugations(req))
        self.assertIn(COOKIE_WAS_ON_CONJUGATIONS, req._queued_cookies)

        # Queue 12 distinct page slugs; cookie must cap at 10 most recent and stay < 450 bytes
        for idx in range(12):
            mark_was_on_page(req, 'lesson-page-slug-%02d' % idx)
        self.assertFalse(req.session.modified)
        signed_val, _max_age = req._queued_cookies[COOKIE_WAS_ON_PAGES]
        self.assertLess(len(signed_val), 450)

        pages = get_was_on_pages(req)
        self.assertEqual(len(pages), 10)
        self.assertNotIn('lesson-page-slug-00', pages)
        self.assertNotIn('lesson-page-slug-01', pages)
        self.assertIn('lesson-page-slug-11', pages)
        self.assertEqual(pages['lesson-page-slug-11']['count'], 1)

        # Folding when lf_woc / lf_wop were NOT in request.COOKIES must NOT emit delete_cookie headers
        fold_queued_flags_into_session(req)
        self.assertTrue(req.session.get('was_on_conjugations'))
        self.assertEqual(len(req.session.get('was_on_pages', {})), 10)
        self.assertEqual(req._queued_cookies, {})
        self.assertEqual(getattr(req, '_deleted_cookies', set()), set())

        # Folding when lf_woc / lf_wop WERE in request.COOKIES MUST queue delete_cookie for them
        req2 = self._make_anon_request(
            '/YWR2ZXJ0aXNlbWVudA/get-html/',
            cookies={
                COOKIE_WAS_ON_CONJUGATIONS: '1',
                COOKIE_WAS_ON_PAGES: signed_val,
            },
        )
        fold_queued_flags_into_session(req2)
        self.assertTrue(req2.session.get('was_on_conjugations'))
        self.assertIn('lesson-page-slug-11', req2.session.get('was_on_pages', {}))
        self.assertEqual(
            req2._deleted_cookies,
            {COOKIE_WAS_ON_CONJUGATIONS, COOKIE_WAS_ON_PAGES},
        )

        # Same-request repeat visit must supersede request.COOKIES['lf_wop'] (no double-counting, evicted slugs stay evicted)
        req_repeat = self._make_anon_request(
            '/lesson-page-slug-11/',
            cookies={COOKIE_WAS_ON_PAGES: signed_val},
        )
        mark_was_on_page(req_repeat, 'lesson-page-slug-11')
        self.assertEqual(get_was_on_pages(req_repeat)['lesson-page-slug-11']['count'], 2)
        self.assertEqual(get_was_on_pages(req_repeat)['lesson-page-slug-11']['count'], 2)
        mark_was_on_page(req_repeat, 'lesson-page-slug-99')
        pages_after = get_was_on_pages(req_repeat)
        self.assertEqual(len(pages_after), 10)
        self.assertIn('lesson-page-slug-99', pages_after)
        self.assertNotIn('lesson-page-slug-02', pages_after)

    def test_corrupt_lf_wop_cookie_degrades_gracefully(self):
        from le_francais.session_flags import COOKIE_WAS_ON_PAGES, get_was_on_pages

        req = self._make_anon_request('/', cookies={COOKIE_WAS_ON_PAGES: 'tampered:bad-signature'})
        self.assertEqual(get_was_on_pages(req), {})

    def test_base_html_cookie_notice_checks_cookie_and_sets_site_wide_scope(self):
        with open('home/templates/base.html', 'r', encoding='utf-8') as f:
            tpl = f.read()
        self.assertIn('not request.COOKIES.lf_cookie_notice', tpl)
        self.assertIn(
            "document.cookie = 'lf_cookie_notice=1; path=/; max-age=2678400; SameSite=Lax';",
            tpl,
        )
```

- [ ] **Step 2: Run Task 2 tests to verify they fail**

Run in PowerShell:

```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
tools\bin\micromamba.exe run -p tools\env python manage.py test home.test_session_lifecycle.PassiveSessionFlagsAndCookieBannerTests -v 2
```

Expected: FAIL (`ModuleNotFoundError: No module named 'le_francais.session_flags'` and `base.html` assertion failure).

- [ ] **Step 3: Create `C:\Users\anton\PycharmProjects\le-francais\le_francais\session_flags.py`**

Write `C:\Users\anton\PycharmProjects\le-francais\le_francais\session_flags.py` using `write_file`:

```python
# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import datetime
import time

from dateutil.parser import isoparse
from django.core import signing
from django.utils import timezone

COOKIE_WAS_ON_CONJUGATIONS = 'lf_woc'
COOKIE_WAS_ON_PAGES = 'lf_wop'
WOP_COOKIE_SALT = 'lf_wop'
PASSIVE_FLAG_COOKIE_AGE = 2678400
MAX_COOKIE_VISITED_PAGES = 10


def ensure_session_loaded_if_cookie(session):
    if session is None:
        return
    loader = getattr(session, 'ensure_loaded_if_cookie', None)
    if callable(loader):
        loader()
    elif getattr(session, '_session_key', None) is not None and not hasattr(session, '_session_cache'):
        get_session = getattr(session, '_get_session', None)
        if callable(get_session):
            get_session()


def is_auth_session(request, session=None):
    if session is None:
        session = getattr(request, 'session', None)
    user = getattr(request, 'user', None)
    if user is not None and getattr(user, 'is_authenticated', False):
        return True
    if session is None:
        return False
    if getattr(session, 'user_id', None) is not None:
        return True
    cache = getattr(session, '_session_cache', None)
    if isinstance(cache, dict) and cache.get('_auth_user_id'):
        return True
    return False


def _get_queued_cookies(request):
    queued = getattr(request, '_queued_cookies', None)
    if queued is None:
        queued = {}
        request._queued_cookies = queued
    return queued


def _get_deleted_cookies(request):
    deleted = getattr(request, '_deleted_cookies', None)
    if deleted is None:
        deleted = set()
        request._deleted_cookies = deleted
    return deleted


def _epoch_to_iso(ts):
    if ts is None:
        return None
    return datetime.datetime.fromtimestamp(int(ts), tz=timezone.utc).isoformat()


def _iso_to_epoch(value):
    if not value:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    try:
        dt = isoparse(value)
    except Exception:
        return None
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt, timezone.utc)
    return int(dt.timestamp())


def _decode_wop_cookie(raw_value):
    if not raw_value:
        return {}
    try:
        compact = signing.loads(raw_value, salt=WOP_COOKIE_SALT)
    except signing.BadSignature:
        return {}
    if not isinstance(compact, dict):
        return {}
    expanded = {}
    for slug, entry in compact.items():
        if not isinstance(slug, str) or not isinstance(entry, (list, tuple)) or len(entry) != 3:
            continue
        first_ts, last_ts, count = entry
        if first_ts is None:
            continue
        try:
            count_int = int(count)
        except (TypeError, ValueError):
            count_int = 1
        expanded[slug] = {
            'first_time': _epoch_to_iso(first_ts),
            'last_time': _epoch_to_iso(last_ts),
            'count': count_int,
        }
    return expanded


def _encode_wop_cookie(pages_dict):
    items = []
    for slug, data in pages_dict.items():
        if not isinstance(data, dict):
            continue
        first_ts = _iso_to_epoch(data.get('first_time'))
        last_ts = _iso_to_epoch(data.get('last_time'))
        if first_ts is None:
            first_ts = int(time.time())
        sort_ts = last_ts if last_ts is not None else first_ts
        try:
            count = int(data.get('count', 1))
        except (TypeError, ValueError):
            count = 1
        items.append((sort_ts, slug, [first_ts, last_ts, count]))
    items.sort(key=lambda item: (item[0], item[1]), reverse=True)
    compact = {}
    for _sort_ts, slug, entry in items[:MAX_COOKIE_VISITED_PAGES]:
        compact[slug] = entry
    return signing.dumps(compact, salt=WOP_COOKIE_SALT, compress=True)


def _merge_pages_dicts(base_pages, incoming_pages):
    merged = {}
    for src in (base_pages, incoming_pages):
        if not isinstance(src, dict):
            continue
        for slug, data in src.items():
            if not isinstance(data, dict):
                continue
            if slug not in merged:
                merged[slug] = {
                    'first_time': data.get('first_time'),
                    'last_time': data.get('last_time'),
                    'count': int(data.get('count', 1) or 1),
                }
            else:
                cur = merged[slug]
                first_candidates = [t for t in (cur.get('first_time'), data.get('first_time')) if t]
                last_candidates = [t for t in (cur.get('last_time'), data.get('last_time')) if t]
                merged[slug] = {
                    'first_time': min(first_candidates) if first_candidates else None,
                    'last_time': max(last_candidates) if last_candidates else None,
                    'count': int(cur.get('count', 1) or 1) + int(data.get('count', 1) or 1),
                }
    return merged


def _session_backed(request):
    session = getattr(request, 'session', None)
    if session is None:
        return False
    ensure_session_loaded_if_cookie(session)
    return bool(is_auth_session(request, session) or getattr(session, '_loaded_from_db', False))


def mark_was_on_conjugations(request):
    session = getattr(request, 'session', None)
    if _session_backed(request):
        if not session.get('was_on_conjugations', False):
            session['was_on_conjugations'] = True
        return
    queued = _get_queued_cookies(request)
    queued[COOKIE_WAS_ON_CONJUGATIONS] = ('1', PASSIVE_FLAG_COOKIE_AGE)
    _get_deleted_cookies(request).discard(COOKIE_WAS_ON_CONJUGATIONS)


def mark_was_on_page(request, page_slug):
    if not page_slug:
        return
    now_iso = timezone.now().isoformat()
    session = getattr(request, 'session', None)
    if _session_backed(request):
        was_on_pages = session.get('was_on_pages', {})
        if not isinstance(was_on_pages, dict):
            was_on_pages = {}
        else:
            was_on_pages = dict(was_on_pages)
        if page_slug not in was_on_pages or not isinstance(was_on_pages[page_slug], dict):
            was_on_pages[page_slug] = {
                'first_time': now_iso,
                'last_time': None,
                'count': 1,
            }
        else:
            entry = dict(was_on_pages[page_slug])
            entry['last_time'] = now_iso
            entry['count'] = int(entry.get('count', 1) or 1) + 1
            was_on_pages[page_slug] = entry
        session['was_on_pages'] = was_on_pages
        return

    pages = get_was_on_pages(request)
    if page_slug not in pages or not isinstance(pages[page_slug], dict):
        pages[page_slug] = {
            'first_time': now_iso,
            'last_time': None,
            'count': 1,
        }
    else:
        entry = dict(pages[page_slug])
        entry['last_time'] = now_iso
        entry['count'] = int(entry.get('count', 1) or 1) + 1
        pages[page_slug] = entry
    queued = _get_queued_cookies(request)
    queued[COOKIE_WAS_ON_PAGES] = (_encode_wop_cookie(pages), PASSIVE_FLAG_COOKIE_AGE)
    _get_deleted_cookies(request).discard(COOKIE_WAS_ON_PAGES)


def get_was_on_conjugations(request):
    session = getattr(request, 'session', None)
    if session is not None:
        ensure_session_loaded_if_cookie(session)
        if getattr(session, '_loaded_from_db', False) or getattr(session, 'modified', False):
            if session.get('was_on_conjugations', False):
                return True
    deleted = _get_deleted_cookies(request)
    if COOKIE_WAS_ON_CONJUGATIONS not in deleted:
        if request.COOKIES.get(COOKIE_WAS_ON_CONJUGATIONS) == '1':
            return True
    queued = getattr(request, '_queued_cookies', None) or {}
    if COOKIE_WAS_ON_CONJUGATIONS in queued and queued[COOKIE_WAS_ON_CONJUGATIONS][0] == '1':
        return True
    return False


def get_was_on_pages(request):
    merged = {}
    session = getattr(request, 'session', None)
    if session is not None:
        ensure_session_loaded_if_cookie(session)
        if getattr(session, '_loaded_from_db', False) or getattr(session, 'modified', False):
            sess_pages = session.get('was_on_pages', {})
            if isinstance(sess_pages, dict):
                merged = _merge_pages_dicts(merged, sess_pages)
    queued = getattr(request, '_queued_cookies', None) or {}
    if COOKIE_WAS_ON_PAGES in queued:
        merged = _merge_pages_dicts(merged, _decode_wop_cookie(queued[COOKIE_WAS_ON_PAGES][0]))
    else:
        deleted = _get_deleted_cookies(request)
        if COOKIE_WAS_ON_PAGES not in deleted:
            cookie_raw = request.COOKIES.get(COOKIE_WAS_ON_PAGES)
            if cookie_raw:
                merged = _merge_pages_dicts(merged, _decode_wop_cookie(cookie_raw))
    return merged


def fold_queued_flags_into_session(request):
    session = getattr(request, 'session', None)
    if session is None:
        return
    ensure_session_loaded_if_cookie(session)

    queued = getattr(request, '_queued_cookies', None)
    deleted = _get_deleted_cookies(request)

    has_woc_cookie = COOKIE_WAS_ON_CONJUGATIONS in request.COOKIES
    has_woc_queued = bool(queued and COOKIE_WAS_ON_CONJUGATIONS in queued)
    if has_woc_cookie or has_woc_queued:
        if get_was_on_conjugations(request) and not session.get('was_on_conjugations', False):
            session['was_on_conjugations'] = True
        if queued is not None:
            queued.pop(COOKIE_WAS_ON_CONJUGATIONS, None)
        if has_woc_cookie:
            deleted.add(COOKIE_WAS_ON_CONJUGATIONS)

    has_wop_cookie = COOKIE_WAS_ON_PAGES in request.COOKIES
    has_wop_queued = bool(queued and COOKIE_WAS_ON_PAGES in queued)
    if has_wop_cookie or has_wop_queued:
        merged_pages = get_was_on_pages(request)
        if merged_pages:
            session['was_on_pages'] = merged_pages
        if queued is not None:
            queued.pop(COOKIE_WAS_ON_PAGES, None)
        if has_wop_cookie:
            deleted.add(COOKIE_WAS_ON_PAGES)
```

- [ ] **Step 4: Wire `session_flags` into `conjugation\views.py`, `home\models.py`, `ads\views.py`, `ads\templatetags\ads.py`, and update `home\templates\base.html`**

1. **`conjugation\views.py` (lines 281–285):** Replace:
   ```python
		session = request.session
		was_on_conjugations = session.get('was_on_conjugations', False)
		if not was_on_conjugations:
			session['was_on_conjugations'] = True
   ```
   with:
   ```python
		from le_francais.session_flags import mark_was_on_conjugations
		mark_was_on_conjugations(request)
   ```
2. **`home\models.py` (lines 82–97):** Replace `save_visited_pages_history(request, page)`:
   ```python
   def save_visited_pages_history(request, page):
       if page.set_was_on_page_cookie:
           from le_francais.session_flags import mark_was_on_page
           mark_was_on_page(request, page.slug)
   ```
3. **`ads\views.py` (lines 236–238):** Replace:
   ```python
    session = request.session
    was_on_pages:dict = session.get('was_on_pages', {})
    was_on_conjugations = session.get('was_on_conjugations', False)
   ```
   with:
   ```python
    from le_francais.session_flags import get_was_on_conjugations, get_was_on_pages

    session = request.session
    was_on_pages:dict = get_was_on_pages(request)
    was_on_conjugations = get_was_on_conjugations(request)
   ```
4. **`ads\templatetags\ads.py` (lines 85–88):** Replace:
   ```python
    session = context['request'].session

    was_on_pages = session.get('was_on_pages', {})
    was_on_conjugations = session.get('was_on_conjugations', False)
   ```
   with:
   ```python
    from le_francais.session_flags import get_was_on_conjugations, get_was_on_pages

    session = context['request'].session
    was_on_pages = get_was_on_pages(context['request'])
    was_on_conjugations = get_was_on_conjugations(context['request'])
   ```
5. **`home\templates\base.html` (lines 260–269):** Replace:
   ```django
    {% if not country_code in 'RU,KZ,GE,UA,BY' and not request.session.session_key %}
        <script>
            $(document).ready(function () {
                let message = $('#cookiesMessage');
                message.slideDown(1000);
                $('#cookiesMessageOk').click(function (e) {
                    message.slideUp(1000);
                })
            })
        </script>
    {% endif %}
   ```
   with:
   ```django
    {% if not country_code in 'RU,KZ,GE,UA,BY' and not request.session.session_key and not request.COOKIES.lf_cookie_notice %}
        <script>
            $(document).ready(function () {
                document.cookie = 'lf_cookie_notice=1; path=/; max-age=2678400; SameSite=Lax';
                let message = $('#cookiesMessage');
                message.slideDown(1000);
                $('#cookiesMessageOk').click(function (e) {
                    document.cookie = 'lf_cookie_notice=1; path=/; max-age=2678400; SameSite=Lax';
                    message.slideUp(1000);
                })
            })
        </script>
    {% endif %}
   ```

- [ ] **Step 5: Run Task 2 tests to verify they pass**

Run in PowerShell:

```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
tools\bin\micromamba.exe run -p tools\env python manage.py test home.test_session_lifecycle -v 2
```

Expected: `Ran 6 tests ... OK`.

---

### Task 3: Lazy `CustomSessionStoreMixin`, Ephemeral `geoip`/`request_ips`, Tiered 48h/31d Middleware & Logout/Dead-Cookie Handling

**Files:**
- Modify: `C:\Users\anton\PycharmProjects\le-francais\le_francais\middleware.py:1-190`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\test_session_lifecycle.py`

**Interfaces:**
- Consumes: `le_francais.session_flags` (`fold_queued_flags_into_session`, `is_auth_session`, `ensure_session_loaded_if_cookie`).
- Produces (in `le_francais/middleware.py`):
  - `EPHEMERAL_KEYS = ('geoip', 'request_ips')`
  - `ANONYMOUS_SHORT_SESSION_AGE = 48 * 3600`
  - `AUTHENTICATED_REFRESH_INTERVAL = 15 * 60`
  - `PROMOTION_REMAINING_THRESHOLD = 25 * 86400`
  - `BOT_UA_RE`, `is_bot_request(request) -> bool`, `is_stateless_path(request) -> bool`
  - `CustomSessionStoreMixin` with `ensure_loaded_if_cookie()`, `load()`, `clear()`, `flush()`, `encode()`, `save()`, `get_expiry_age(**kwargs)`, `get_expiry_date(**kwargs)`, `get_expire_at_browser_close()`, and ephemeral key routing (leaving `self.accessed == False` on cookie-less requests so `Vary: Cookie` is not patched on pure `_ephemeral` `geoip`/`request_ips` access).
  - Updated `CustomSessionMiddleware.process_request` & `process_response` and `GeoIpSessionMiddleware.process_request`.

- [ ] **Step 1: Add failing tests (`LazySessionStoreAndTieredMiddlewareTests`) to `home\test_session_lifecycle.py`**

Append to `C:\Users\anton\PycharmProjects\le-francais\home\test_session_lifecycle.py`:

```python
import datetime
from unittest.mock import patch

from django.contrib.auth import get_user_model, login, logout
from django.utils import timezone
from django.utils.functional import SimpleLazyObject

from le_francais.middleware import (
    ANONYMOUS_SHORT_SESSION_AGE,
    CustomSessionMiddleware,
    GeoIpSessionMiddleware,
)

User = get_user_model()
CHROME_UA = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36'
)
CUBOT_UA = (
    'Mozilla/5.0 (Linux; Android 13; CUBOT P80) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36'
)


class LazySessionStoreAndTieredMiddlewareTests(TestCase):
    def setUp(self):
        self.rf = RequestFactory()
        self.session_mw = CustomSessionMiddleware()
        self.geoip_mw = GeoIpSessionMiddleware()
        self.user = User.objects.create_user(
            username='session_tester',
            email='session_tester@example.com',
            password='password123',
        )

    def _run_request(self, path='/', method='get', ua=CHROME_UA, ip='8.8.8.8',
                     cookies=None, user=None, host='www.le-francais.online',
                     view_fn=None, run_geoip=True, fake_city=None):
        factory_method = getattr(self.rf, method.lower())
        req = factory_method(
            path,
            HTTP_USER_AGENT=ua,
            REMOTE_ADDR=ip,
            HTTP_HOST=host,
        )
        if cookies:
            for k, v in cookies.items():
                req.COOKIES[k] = v
        self.session_mw.process_request(req)
        req.user = user if user is not None else AnonymousUser()
        city_payload = fake_city or {
            'country_code': 'FR',
            'country_name': 'France',
            'region': 'IDF',
            'city': 'Paris',
        }
        if run_geoip:
            with patch('le_francais.middleware.GeoIP2') as mock_geoip:
                mock_geoip.return_value.city.return_value = dict(city_payload)
                self.geoip_mw.process_request(req)
        resp = view_fn(req) if view_fn else HttpResponse('ok')
        resp = self.session_mw.process_response(req, resp)
        return req, resp

    def test_passive_anonymous_get_creates_zero_db_sessions_and_exposes_ephemeral_geoip(self):
        req, resp = self._run_request('/')
        self.assertEqual(Session.objects.count(), 0)
        self.assertNotIn(settings.SESSION_COOKIE_NAME, resp.cookies)
        self.assertEqual(req.session['geoip']['country_code'], 'FR')
        self.assertIn('request_ips', req.session)
        self.assertFalse(req.session.modified)
        self.assertFalse(req.session.accessed)
        self.assertNotIn('Cookie', resp.get('Vary', ''))

    def test_expired_cookie_deletes_sessionid_without_inserting_row(self):
        req, resp = self._run_request(
            '/',
            cookies={settings.SESSION_COOKIE_NAME: 'deadexpiredsessionkey1234567890'},
        )
        self.assertEqual(Session.objects.count(), 0)
        self.assertIn(settings.SESSION_COOKIE_NAME, resp.cookies)
        self.assertEqual(resp.cookies[settings.SESSION_COOKIE_NAME]['max-age'], 0)
        self.assertTrue(req.session.is_empty())

    def test_stateless_routes_and_bot_uas_never_create_anonymous_sessions_while_cubot_allowed(self):
        def mutate_view(req):
            req.session['probe'] = 'yes'
            return HttpResponse('ok')

        for path in ('/listen_request/', '/listen_request_check/', '/api/auth/session/abc/'):
            _req, resp = self._run_request(path=path, view_fn=mutate_view)
            self.assertNotIn(settings.SESSION_COOKIE_NAME, resp.cookies)
        self.assertEqual(Session.objects.count(), 0)

        for bot_ua in (
            '',
            '   ',
            'Mozilla/5.0 (compatible; SemrushBot/7~bl; +http://www.semrush.com/bot.html)',
            'Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; GPTBot/1.4)',
            'Mozilla/5.0+(compatible; UptimeRobot/2.0; http://www.uptimerobot.com/)',
            'Go-http-client/1.1',
            'python-requests/2.28.2',
        ):
            _req, resp = self._run_request(path='/', ua=bot_ua, view_fn=mutate_view)
            self.assertNotIn(settings.SESSION_COOKIE_NAME, resp.cookies)
        self.assertEqual(Session.objects.count(), 0)

        # Real consumer handset containing 'cubot' must NOT be blocked
        _req, resp = self._run_request(path='/', ua=CUBOT_UA, view_fn=mutate_view)
        self.assertIn(settings.SESSION_COOKIE_NAME, resp.cookies)
        self.assertEqual(Session.objects.count(), 1)

    def test_returning_cookie_reuses_cached_geoip_before_request_user_is_evaluated(self):
        def create_anon_session(req):
            req.session['ads_cappings'] = {
                'Promo': {'first_time': timezone.now().isoformat(), 'last_time': timezone.now().isoformat(), 'times': [timezone.now().isoformat()]}
            }
            return HttpResponse('ok')

        req1, resp1 = self._run_request('/ads/', view_fn=create_anon_session)
        skey = resp1.cookies[settings.SESSION_COOKIE_NAME].value
        self.assertTrue(skey)

        # Returning request with unevaluated SimpleLazyObject for request.user
        req2 = self.rf.get('/articles/', HTTP_USER_AGENT=CHROME_UA, REMOTE_ADDR='8.8.8.8')
        req2.COOKIES[settings.SESSION_COOKIE_NAME] = skey
        self.session_mw.process_request(req2)
        lazy_evaluated = []

        def _get_lazy_user():
            lazy_evaluated.append(True)
            return AnonymousUser()

        req2.user = SimpleLazyObject(_get_lazy_user)
        with patch('le_francais.middleware.GeoIP2') as mock_geoip:
            self.geoip_mw.process_request(req2)
            mock_geoip.assert_not_called()
        self.assertTrue(req2.session._loaded_from_db)
        self.assertEqual(req2.session['geoip']['country_code'], 'FR')

    def test_anonymous_ad_capping_48h_probation_promotes_once_to_31d_on_passive_get(self):
        now = timezone.now()

        def ad_ajax_view(req):
            req.session['ads_cappings'] = {
                'Promo': {'first_time': now.isoformat(), 'last_time': now.isoformat(), 'times': [now.isoformat()]}
            }
            return HttpResponse('ok')

        # Hit 1: first ad AJAX creates 48h probation session
        _req1, resp1 = self._run_request('/YWR2ZXJ0aXNlbWVudA/get-html/', view_fn=ad_ajax_view)
        skey = resp1.cookies[settings.SESSION_COOKIE_NAME].value
        self.assertEqual(int(resp1.cookies[settings.SESSION_COOKIE_NAME]['max-age']), ANONYMOUS_SHORT_SESSION_AGE)
        db_row = Session.objects.get(session_key=skey)
        self.assertLess((db_row.expire_date - now).total_seconds(), ANONYMOUS_SHORT_SESSION_AGE + 120)

        # Hit 2: passive GET returning sessionid cookie promotes once to 31 days
        _req2, resp2 = self._run_request(
            '/lesson-1/',
            cookies={settings.SESSION_COOKIE_NAME: skey},
        )
        self.assertIn(settings.SESSION_COOKIE_NAME, resp2.cookies)
        self.assertEqual(int(resp2.cookies[settings.SESSION_COOKIE_NAME]['max-age']), settings.SESSION_COOKIE_AGE)
        db_row.refresh_from_db()
        self.assertGreater((db_row.expire_date - timezone.now()).days, 29)

        # Hit 3: subsequent passive GET is read-only (0 writes, no Set-Cookie)
        _req3, resp3 = self._run_request(
            '/lesson-2/',
            cookies={settings.SESSION_COOKIE_NAME: skey},
        )
        self.assertNotIn(settings.SESSION_COOKIE_NAME, resp3.cookies)

    def test_login_preserves_ephemeral_and_auth_refresh_and_ip_change_save(self):
        def do_login(req):
            login(req, self.user, backend='django.contrib.auth.backends.ModelBackend')
            return HttpResponse('logged-in')

        _req1, resp1 = self._run_request('/accounts/login/', view_fn=do_login, ip='1.1.1.1')
        skey = resp1.cookies[settings.SESSION_COOKIE_NAME].value
        self.assertEqual(int(resp1.cookies[settings.SESSION_COOKIE_NAME]['max-age']), settings.SESSION_COOKIE_AGE)
        db_row = Session.objects.get(session_key=skey)
        self.assertEqual(db_row.user_id, self.user.pk)
        decoded = db_row.get_decoded()
        self.assertEqual(decoded['geoip']['country_code'], 'FR')
        self.assertEqual(decoded['request_ips']['REMOTE_ADDR'], '1.1.1.1')

        # Within 15 min with same IP: no save / no Set-Cookie
        _req2, resp2 = self._run_request(
            '/',
            ip='1.1.1.1',
            cookies={settings.SESSION_COOKIE_NAME: skey},
            user=self.user,
        )
        self.assertNotIn(settings.SESSION_COOKIE_NAME, resp2.cookies)

        # Within 15 min with CHANGED IP: saves immediately (_auth_meta_changed)
        _req3, resp3 = self._run_request(
            '/',
            ip='2.2.2.2',
            cookies={settings.SESSION_COOKIE_NAME: skey},
            user=self.user,
        )
        self.assertIn(settings.SESSION_COOKIE_NAME, resp3.cookies)
        db_row.refresh_from_db()
        self.assertEqual(db_row.ip, '2.2.2.2')
        self.assertEqual(db_row.get_decoded()['request_ips']['REMOTE_ADDR'], '2.2.2.2')

        # Past 15 min with unchanged IP: refreshes DB and emits 31d Set-Cookie
        old_ts = timezone.now() - datetime.timedelta(minutes=20)
        Session.objects.filter(session_key=skey).update(last_activity=old_ts)
        _req4, resp4 = self._run_request(
            '/',
            ip='2.2.2.2',
            cookies={settings.SESSION_COOKIE_NAME: skey},
            user=self.user,
        )
        self.assertIn(settings.SESSION_COOKIE_NAME, resp4.cookies)
        self.assertEqual(int(resp4.cookies[settings.SESSION_COOKIE_NAME]['max-age']), settings.SESSION_COOKIE_AGE)
        db_row.refresh_from_db()
        self.assertGreater(db_row.last_activity, old_ts)

    def test_logout_without_message_deletes_cookie_and_inserts_zero_rows(self):
        def do_login(req):
            login(req, self.user, backend='django.contrib.auth.backends.ModelBackend')
            return HttpResponse('ok')

        _req1, resp1 = self._run_request('/accounts/login/', view_fn=do_login)
        skey = resp1.cookies[settings.SESSION_COOKIE_NAME].value
        self.assertEqual(Session.objects.count(), 1)

        def do_silent_logout(req):
            logout(req)
            return HttpResponse('bye')

        _req2, resp2 = self._run_request(
            '/accounts/logout/',
            cookies={settings.SESSION_COOKIE_NAME: skey},
            user=self.user,
            view_fn=do_silent_logout,
        )
        self.assertEqual(Session.objects.count(), 0)
        self.assertIn(settings.SESSION_COOKIE_NAME, resp2.cookies)
        self.assertEqual(resp2.cookies[settings.SESSION_COOKIE_NAME]['max-age'], 0)

    def test_logout_with_flash_message_creates_48h_anonymous_session(self):
        def do_login(req):
            login(req, self.user, backend='django.contrib.auth.backends.ModelBackend')
            return HttpResponse('ok')

        _req1, resp1 = self._run_request('/accounts/login/', view_fn=do_login)
        skey = resp1.cookies[settings.SESSION_COOKIE_NAME].value

        def do_logout_with_message(req):
            logout(req)
            req.session['_messages_stub'] = ['Signed out']
            return HttpResponse('bye')

        _req2, resp2 = self._run_request(
            '/accounts/logout/',
            cookies={settings.SESSION_COOKIE_NAME: skey},
            user=self.user,
            view_fn=do_logout_with_message,
        )
        self.assertEqual(Session.objects.count(), 1)
        new_key = resp2.cookies[settings.SESSION_COOKIE_NAME].value
        self.assertNotEqual(new_key, skey)
        self.assertEqual(int(resp2.cookies[settings.SESSION_COOKIE_NAME]['max-age']), ANONYMOUS_SHORT_SESSION_AGE)
        new_row = Session.objects.get(session_key=new_key)
        self.assertIsNone(new_row.user_id)
```

- [ ] **Step 2: Run Task 3 tests to verify they fail**

Run in PowerShell:

```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
tools\bin\micromamba.exe run -p tools\env python manage.py test home.test_session_lifecycle.LazySessionStoreAndTieredMiddlewareTests -v 2
```

Expected: FAIL (`ImportError: cannot import name 'ANONYMOUS_SHORT_SESSION_AGE'`).

- [ ] **Step 3: Implement `CustomSessionStoreMixin`, `CustomSessionMiddleware`, and `GeoIpSessionMiddleware` in `le_francais\middleware.py`**

Update `C:\Users\anton\PycharmProjects\le-francais\le_francais\middleware.py` with:
- Imports: `logging`, `re`, `from django.core.exceptions import SuspiciousOperation`, `from django.utils.cache import patch_vary_headers`, `from django.utils.encoding import force_text`, and from `le_francais.session_flags` import `fold_queued_flags_into_session`, `is_auth_session`.
- Constants & helpers:
  ```python
  EPHEMERAL_KEYS = ('geoip', 'request_ips')
  ANONYMOUS_SHORT_SESSION_AGE = 48 * 3600
  AUTHENTICATED_REFRESH_INTERVAL = 15 * 60
  PROMOTION_REMAINING_THRESHOLD = 25 * 86400

  STATELESS_EXACT_PATHS = (
      '/listen_request',
      '/listen_request/',
      '/listen_request_check',
      '/listen_request_check/',
  )
  STATELESS_PREFIXES = ('/api/auth/',)

  BOT_UA_RE = re.compile(
      r'(?:'
      r'\b(?:bot|crawler|spider)\b|'
      r'googlebot|bingbot|'
      r'yandex(?:bot|images|renderresourcesbot|accessibilitybot|metrika)|'
      r'semrushbot|ahrefsbot|gptbot|oai-searchbot|chatgpt-user|'
      r'claudebot|anthropic-ai|amazonbot|mj12bot|dotbot|petalbot|'
      r'bytespider|baiduspider|duckduckbot|applebot|'
      r'facebookexternalhit|meta-externalagent|uptimerobot|vkrobot|'
      r'serankingbacklinksbot|elevenlabscrawler|linkupbot|riverbot|'
      r'awariobot|halobot|go-http-client|python-requests|python-urllib|'
      r'aiohttp|httpx|curl/|wget/|headlesschrome|phantomjs'
      r')',
      re.IGNORECASE,
  )


  def is_stateless_path(request):
      path = getattr(request, 'path_info', '') or ''
      if path in STATELESS_EXACT_PATHS:
          return True
      for prefix in STATELESS_PREFIXES:
          if path.startswith(prefix):
              return True
      return False


  def is_bot_request(request):
      ua = (request.META.get('HTTP_USER_AGENT') or '').strip()
      if not ua:
          return False
      return bool(BOT_UA_RE.search(ua))
  ```
- `CustomSessionStoreMixin(object)`:
  ```python
  class CustomSessionStoreMixin(object):
      def __init__(self, *args, **kwargs):
          self._ephemeral = {}
          self._loaded_from_db = False
          self._db_last_activity = None
          self._db_expire_date = None
          self._db_ip = None
          self._db_user_agent = None
          self._db_request_ips = None
          self._auth_meta_changed = False
          self._override_expiry_seconds = None
          self._merging_ephemeral_for_save = False
          super(CustomSessionStoreMixin, self).__init__(*args, **kwargs)

      def _reset_db_tracking(self):
          self.user_id = None
          self._loaded_from_db = False
          self._db_last_activity = None
          self._db_expire_date = None
          self._db_ip = None
          self._db_user_agent = None
          self._db_request_ips = None
          self._auth_meta_changed = False
          self._override_expiry_seconds = None

      def ensure_loaded_if_cookie(self):
          if self._session_key is not None and not hasattr(self, '_session_cache'):
              self._get_session()

      def load(self):
          from user_sessions.models import Session as UserSession

          try:
              s = UserSession.objects.get(
                  session_key=self.session_key,
                  expire_date__gt=timezone.now(),
              )
              self._loaded_from_db = True
              self.user_id = s.user_id
              self._db_last_activity = s.last_activity
              self._db_expire_date = s.expire_date
              self._db_ip = s.ip
              self._db_user_agent = s.user_agent
              data = self.decode(s.session_data)
              self._db_request_ips = data.get('request_ips')
              if self.user_id is not None and (
                  self.user_agent != s.user_agent or self.ip != s.ip
              ):
                  self._auth_meta_changed = True
              return data
          except (UserSession.DoesNotExist, SuspiciousOperation) as exc:
              if isinstance(exc, SuspiciousOperation):
                  logger = logging.getLogger(
                      'django.security.%s' % exc.__class__.__name__
                  )
                  logger.warning(force_text(exc))
              self._reset_db_tracking()
              self._session_key = None
              return {}

      def clear(self):
          super(CustomSessionStoreMixin, self).clear()
          self._reset_db_tracking()

      def flush(self):
          super(CustomSessionStoreMixin, self).flush()
          self._reset_db_tracking()

      def _lookup_ephemeral_fallback(self, key):
          if key in self._ephemeral:
              return True, self._ephemeral[key]
          if self._session_key is not None:
              self.ensure_loaded_if_cookie()
          cache = getattr(self, '_session_cache', None)
          if isinstance(cache, dict) and key in cache:
              self._ephemeral[key] = cache[key]
              return True, self._ephemeral[key]
          return False, None

      def __setitem__(self, key, value):
          if key in EPHEMERAL_KEYS:
              self._ephemeral[key] = value
              if key == 'request_ips' and self._loaded_from_db:
                  cache = getattr(self, '_session_cache', None)
                  has_auth = self.user_id is not None or (
                      isinstance(cache, dict) and bool(cache.get('_auth_user_id'))
                  )
                  if has_auth and value != self._db_request_ips:
                      self._auth_meta_changed = True
              return
          super(CustomSessionStoreMixin, self).__setitem__(key, value)

      def __getitem__(self, key):
          if key in EPHEMERAL_KEYS:
              found, val = self._lookup_ephemeral_fallback(key)
              if found:
                  return val
              raise KeyError(key)
          return super(CustomSessionStoreMixin, self).__getitem__(key)

      def get(self, key, default=None):
          if key in EPHEMERAL_KEYS:
              found, val = self._lookup_ephemeral_fallback(key)
              return val if found else default
          return super(CustomSessionStoreMixin, self).get(key, default)

      def __contains__(self, key):
          if key in EPHEMERAL_KEYS:
              found, _val = self._lookup_ephemeral_fallback(key)
              return found
          return super(CustomSessionStoreMixin, self).__contains__(key)

      def has_key(self, key):
          return key in self

      def pop(self, key, *args):
          if key in EPHEMERAL_KEYS:
              if key not in self._ephemeral and self._session_key is not None:
                  self.ensure_loaded_if_cookie()
              found_ephem = key in self._ephemeral
              val = self._ephemeral.pop(key, None) if found_ephem else None
              cache = getattr(self, '_session_cache', None)
              found_cache = isinstance(cache, dict) and key in cache
              if found_cache:
                  cache_val = cache.pop(key)
                  if not found_ephem:
                      val = cache_val
              if found_ephem or found_cache:
                  return val
              if args:
                  return args[0]
              raise KeyError(key)
          return super(CustomSessionStoreMixin, self).pop(key, *args)

      def _get_cached_session_expiry(self):
          cache = getattr(self, '_session_cache', None)
          if isinstance(cache, dict):
              return cache.get('_session_expiry')
          return None

      def get_expire_at_browser_close(self):
          expiry = self._get_cached_session_expiry()
          if expiry is None:
              return settings.SESSION_EXPIRE_AT_BROWSER_CLOSE
          return expiry == 0

      def get_expiry_age(self, **kwargs):
          try:
              modification = kwargs['modification']
          except KeyError:
              modification = timezone.now()
          try:
              expiry = kwargs['expiry']
          except KeyError:
              expiry = self._get_cached_session_expiry()

          if not expiry:
              if self._override_expiry_seconds is not None:
                  return self._override_expiry_seconds
              return settings.SESSION_COOKIE_AGE
          if not isinstance(expiry, datetime.datetime):
              return expiry
          delta = expiry - modification
          return delta.days * 86400 + delta.seconds

      def get_expiry_date(self, **kwargs):
          try:
              modification = kwargs['modification']
          except KeyError:
              modification = timezone.now()
          try:
              expiry = kwargs['expiry']
          except KeyError:
              expiry = self._get_cached_session_expiry()

          if isinstance(expiry, datetime.datetime):
              return expiry
          if not expiry:
              if self._override_expiry_seconds is not None:
                  expiry = self._override_expiry_seconds
              else:
                  expiry = settings.SESSION_COOKIE_AGE
          return modification + datetime.timedelta(seconds=expiry)

      def encode(self, session_dict):
          if self._merging_ephemeral_for_save and self._ephemeral:
              merged = dict(session_dict)
              merged.update(self._ephemeral)
              return super(CustomSessionStoreMixin, self).encode(merged)
          return super(CustomSessionStoreMixin, self).encode(session_dict)

      def save(self, must_create=False):
          self._merging_ephemeral_for_save = True
          try:
              return super(CustomSessionStoreMixin, self).save(must_create=must_create)
          finally:
              self._merging_ephemeral_for_save = False
  ```
- Update `CustomSessionMiddleware.__init__` to use `(CustomSessionStoreMixin, AdsMergingSessionStoreMixin, engine.SessionStore)`.
- Implement `CustomSessionMiddleware.process_response(self, request, response)`:
  ```python
      def _flush_passive_cookies(self, request, response):
          queued = getattr(request, '_queued_cookies', None)
          if queued:
              for name, (value, max_age) in list(queued.items()):
                  expires = cookie_date(time.time() + max_age)
                  response.set_cookie(
                      name,
                      value,
                      max_age=max_age,
                      expires=expires,
                      domain=settings.SESSION_COOKIE_DOMAIN,
                      path='/',
                      secure=settings.SESSION_COOKIE_SECURE or None,
                      httponly=True,
                  )
          deleted = getattr(request, '_deleted_cookies', None)
          if deleted:
              for name in list(deleted):
                  response.delete_cookie(
                      name,
                      path='/',
                      domain=settings.SESSION_COOKIE_DOMAIN,
                  )

      def process_response(self, request, response):
          try:
              session = request.session
          except AttributeError:
              return response

          if settings.SESSION_COOKIE_NAME in request.COOKIES and hasattr(session, 'ensure_loaded_if_cookie'):
              session.ensure_loaded_if_cookie()

          try:
              accessed = session.accessed
              modified = session.modified
          except AttributeError:
              return response

          if accessed:
              patch_vary_headers(response, ('Cookie',))

          is_auth = is_auth_session(request, session)
          loaded_from_db = bool(getattr(session, '_loaded_from_db', False))

          if settings.SESSION_COOKIE_NAME in request.COOKIES and session.is_empty():
              response.delete_cookie(
                  settings.SESSION_COOKIE_NAME,
                  path=settings.SESSION_COOKIE_PATH,
                  domain=settings.SESSION_COOKIE_DOMAIN,
              )
              if not is_stateless_path(request) and not is_bot_request(request):
                  self._flush_passive_cookies(request, response)
              return response

          if not is_auth and not loaded_from_db and (
              is_stateless_path(request) or is_bot_request(request)
          ):
              return response

          now = timezone.now()
          should_save = False
          target_age = ANONYMOUS_SHORT_SESSION_AGE

          if is_auth:
              user = getattr(request, 'user', None)
              if getattr(session, 'user_id', None) is None and user is not None and getattr(user, 'is_authenticated', False):
                  session.user_id = user.pk
              target_age = settings.SESSION_COOKIE_AGE
              db_last_activity = getattr(session, '_db_last_activity', None)
              db_expire_date = getattr(session, '_db_expire_date', None)
              auth_meta_changed = bool(getattr(session, '_auth_meta_changed', False))
              should_save = bool(
                  modified
                  or auth_meta_changed
                  or not loaded_from_db
                  or db_last_activity is None
                  or (now - db_last_activity).total_seconds() >= AUTHENTICATED_REFRESH_INTERVAL
                  or db_expire_date is None
                  or (db_expire_date - now).total_seconds() < PROMOTION_REMAINING_THRESHOLD
              )
          else:
              cache = getattr(session, '_session_cache', None)
              has_ads_cappings = bool(isinstance(cache, dict) and cache.get('ads_cappings'))
              db_expire_date = getattr(session, '_db_expire_date', None)
              needs_promotion = bool(
                  loaded_from_db
                  and has_ads_cappings
                  and (
                      db_expire_date is None
                      or (db_expire_date - now).total_seconds() < PROMOTION_REMAINING_THRESHOLD
                  )
              )
              should_save = bool((modified or needs_promotion) and not session.is_empty())
              if loaded_from_db and has_ads_cappings:
                  target_age = settings.SESSION_COOKIE_AGE
              else:
                  target_age = ANONYMOUS_SHORT_SESSION_AGE

          if should_save and response.status_code != 500:
              fold_queued_flags_into_session(request)
              session._override_expiry_seconds = target_age
              session.save()
              if session.get_expire_at_browser_close():
                  max_age = None
                  expires = None
              else:
                  max_age = session.get_expiry_age()
                  expires = cookie_date(time.time() + max_age)
              response.set_cookie(
                  settings.SESSION_COOKIE_NAME,
                  session.session_key,
                  max_age=max_age,
                  expires=expires,
                  domain=settings.SESSION_COOKIE_DOMAIN,
                  path=settings.SESSION_COOKIE_PATH,
                  secure=settings.SESSION_COOKIE_SECURE or None,
                  httponly=settings.SESSION_COOKIE_HTTPONLY or None,
              )

          self._flush_passive_cookies(request, response)
          if session.session_key:
              response['X-SessionID'] = session.session_key
          return response
  ```
- Update `GeoIpSessionMiddleware.process_request`:
  - Call `if hasattr(request.session, 'ensure_loaded_if_cookie'): request.session.ensure_loaded_if_cookie()` at the top.
  - Check `cached_geoip = cache.get('geoip')` when `getattr(request.session, '_loaded_from_db', False)` is `True` (reusing if fresh `< 1 day` and `last_check_ip == ip`, without calling `GeoIP2().city(ip)`), otherwise compute via `GeoIP2().city(ip)` and assign `request.session['geoip'] = geoip_dict` (routes into `_ephemeral`, `modified` stays `False`).
  - After checking `user = request.user` and syncing `user` geo fields, also check if `user.is_authenticated` and `getattr(request.session, '_loaded_from_db', False)` and `request.session._ephemeral.get('request_ips') != getattr(request.session, '_db_request_ips', None)` -> set `request.session._auth_meta_changed = True`.

- [ ] **Step 4: Run Task 3 tests AND existing `ads.tests.CappingAndLabelRuleTestCase`**

Run in PowerShell:

```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
tools\bin\micromamba.exe run -p tools\env python manage.py test home.test_session_lifecycle ads.tests.CappingAndLabelRuleTestCase -v 2
```

Expected: All tests in `home.test_session_lifecycle` and `ads.tests.CappingAndLabelRuleTestCase` PASS.

---

### Task 4: Batched `ads_clean_sessions` Command & `bin/cull_logs.sh` Cron Script

**Files:**
- Modify: `C:\Users\anton\PycharmProjects\le-francais\ads\management\commands\ads_clean_sessions.py:1-29`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\bin\cull_logs.sh:1-3` (MUST keep Unix `LF` `\n` line endings!)
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\test_session_lifecycle.py`

**Interfaces:**
- Consumes: `user_sessions.models.Session`, `user_sessions.backends.db.SessionStore`, `ads.utils.clear_session_data`, `psycopg2.extras.execute_values`, `django.db.connection`, `django.db.reset_queries`.
- Produces:
  - `manage.py ads_clean_sessions [--batch-size 10000] [--anon-hours 48] [--sleep-ms 0] [--dry-run]`.
  - `bin\cull_logs.sh` invoking `ads_clean_sessions` + `cull_logs 30` with LF line endings.

- [ ] **Step 1: Add failing tests (`AdsCleanSessionsCommandTests`) to `home\test_session_lifecycle.py`**

Append to `C:\Users\anton\PycharmProjects\le-francais\home\test_session_lifecycle.py`:

```python
from io import StringIO
from django.core.management import call_command
from user_sessions.backends.db import SessionStore as UserSessionStore


class AdsCleanSessionsCommandTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='clean_tester',
            email='clean_tester@example.com',
            password='password123',
        )
        self.store = UserSessionStore()

    def _create_session(self, key, data, expire_delta, last_activity_delta, user=None):
        now = timezone.now()
        encoded = self.store.encode(data)
        Session.objects.create(
            session_key=key,
            session_data=encoded,
            expire_date=now + expire_delta,
            user=user,
            ip='127.0.0.1',
            user_agent=CHROME_UA,
        )
        target_la = now + last_activity_delta
        Session.objects.filter(session_key=key).update(last_activity=target_la)
        return Session.objects.get(session_key=key)

    def test_ads_clean_sessions_batches_preserves_last_activity_and_handles_empty_updates(self):
        now = timezone.now()
        recent_iso = (now - datetime.timedelta(days=2)).isoformat()
        stale_iso = (now - datetime.timedelta(days=40)).isoformat()

        # 1. Expired session -> deleted in Phase 1
        self._create_session('sess_expired_1', {'geoip': {}}, datetime.timedelta(hours=-1), datetime.timedelta(days=-32))
        # 2. >48h anon with no ads_cappings -> deleted in Phase 2
        self._create_session('sess_anon_orphan', {'geoip': {}}, datetime.timedelta(days=20), datetime.timedelta(hours=-60))
        # 3. >48h anon with ONLY expired ads_cappings -> pruned to empty -> deleted in Phase 2
        self._create_session(
            'sess_anon_expired_cap',
            {'ads_cappings': {'OldItem': {'first_time': stale_iso, 'last_time': stale_iso, 'times': [stale_iso]}}},
            datetime.timedelta(days=20),
            datetime.timedelta(hours=-72),
        )
        # 4. >48h anon with active capping + stale label -> retained & pruned WITHOUT bumping last_activity
        retained_pruned = self._create_session(
            'sess_anon_prune_keep',
            {
                'ads_cappings': {'ActiveItem': {'first_time': recent_iso, 'last_time': recent_iso, 'times': [recent_iso]}},
                'ads_labels': {'pv1': {'labels': ['cookies'], 'datetime': stale_iso}},
            },
            datetime.timedelta(days=20),
            datetime.timedelta(days=-5),
        )
        orig_pruned_la = retained_pruned.last_activity
        # 5. <48h anon without cappings -> kept
        self._create_session('sess_anon_fresh', {'geoip': {}}, datetime.timedelta(hours=40), datetime.timedelta(hours=-12))
        # 6. Authenticated session >48h without cappings -> kept
        self._create_session('sess_auth_keep', {'_auth_user_id': str(self.user.pk)}, datetime.timedelta(days=25), datetime.timedelta(days=-10), user=self.user)

        # Dry run mutates 0 rows
        out_dry = StringIO()
        call_command('ads_clean_sessions', '--batch-size', '2', '--dry-run', stdout=out_dry)
        self.assertEqual(Session.objects.count(), 6)

        # Real run with small batch size=2
        out = StringIO()
        call_command('ads_clean_sessions', '--batch-size', '2', '--anon-hours', '48', '--sleep-ms', '0', stdout=out)

        remaining = set(Session.objects.values_list('session_key', flat=True))
        self.assertEqual(remaining, {'sess_anon_prune_keep', 'sess_anon_fresh', 'sess_auth_keep'})

        # Retained pruned row had stale ads_labels removed AND last_activity untouched
        retained_pruned.refresh_from_db()
        self.assertEqual(retained_pruned.last_activity, orig_pruned_la)
        decoded = retained_pruned.get_decoded()
        self.assertIn('ActiveItem', decoded.get('ads_cappings', {}))
        self.assertEqual(decoded.get('ads_labels', {}), {})

        # Second run hits empty to_update path cleanly without SQL error
        out2 = StringIO()
        call_command('ads_clean_sessions', '--batch-size', '2', '--anon-hours', '48', stdout=out2)
        self.assertEqual(Session.objects.count(), 3)

    def test_cull_logs_sh_uses_lf_line_endings_and_invokes_ads_clean_sessions(self):
        with open('bin/cull_logs.sh', 'rb') as f:
            raw = f.read()
        self.assertNotIn(b'\r', raw)
        text = raw.decode('utf-8')
        self.assertIn('/app/manage.py ads_clean_sessions', text)
        self.assertIn('/app/manage.py cull_logs 30', text)
        self.assertNotIn('clearsessions', text)
```

- [ ] **Step 2: Run Task 4 tests to verify they fail**

Run in PowerShell:

```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
tools\bin\micromamba.exe run -p tools\env python manage.py test home.test_session_lifecycle.AdsCleanSessionsCommandTests -v 2
```

Expected: FAIL (`CommandError: unrecognized arguments: --batch-size` and `bin/cull_logs.sh` still calls `clearsessions`).

- [ ] **Step 3: Implement batched `ads\management\commands\ads_clean_sessions.py` and update `bin\cull_logs.sh`**

Replace `C:\Users\anton\PycharmProjects\le-francais\ads\management\commands\ads_clean_sessions.py` using `write_file`:

```python
# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import copy
from datetime import timedelta
import time

from django.core.management.base import BaseCommand
from django.db import connection, reset_queries, transaction
from django.utils import timezone
from psycopg2.extras import execute_values

from ads.utils import clear_session_data
from user_sessions.backends.db import SessionStore
from user_sessions.models import Session


class Command(BaseCommand):
    help = (
        'Deletes expired sessions and stale anonymous sessions without active '
        'ads_cappings in bounded batches without bumping last_activity.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--batch-size',
            type=int,
            default=10000,
            help='Number of session rows processed per batch (default: 10000).',
        )
        parser.add_argument(
            '--anon-hours',
            type=int,
            default=48,
            help='Minimum age in hours before anonymous non-capped sessions are purged (default: 48).',
        )
        parser.add_argument(
            '--sleep-ms',
            type=int,
            default=0,
            help='Optional pause in milliseconds between batches to pace WAL generation (default: 0).',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            default=False,
            help='Report counts without deleting or updating any rows.',
        )

    def _pause(self, sleep_ms):
        if sleep_ms and sleep_ms > 0:
            time.sleep(sleep_ms / 1000.0)

    def _bulk_update_session_data(self, updates):
        if not updates:
            return
        with transaction.atomic():
            with connection.cursor() as cursor:
                execute_values(
                    cursor,
                    (
                        'UPDATE user_sessions_session AS s '
                        'SET session_data = v.session_data '
                        'FROM (VALUES %s) AS v(session_key, session_data) '
                        'WHERE s.session_key = v.session_key'
                    ),
                    updates,
                    page_size=1000,
                )

    def handle(self, *args, **options):
        batch_size = max(1, int(options['batch_size']))
        anon_hours = max(1, int(options['anon_hours']))
        sleep_ms = max(0, int(options['sleep_ms']))
        dry_run = bool(options['dry_run'])

        now = timezone.now()
        anon_cutoff = now - timedelta(hours=anon_hours)
        store = SessionStore()

        # Phase 1: Delete expired sessions in PK batches
        expired_deleted = 0
        if dry_run:
            expired_deleted = Session.objects.filter(expire_date__lt=now).count()
        else:
            while True:
                pks = list(
                    Session.objects.filter(expire_date__lt=now)
                    .values_list('session_key', flat=True)[:batch_size]
                )
                if not pks:
                    break
                with transaction.atomic():
                    deleted, _ = Session.objects.filter(session_key__in=pks).delete()
                expired_deleted += deleted
                reset_queries()
                self._pause(sleep_ms)

        # Phase 2: Keyset stream stale anonymous sessions
        anon_scanned = 0
        anon_deleted = 0
        anon_pruned = 0
        last_key = ''

        while True:
            rows = list(
                Session.objects.filter(
                    user_id__isnull=True,
                    last_activity__lt=anon_cutoff,
                    session_key__gt=last_key,
                )
                .order_by('session_key')
                .values_list('session_key', 'session_data')[:batch_size]
            )
            if not rows:
                break

            last_key = rows[-1][0]
            anon_scanned += len(rows)
            to_delete = []
            to_update = []

            for session_key, raw_data in rows:
                try:
                    data = store.decode(raw_data)
                except Exception:
                    data = {}
                if not isinstance(data, dict):
                    data = {}
                before = copy.deepcopy(data)
                clear_session_data(data)

                cappings = data.get('ads_cappings')
                if not isinstance(cappings, dict) or not cappings:
                    to_delete.append(session_key)
                elif data != before:
                    to_update.append((session_key, store.encode(data)))

            if dry_run:
                anon_deleted += len(to_delete)
                anon_pruned += len(to_update)
            else:
                if to_delete:
                    with transaction.atomic():
                        deleted, _ = Session.objects.filter(session_key__in=to_delete).delete()
                    anon_deleted += deleted
                if to_update:
                    self._bulk_update_session_data(to_update)
                    anon_pruned += len(to_update)
                reset_queries()
                self._pause(sleep_ms)

        mode = 'DRY-RUN' if dry_run else 'DONE'
        self.stdout.write(
            '[%s] expired_deleted=%d anon_scanned=%d anon_deleted=%d anon_pruned=%d'
            % (mode, expired_deleted, anon_scanned, anon_deleted, anon_pruned)
        )
```

Update `C:\Users\anton\PycharmProjects\le-francais\bin\cull_logs.sh` using `edit_file` (preserving Unix `LF` `\n` endings):

```bash
#!/bin/bash
/app/.heroku/python/bin/python3 /app/manage.py ads_clean_sessions
/app/.heroku/python/bin/python3 /app/manage.py cull_logs 30
```

- [ ] **Step 4: Run Task 4 tests to verify they pass**

Run in PowerShell:

```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
tools\bin\micromamba.exe run -p tools\env python manage.py test home.test_session_lifecycle.AdsCleanSessionsCommandTests -v 2
```

Expected: `Ran 2 tests ... OK`.

---

### Task 5: Full Cross-App Regression Suite, Line-Ending Audit & Clean DB Shutdown

**Files:**
- Verify only (no code edits unless a regression is found).

- [ ] **Step 1: Run full regression test suite across all touched and adjacent apps**

Run in PowerShell:

```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
tools\bin\micromamba.exe run -p tools\env python manage.py test home.test_session_lifecycle home.test_dual_domain home.test_pre_deploy home.test_sync_static home.test_gzip_static_storage ads custom_user.tests.test_csrf_and_password_reset conjugation -v 2
```

Expected: Exit code `0`, all tests PASS.

- [ ] **Step 2: Stop local PostgreSQL `5433` cleanly**

Run in PowerShell:

```powershell
tools\pgsql\bin\pg_ctl.exe -D tools\data -m fast stop
```

Expected: `server stopped`.

- [ ] **Step 3: Audit UTF-8 (no BOM), CRLF vs LF line endings, and clean unstaged git status**

Run in PowerShell:

```powershell
$crlfFiles = @(
    "le_francais\middleware.py",
    "le_francais\session_flags.py",
    "le_francais\settings\base.py",
    "conjugation\views.py",
    "home\models.py",
    "ads\views.py",
    "ads\templatetags\ads.py",
    "ads\management\commands\ads_clean_sessions.py",
    "home\templates\base.html",
    "home\test_session_lifecycle.py"
)
foreach ($f in $crlfFiles) {
    $bytes = [System.IO.File]::ReadAllBytes($f)
    $txt = [System.Text.Encoding]::UTF8.GetString($bytes)
    $lfOnly = ([regex]::Matches($txt, "(?<!`r)`n")).Count
    $bom = ($bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF)
    Write-Output "$f : LF_ONLY=$lfOnly BOM=$bom"
}
$shBytes = [System.IO.File]::ReadAllBytes("bin\cull_logs.sh")
$shCr = ([regex]::Matches([System.Text.Encoding]::UTF8.GetString($shBytes), "`r")).Count
Write-Output "bin\cull_logs.sh : CR_COUNT=$shCr"
git status -sb
```

Expected: `LF_ONLY=0 BOM=False` on all Python/HTML files, `CR_COUNT=0` on `bin\cull_logs.sh`, and zero staged files on branch `fix/session-bloat-and-healthcheck`.
