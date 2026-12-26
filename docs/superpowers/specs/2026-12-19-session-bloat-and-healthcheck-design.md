# Session Bloat Elimination & Render Health Check — Design Specification

**Date:** 2026-12-19
**Status:** Approved
**Target Branch:** `render` (working branch: `fix/session-bloat-and-healthcheck`)

---

## 1. Purpose, Live Production Baseline & Scope

### 1.1 Empirical Baseline (Production Render & PostgreSQL 15, 2026-12-19)

Live read-only inspection of `le-francais-database` (`dpg-cg5l6cvdvk4pls5mu300-a`, PostgreSQL 15) and Render services (`hidden-refuge-27954` / `srv-cg4vrp7dvk4n2c1ivpig` and `le-francais-cron-clearsessions` / `crn-cga6i9pmbg58br3g9rg0`) shows:

| Metric | Live Value | Notes |
|---|---:|---|
| Total rows in `user_sessions_session` | **2,848,773** | **3,602 MB** total relation size (table + B-tree indexes) |
| Active rows (`expire_date >= NOW()`) | **2,814,731** | Created within a single 31-day rolling window (`2026-11-18` → `2026-12-19`) |
| Expired rows (`expire_date < NOW()`) | **34,042** | Daily cron `le-francais-cron-clearsessions` (`0 2 * * *`, `bash bin/cull_logs.sh`) ran cleanly at `02:00 UTC` |
| Authenticated sessions (`user_id IS NOT NULL`) | **918** (`0.03%`) | Real logged-in users |
| Anonymous sessions (`user_id IS NULL`) | **2,847,855** (`99.97%`) | ~91,000 new 31-day orphan rows inserted per day |
| Render `healthCheckPath` (`hidden-refuge-27954`) | `""` (unset) | No dedicated session-free health check endpoint |
| UptimeRobot monitors | 2 web monitors | `https://www.le-francais.ru/` & `https://www.le-francais.online` every 5 min (~17,670 rows / 31 days) |

**Top traffic sources minting 31-day anonymous sessions:**
1. **Headless cloud scrapers spoofing standard desktop Chrome/Safari User-Agents without returning cookies (>1.2M rows / >40%):** e.g. `57.141.20.*`, `35.209.111.13` (49k), `35.208.77.240` (23k). A User-Agent bot denylist alone cannot stop these.
2. **Named search, SEO, AI, and link-preview crawlers (~1M+ rows):** `SemrushBot` (162k), `AhrefsBot` (146k), `YandexBot` (155k), `GPTBot` (93k), `MJ12bot` (48k), `bingbot` (42k), `VKRobotRB` (28k), `ElevenlabsCrawler` (15k), `LinkupBot` (14k), `Baiduspider` (13k), `Go-http-client` (1.8k).
3. **Internal stateless server-to-server calls (~62k+ rows):**
   - Audio file server `<firstvds-ip>` (empty `User-Agent`, 34k rows) calling `listen_request` (`home/views.py:149`) via `listen_v2.php`.
   - Courses backend `<orange-pi-ip>` (`python-requests/2.28.2`, 28k rows) calling `/api/auth/*` (`custom_user/api_views.py`) and dictionary endpoints.
4. **UptimeRobot (~17.7k rows):** Cookie-less 5-minute homepage checks.

### 1.2 Root Causes

1. `SESSION_SAVE_EVERY_REQUEST = True` and `SESSION_COOKIE_AGE = 2678400` (31 days) in `le_francais/settings/base.py`.
2. Unconditional session mutation on every request: `CustomSessionMiddleware` writes `request.session['request_ips']` and `GeoIpSessionMiddleware` writes `request.session['geoip']` during `process_request`, marking `request.session.modified = True` on 100% of requests.
3. Passive HTML `GET` views mutate `request.session`: `conjugation/views.py:284` sets `session['was_on_conjugations'] = True` on every verb page, and `home/models.py:82` sets `session['was_on_pages']` on flagged Wagtail pages.
4. Upstream `django-user-sessions==1.5.3` (`user_sessions/backends/db.py:43`) eagerly calls `self.create()` (immediate DB `INSERT`) inside `load()` whenever an incoming `sessionid` cookie is expired or deleted, and `user_sessions/middleware.py` omits `response.delete_cookie()` for empty/dead sessions.
5. `ads/management/commands/ads_clean_sessions.py` is a complete no-op (`to_update` is never appended to, and `update_fields=['data', 'expire_date']` references a non-existent field `'data'`).

### 1.3 Goals

1. Add a fast, session-free, host-agnostic `/healthz/` endpoint at the top of `MIDDLEWARE` for Render container health probes.
2. Eliminate DB session creation on passive anonymous `GET` requests, bots, health checks, and stateless internal APIs (Option 2: **Lazy DB sessions + tiered 48h / 31d TTL**).
3. Preserve 100% of existing product behavior: 31-day sliding logins, 2-hour `last_activity` and IP checks for paid lesson audio (`listen_request`), 30-day monthly ad frequency capping (`LineItem.capping_month`), page/conjugation ad targeting, GeoIP/currency resolution, and EU cookie notice.
4. Replace unbatched `clearsessions` and broken `ads_clean_sessions` with a memory-safe, batched cleanup command (`10,000` rows/batch) that immediately purges the existing ~2.8M non-capped anonymous rows without long table locks, followed by online B-tree index compaction (`REINDEX TABLE CONCURRENTLY`).

### 1.4 Explicit Non-Goals

- **`render.yaml`:** Do **not** modify `render.yaml` (legacy `heroku-import` file not wired as an active Render Blueprint). Setting `Health Check Path = /healthz/` is performed in the Render Dashboard post-deploy.
- **UptimeRobot monitor URLs:** Keep UptimeRobot monitoring `/` on `.ru` and `.online` so it continues verifying full homepage rendering; passive homepage `GET`s become session-free automatically.
- **Framework upgrades:** Do **not** upgrade Django `1.11.29` or `django-user-sessions==1.5.3`.

---

## 2. Global Constraints & Verified Codebase Invariants

- **Python 3.7.16 Compatibility (`AGENTS.md` §5.1):** All new and modified Python files MUST use strictly Python 3.7-compatible syntax (no `:=`, no `match/case`, no positional-only `/`, no PEP 585 built-in generic annotations such as `list[str]`). Local commands run exclusively via Micromamba:
  `$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"; tools\bin\micromamba.exe run -p tools\env python manage.py test ...`
- **Django 1.11.29 `set_cookie` Signature:** `HttpResponse.set_cookie()` in Django 1.11 does **not** accept a `samesite` keyword argument (`samesite` was added in Django 2.1). Python `set_cookie()` calls MUST omit `samesite`; client-side JS `document.cookie` sets `SameSite=Lax` directly.
- **`CSRF_USE_SESSIONS = False`:** Verified unset across `le_francais/settings/base.py`, `dev.py`, and `production.py` (Django default `False`). Explicitly pin `CSRF_USE_SESSIONS = False` in `le_francais/settings/base.py` and assert it in tests so `{% csrf_token %}` in base templates/modals never marks `request.session.modified = True` on passive `GET`s.
- **Sentry:** Verified `sentry-sdk` and `raven` are not installed in `requirements.txt` or `INSTALLED_APPS` (error logging uses `log_errors.middleware.Log500ErrorsMiddleware`, which sits below `HealthCheckMiddleware`).
- **Frontend Ad Loader Serialization:** Verified in `ads/static/random.js:218-237` (`drainAdQueue()`): ad-slot AJAX requests on a page are already strictly serialized (`adQueueRunning = true`; the next `loadAd` runs `100ms` after the previous `$.ajax` `complete` callback finishes and stores `Set-Cookie: sessionid=...`). There is no concurrent first-page XHR race.
- **Recent Auth/CSRF Compatibility:** Verified against commits `4321e5fa`, `868fc40e`, and `06f19a18` (`custom_user/views.py:csrf_failure_view`, `NeverCachePasswordResetFromKeyView`). `csrf_failure_view` runs before `GeoIpSessionMiddleware`, reads `request.session` safely via `_get_user`, and only mutates `request.session` when flashing the `/accounts/login/` retry message.
- **Line Endings & Git Rules (`AGENTS.md` §5.5):** UTF-8 (no BOM) with `CRLF` (`\r\n`) line endings for all Python, HTML, and Markdown files; Linux container shell script `bin/cull_logs.sh` MUST retain Unix `LF` (`\n`, zero `\r`) so `bash bin/cull_logs.sh` inside Debian does not pass trailing `\r` in command arguments. Never stage or commit changes without explicit user instruction.

---

## 3. Architecture & Component Specifications

```mermaid
flowchart TD
    REQ["Incoming HTTP Request"] --> HC{"HealthCheckMiddleware\n(GET/HEAD /healthz or /healthz/)"}
    HC -- "Yes" --> OK["200 OK text/plain 'ok'\n(0 DB, 0 session, bypasses ALLOWED_HOSTS & SSL redirect)"]
    HC -- "No" --> DD["Security / EnforceCustomDomain / DualDomain"]
    DD --> CSM["CustomSessionMiddleware\n(ephemeral request_ips; no DB load yet)"]
    CSM --> AUTH["AuthenticationMiddleware\n(DB SELECT only if sessionid cookie present;\nexpired cookie -> _session_key=None, no INSERT)"]
    AUTH --> GEO["GeoIpSessionMiddleware\n(reuse loaded geoip OR in-memory GeoIP2 -> _ephemeral)"]
    GEO --> VIEW["View & Templates\n(passive GET flags -> lf_woc / lf_wop cookies if no DB session;\nads AJAX / login / OAuth -> session.modified=True)"]
    VIEW --> RESP{"CustomSessionMiddleware.process_response"}
    RESP -- "Dead sessionid cookie &\nsession.is_empty()" --> DEL["delete_cookie('sessionid')"]
    RESP -- "Stateless route or Bot UA\n(unauth & not loaded from DB)" --> SKIP["No DB save;\nno passive cookies"]
    RESP -- "Authenticated\n(modified OR auth_meta_changed\nOR last_activity >= 15m OR exp < 25d)" --> SAVE31A["Fold lf_woc/lf_wop -> delete;\nsave() + Set-Cookie (31d)"]
    RESP -- "Anonymous + loaded_from_db\n+ ads_cappings + (modified OR exp < 25d)" --> SAVE31B["Promote once to 31d:\nFold lf_woc/lf_wop -> delete;\nsave() + Set-Cookie (31d)"]
    RESP -- "Anonymous + modified\n(new session OR no ads_cappings)" --> SAVE48["Fold lf_woc/lf_wop -> delete;\nsave() + Set-Cookie (48h)"]
    RESP -- "Passive GET\n(unmodified)" --> PASS["Flush queued lf_woc/lf_wop;\n0 DB writes"]
```

### 3.1 `HealthCheckMiddleware` (`le_francais/middleware.py` & `le_francais/settings/base.py`)

- **Placement:** Index `0` of `MIDDLEWARE` in `le_francais/settings/base.py` — above `GZipMiddleware`, `HtmlMinifyMiddleware`, `SecurityMiddleware`, `EnforceCustomDomainMiddleware`, `DualDomainMiddleware`, `WhiteNoiseMiddleware`, and `CustomSessionMiddleware`.
- **Matching:** Checks `request.method in ('GET', 'HEAD') and request.path_info in ('/healthz', '/healthz/')` directly.
- **Host Safety:** MUST NOT call `request.get_host()`, so Render's internal plain-HTTP container probe (`http://<container-ip>:10000/healthz/` with internal IP or `onrender.com` `Host` and without `X-Forwarded-Proto: https`) never triggers `DisallowedHost` (`400`), `SECURE_SSL_REDIRECT` (`301`), or `EnforceCustomDomainMiddleware` (`301`).
- **Response:** `HttpResponse(b'' if request.method == 'HEAD' else b'ok', content_type='text/plain; charset=utf-8', status=200)` with `response['Cache-Control'] = 'no-store'`.

### 3.2 `CustomSessionStore` (`le_francais/middleware.py`)

Constants defined in `le_francais/middleware.py`:
- `EPHEMERAL_KEYS = ('geoip', 'request_ips')`
- `ANONYMOUS_SHORT_SESSION_AGE = 48 * 3600` (`172800` seconds = 48 hours)
- `AUTHENTICATED_REFRESH_INTERVAL = 15 * 60` (`900` seconds = 15 minutes; keeps `last_activity` well inside `home/views.py:196`'s 2-hour paid lesson audio check)
- `PROMOTION_REMAINING_THRESHOLD = 25 * 86400` (`2160000` seconds = 25 days)

#### Instance state (`__init__`):
- `self._ephemeral = {}` — stored on `self` outside `self._session_cache`.
- `self._loaded_from_db = False`
- `self._db_last_activity = None`
- `self._db_expire_date = None`
- `self._db_ip = None`
- `self._db_user_agent = None`
- `self._db_request_ips = None`
- `self._auth_meta_changed = False`
- `self._override_expiry_seconds = None`

#### `ensure_loaded_if_cookie(self)` helper:
```python
def ensure_loaded_if_cookie(self):
    if self._session_key is not None and not hasattr(self, '_session_cache'):
        self._get_session()
```
- Because `request_ips` writes to `_ephemeral` without calling `_get_session()` and `AuthenticationMiddleware` wraps `request.user` in an unevaluated `SimpleLazyObject`, `load()` has not executed yet when `GeoIpSessionMiddleware.process_request` or `session_flags.py` helpers run. Calling `ensure_loaded_if_cookie()` at the start of `GeoIpSessionMiddleware.process_request`, inside `session_flags.py` helpers, inside `_ephemeral` read fallbacks (`__getitem__`, `get`, `__contains__`, `has_key`, `pop` when `key not in self._ephemeral`), and at the start of `CustomSessionMiddleware.process_response` when `SESSION_COOKIE_NAME in request.COOKIES` guarantees `_loaded_from_db` is accurate for returning browsers. Cookie-less requests (`_session_key is None`) still perform `0` DB queries; expired cookies run `load()` once, cache `_session_cache = {}` and reset `_session_key = None`, preventing a second query in `AuthenticationMiddleware`.

#### `load(self)` override (fixes upstream `user_sessions 1.5.3` eager-insert bug):
- Queries `Session.objects.get(session_key=self.session_key, expire_date__gt=timezone.now())`.
- **On hit:**
  - Sets `self._loaded_from_db = True`, `self.user_id = s.user_id`, `self._db_last_activity = s.last_activity`, `self._db_expire_date = s.expire_date`, `self._db_ip = s.ip`, `self._db_user_agent = s.user_agent`.
  - Decodes `data = self.decode(s.session_data)` and stores `self._db_request_ips = data.get('request_ips')`.
  - Does **not** set `self.modified = True` on IP/UA drift for anonymous sessions (`self.user_id is None`).
  - For authenticated sessions (`self.user_id is not None`), if `self.ip != s.ip or self.user_agent != s.user_agent`, sets `self._auth_meta_changed = True`.
  - Returns `data`.
- **On `(Session.DoesNotExist, SuspiciousOperation)`:**
  - Logs `SuspiciousOperation` via `django.security.<ClassName>` like upstream.
  - Sets `self._loaded_from_db = False` and `self._session_key = None` (**does NOT call `self.create()`**).
  - Leaves `self.modified = False` and returns `{}`.

#### Ephemeral key routing (`__setitem__`, `__getitem__`, `get`, `__contains__`, `has_key`, `pop`):
- For `key in EPHEMERAL_KEYS`:
  - `__setitem__(self, key, value)`: stores `self._ephemeral[key] = value` **without** calling `self._get_session()` and **without** setting `self.modified = True`. If `key == 'request_ips'` and this is a loaded authenticated session (`self._loaded_from_db` and `(self.user_id is not None or _cache_has_auth_user_id)`) and `value != self._db_request_ips`, sets `self._auth_meta_changed = True` so IP header changes persist immediately even inside the 15-minute throttle window (preserving `home/views.py:178,199`).
  - `__getitem__` / `get` / `__contains__` / `has_key`: checks `self._ephemeral` first without touching `_get_session()`. If absent and `self._session_key is not None`, calls `self.ensure_loaded_if_cookie()` and checks `self._session_cache`; when found in `_session_cache`, copies/stores that dict into `self._ephemeral[key]` so subsequent in-place dict edits do not mark `self.modified = True`. If `self._session_key is None` and not in `_ephemeral`, returns default / `False` / raises `KeyError` without triggering a DB load.
  - `pop(self, key, *args)`: if `key not in self._ephemeral` and `self._session_key is not None`, calls `self.ensure_loaded_if_cookie()`; pops from `self._ephemeral` (and from `_session_cache` if loaded) without forcing a DB load on cookie-less requests.
- `is_empty(self)`: preserves `not bool(self._session_key) and not getattr(self, '_session_cache', None)` so `_ephemeral` alone never makes `is_empty()` return `False`.

#### Surviving `create()`, `cycle_key()`, `flush()`, `clear()`, and merging in `save()`:
- Override `clear(self)` and `flush(self)` to reset `self.user_id = None`, `self._loaded_from_db = False`, `self._auth_meta_changed = False`, `self._override_expiry_seconds = None`, `self._db_last_activity = None`, `self._db_expire_date = None`, `self._db_ip = None`, `self._db_user_agent = None`, and `self._db_request_ips = None` while keeping `self._ephemeral` intact. This prevents post-logout flash messages (e.g. `allauth` sign-out notices written right after `logout()` calls `flush()`) from leaking 31-day authenticated state, while preserving `geoip` and `request_ips` across `django.contrib.auth.login()` (`cycle_key()` / `flush()`).
- Inside `save(self, must_create=False)`:
  - When `not must_create and self.session_key`, `AdsMergingSessionStoreMixin` runs its `transaction.atomic` + `select_for_update()` merge of `ads_labels` / `ads_cappings` and `ads_clear_session_data`.
  - Both `must_create=True` (via `create()` / `cycle_key()`) and `must_create=False` merge `self._ephemeral` into the serialized payload right before `self.encode(...)` so `geoip` and `request_ips` are always persisted whenever a DB write occurs.
  - `get_expiry_age(self, **kwargs)`, `get_expiry_date(self, **kwargs)`, and `get_expire_at_browser_close(self)`: accept optional `modification` and `expiry` kwargs matching Django 1.11's `SessionBase`, inspect `getattr(self, '_session_cache', None)` for `'_session_expiry'` without calling `self.get('_session_expiry')` when unloaded, preserve `_session_expiry == 0` browser-close behavior, and fall back to `self._override_expiry_seconds` (when set) before `settings.SESSION_COOKIE_AGE`. This avoids stamping a static `_session_expiry` datetime into `_session_cache` that would block later 31-day promotion.

### 3.3 `GeoIpSessionMiddleware` (`le_francais/middleware.py`)

- Calls `request.session.ensure_loaded_if_cookie()` at the top of `process_request` (when available) so returning `sessionid` cookies load cached `geoip` before `AuthenticationMiddleware`'s lazy `request.user` is evaluated.
- Resolves `ip = request.session.ip` and `now = timezone.now()`.
- If `getattr(request.session, '_loaded_from_db', False)` is `True`:
  - Checks loaded `geoip` in `_session_cache` (valid when `'country_code' in geoip_dict`, `(now - last_check).days <= 1`, and `last_check_ip == ip`).
  - If fresh, caches it into `request.session['geoip'] = geoip_dict` (routes to `_ephemeral`, `modified` stays `False`, zero MaxMind call).
  - If stale or missing, queries `GeoIP2().city(ip)` and assigns `request.session['geoip'] = geoip_dict` (`_ephemeral`, `modified` stays `False`).
- If `not _loaded_from_db`:
  - Queries `GeoIP2().city(ip)` in memory (<0.05 ms against local memory-mapped `/app/geoip/GeoLite2-City.mmdb`) and assigns `request.session['geoip'] = geoip_dict` (`_ephemeral`, zero DB hit, `modified` stays `False`).
- On `geoip2.errors.AddressNotFoundError`: assigns minimal `{'last_check': now.isoformat(), 'last_check_ip': ip}` into `_ephemeral['geoip']`.
- Preserves authenticated `request.user` geo-field sync (`update_fields=['country_code', 'city', 'country_name', 'region']`).
- Also checks authenticated `request_ips` change after `AuthenticationMiddleware` has resolved `request.user`: if `request.user.is_authenticated` and `request.session._loaded_from_db` and `request.session._ephemeral.get('request_ips') != request.session._db_request_ips`, sets `request.session._auth_meta_changed = True`.

### 3.4 `CustomSessionMiddleware.process_response` Decision Matrix

Settings in `le_francais/settings/base.py`:
- `SESSION_SAVE_EVERY_REQUEST = False`
- `CSRF_USE_SESSIONS = False`

Helper `is_auth_session(request, session)`:
```python
bool(
    (getattr(request, 'user', None) and request.user.is_authenticated)
    or getattr(session, 'user_id', None)
    or (getattr(session, '_session_cache', None) and session._session_cache.get('_auth_user_id'))
)
```

Stateless paths & Bot User-Agent guard (applied **only** when `not is_auth_session` and `not session._loaded_from_db`):
- **Stateless machine paths:** `request.path_info in ('/listen_request', '/listen_request/', '/listen_request_check', '/listen_request_check/')` or `request.path_info.startswith('/api/auth/')`. Note: `/api/auth/login/`, `/api/auth/register/`, and `/api/auth/issue-session/` explicitly create and save a user `SessionStore` via `_create_user_session()` and return its `session_key` in JSON; skipping `request.session` only stops the extra orphan anonymous row.
- **Bot / HTTP-library `User-Agent` guard:** Non-empty `HTTP_USER_AGENT` matching case-insensitive regex `BOT_UA_RE` (empty/whitespace `HTTP_USER_AGENT` returns `False` so `django.test.Client()` and privacy proxies stripping `User-Agent` do not break anonymous password-reset/OAuth session flows; empty-UA `/listen_request/` is already blocked by `is_stateless_path` and empty-UA passive `GET`s create `0` DB rows under lazy sessions):
  - Word-bounded standalone terms: `\b(?:bot|crawler|spider)\b`
  - Explicit known tokens: `(?:googlebot|bingbot|yandex(?:bot|images|renderresourcesbot|accessibilitybot|metrika)|semrushbot|ahrefsbot|gptbot|oai-searchbot|chatgpt-user|claudebot|anthropic-ai|amazonbot|mj12bot|dotbot|petalbot|bytespider|baiduspider|duckduckbot|applebot|facebookexternalhit|meta-externalagent|uptimerobot|vkrobot|serankingbacklinksbot|elevenlabscrawler|linkupbot|riverbot|awariobot|halobot|go-http-client|python-requests|python-urllib|aiohttp|httpx|curl/|wget/|headlesschrome|phantomjs)`
  - Explicitly verified **not** to match consumer devices containing the substring `bot` such as Android `Cubot` handsets.

**Exact `process_response` execution order:**

0. **Ensure cookie-backed session is loaded:** If `settings.SESSION_COOKIE_NAME in request.COOKIES` and `hasattr(session, 'ensure_loaded_if_cookie')`, call `session.ensure_loaded_if_cookie()` so early responses (e.g. redirects before `GeoIpSessionMiddleware`) still detect dead cookies and 48h → 31d promotion state.
1. **Vary header:** If `session.accessed`, call `patch_vary_headers(response, ('Cookie',))`.
2. **Dead / logged-out `sessionid` cookie cleanup:** If `settings.SESSION_COOKIE_NAME in request.COOKIES` and `session.is_empty()` (matching Django 1.11's `SessionMiddleware` without gating on `not session.modified`, so `logout()` → `session.flush()` with no post-logout message deletes the cookie instead of re-inserting an `_ephemeral`-only DB row):
   - Call `response.delete_cookie(settings.SESSION_COOKIE_NAME, path=settings.SESSION_COOKIE_PATH, domain=settings.SESSION_COOKIE_DOMAIN)`.
   - Flush any non-bot queued passive cookies (`lf_woc`, `lf_wop`), then return `response`. (Because `CustomSessionMiddleware` sits below `DualDomainMiddleware`, `DualDomainMiddleware.process_response` automatically rewrites `.le-francais.ru` → `.le-francais.online` on `.online` requests.)
3. **Stateless / Bot Guard:** If `not is_auth` and `not session._loaded_from_db` and (`is_stateless_path(request)` or `is_bot_request(request)`):
   - Do **not** save `request.session`, do **not** set `sessionid`, and suppress queued passive flag cookies (`lf_woc`/`lf_wop`). Return `response`.
4. **Determine save & target TTL (skip save when `response.status_code == 500`):**
   - **Authenticated (`is_auth == True`):**
     - If `session.user_id is None` and `getattr(request, 'user', None)` and `request.user.is_authenticated`: sync `session.user_id = request.user.pk`.
     - `target_age = settings.SESSION_COOKIE_AGE` (**31 days**, `2,678,400`s).
     - `should_save = (session.modified or session._auth_meta_changed or not session._loaded_from_db or session._db_last_activity is None or (now - session._db_last_activity) >= timedelta(seconds=AUTHENTICATED_REFRESH_INTERVAL) or session._db_expire_date is None or (session._db_expire_date - now) < timedelta(seconds=PROMOTION_REMAINING_THRESHOLD))`
   - **Anonymous (`is_auth == False`):**
     - `has_ads_cappings = bool(isinstance(getattr(session, '_session_cache', None), dict) and session._session_cache.get('ads_cappings'))`
     - `needs_promotion = bool(session._loaded_from_db and has_ads_cappings and (session._db_expire_date is None or (session._db_expire_date - now) < timedelta(seconds=PROMOTION_REMAINING_THRESHOLD)))`
     - `should_save = bool((session.modified or needs_promotion) and not session.is_empty())`
     - If `session._loaded_from_db and has_ads_cappings`: `target_age = settings.SESSION_COOKIE_AGE` (**31 days**).
     - Else: `target_age = ANONYMOUS_SHORT_SESSION_AGE` (**48 hours**, `172,800`s).
5. **Save & Cookie Emission:**
   - If `should_save` and `response.status_code != 500`:
     - Call `fold_queued_flags_into_session(request)` (copying any `lf_woc`/`lf_wop` from cookies or queued state into `request.session`, popping from `_queued_cookies`, and queuing `delete_cookie` only for cookie names present in `request.COOKIES`).
     - Set `session._override_expiry_seconds = target_age`.
     - Call `session.save()`.
     - Preserve browser-close expiry handling:
       ```python
       if session.get_expire_at_browser_close():
           max_age = None
           expires = None
       else:
           max_age = session.get_expiry_age()
           expires = cookie_date(time.time() + max_age)
       ```
     - Emit `response.set_cookie(settings.SESSION_COOKIE_NAME, session.session_key, max_age=max_age, expires=expires, domain=settings.SESSION_COOKIE_DOMAIN, path=settings.SESSION_COOKIE_PATH, secure=settings.SESSION_COOKIE_SECURE or None, httponly=settings.SESSION_COOKIE_HTTPONLY or None)` (sliding both Postgres `expire_date` and browser `Max-Age`/`Expires` together on every save, 15-minute auth refresh, and 48h → 31d promotion).
     - Preserve `X-SessionID` header when `session.session_key` is present.
6. **Flush passive cookies (`lf_woc`, `lf_wop`):**
   - For each `(name, (value, max_age))` remaining in `request._queued_cookies`: call `response.set_cookie(name, value, max_age=max_age, expires=cookie_date(time.time() + max_age), domain=settings.SESSION_COOKIE_DOMAIN, path='/', secure=settings.SESSION_COOKIE_SECURE or None, httponly=True)`.
   - For each `name` in `request._deleted_cookies`: call `response.delete_cookie(name, path='/', domain=settings.SESSION_COOKIE_DOMAIN)`.

**Explicit Trade-off — Single-Page Bounce:**
A first-time visitor who sees a 30-day capped ad on Page 1, leaves without making a second request within 48 hours, and returns 3+ days later loses that single-page cap because the initial ad AJAX session starts on the 48-hour probation tier. This is accepted intentionally so single-page JS-executing headless tabs expire in 48 hours instead of entering the 31-day table. Returning multi-page visitors are promoted to 31 days automatically on Page 2 via `needs_promotion` (even on a passive `GET` where `session.modified` is `False`), and remain read-only on subsequent passive `GET`s.

### 3.5 Passive `GET` Flag Cookies (`le_francais/session_flags.py`) & EU Cookie Notice

Create `le_francais/session_flags.py` as a single dependency-free helper module consumed by `conjugation/views.py`, `home/models.py`, `ads/views.py`, `ads/templatetags/ads.py`, and `le_francais/middleware.py`:

- **Cookie names:** `COOKIE_WAS_ON_CONJUGATIONS = 'lf_woc'`, `COOKIE_WAS_ON_PAGES = 'lf_wop'` (max age `2678400` = 31 days; `lf_wop` signed with `django.core.signing.dumps(payload, salt='lf_wop', compress=True)`).
- **Size cap for `lf_wop`:** Compact representation `{slug: [first_ts_int, last_ts_int_or_none, count_int]}`, capped to the **10 most recently visited** slugs sorted by `last_ts or first_ts` descending before signing. Keeps total cookie size well under **450 bytes** (including ~90-byte timestamp + HMAC signature). Invalid or tampered `BadSignature` degrades safely to `{}`.
- **Write helpers:**
  - Both write helpers call `ensure_session_loaded_if_cookie(session)` before checking `session._loaded_from_db` so returning cookie-backed sessions update `request.session` directly without falling back to cookies.
  - `mark_was_on_conjugations(request)` (called by `conjugation/views.py:281`): if `is_auth_session` or `session._loaded_from_db`, sets `request.session['was_on_conjugations'] = True` (only if not already `True`); else queues `lf_woc = '1'` in `request._queued_cookies` (and removes `'lf_woc'` from `request._deleted_cookies`).
  - `mark_was_on_page(request, page_slug)` (called by `home/models.py:82`): if `is_auth_session` or `session._loaded_from_db`, updates `request.session['was_on_pages']` as today; else merges into current `get_was_on_pages(request)`, trims to top 10 recent slugs, signs, and queues `lf_wop` in `request._queued_cookies`.
- **Same-request visibility read helpers:**
  - `get_was_on_conjugations(request)` and `get_was_on_pages(request)` (called by `ads/views.py:237` and `ads/templatetags/ads.py:87`) call `ensure_session_loaded_if_cookie(session)` first, then merge three sources in order:
    1. Loaded or modified `request.session` (only if `session._loaded_from_db` or `session.modified` — never triggering a DB load for cookie-less requests),
    2. Incoming `request.COOKIES` (skipping names in `request._deleted_cookies`),
    3. In-flight `request._queued_cookies` (so `ads/templatetags/ads.py` rendered later in the same HTML `GET` sees flags queued by `home/models.py` or `conjugation/views.py`).
  - `get_was_on_pages` expands compact integer timestamps back into `{'first_time': iso_utc, 'last_time': iso_utc_or_none, 'count': n}` so `ads/views.py:242` `isoparse(...)` works without change.
- **Fold-in & cleanup:** `fold_queued_flags_into_session(request)` calls `ensure_session_loaded_if_cookie(session)`, merges any present `lf_woc` / `lf_wop` data into `request.session`, pops them from `request._queued_cookies`, and **only** adds `'lf_woc'` or `'lf_wop'` to `request._deleted_cookies` when that cookie name is actually present in `request.COOKIES` (avoiding redundant `Max-Age=0` headers on routine logins and saves).
- **EU Cookie Notice (`home/templates/base.html:260`):**
  - Update template condition to:
    `{% if not country_code in 'RU,KZ,GE,UA,BY' and not request.session.session_key and not request.COOKIES.lf_cookie_notice %}`
  - Set `document.cookie = 'lf_cookie_notice=1; path=/; max-age=2678400; SameSite=Lax';` in JS when showing and dismissing `#cookiesMessage` so an EU visitor landing on `/conjugaison/aller/` gets a site-wide 31-day cookie and does not see the banner again on `/` or `/grammaire/`.

### 3.6 Batched Session Cleanup (`ads/management/commands/ads_clean_sessions.py` & `bin/cull_logs.sh`)

Rewrite `ads/management/commands/ads_clean_sessions.py` with options `--batch-size` (default `10000`), `--anon-hours` (default `48`), `--sleep-ms` (default `0`, optional inter-batch pause in milliseconds so the initial ~280-batch production purge does not outpace PostgreSQL WAL checkpoint recycling), and `--dry-run`:

1. **Phase 1 — Expired sessions (`expire_date < now`):**
   - Loop fetching up to `batch_size` primary keys:
     `pks = list(Session.objects.filter(expire_date__lt=now).values_list('session_key', flat=True)[:batch_size])`
   - In non-dry-run mode, delete via `Session.objects.filter(session_key__in=pks).delete()` in short transactions (one per batch).
   - Call `django.db.reset_queries()` after every batch, and if `sleep_ms > 0`, sleep `sleep_ms / 1000.0` seconds.
2. **Phase 2 — Stale anonymous sessions (`user_id IS NULL` and `last_activity < now - timedelta(hours=anon_hours)`):**
   - Stream using keyset pagination (`session_key > last_key ORDER BY session_key LIMIT batch_size`) with `.values_list('session_key', 'session_data')` (no full ORM model instances):
     - Decode `data = store.decode(raw_data)` (treat corrupt/undecodable rows as `{}`).
     - Snapshot `before = copy.deepcopy(data)` and run `clear_session_data(data)` (`ads/utils.py`) to prune expired `ads_labels` (>1d) and `ads_cappings` (>31d).
     - If `not data.get('ads_cappings')` (never had cappings, or pruning emptied them): append `session_key` to `to_delete`.
     - Else if `data != before` (expired entries removed while active `ads_cappings` remain): append `(session_key, store.encode(data))` to `to_update`.
   - Guard batch-delete with `if to_delete:`: `Session.objects.filter(session_key__in=to_delete).delete()`.
   - Guard batch-update with `if to_update:` (avoiding SQL syntax errors from empty `VALUES %s`) and execute via `psycopg2.extras.execute_values` parameterized SQL:
     ```sql
     UPDATE user_sessions_session AS s
        SET session_data = v.session_data
       FROM (VALUES %s) AS v(session_key, session_data)
      WHERE s.session_key = v.session_key
     ```
     This bypasses `Model.save()` so `Session.last_activity` (`auto_now=True`) is **never** bumped when pruning retained rows.
   - Call `django.db.reset_queries()` after every batch (and `time.sleep(sleep_ms / 1000.0)` when `sleep_ms > 0`) so RAM stays flat (~20 MB on Render's 512 MB `starter` cron container even if run with `DEBUG=True`).
3. **`bin/cull_logs.sh` (preserve Unix `LF` `\n` line endings):**
   - Replace `/app/.heroku/python/bin/python3 /app/manage.py clearsessions` with `/app/.heroku/python/bin/python3 /app/manage.py ads_clean_sessions` (followed by existing `cull_logs 30`). Render's cron job `le-francais-cron-clearsessions` invokes `bash bin/cull_logs.sh`, so no Render cron command change is needed.

---

## 4. Testing Strategy

Add comprehensive unit and integration tests (run via Micromamba with `python manage.py test`):

1. **`HealthCheckMiddleware`:**
   - `GET /healthz`, `GET /healthz/`, and `HEAD /healthz/` return `200`, `Cache-Control: no-store`, `0` DB queries, and `0` `Session` rows even with `SECURE_SSL_REDIRECT=True`, `Host: 10.0.0.5:10000` (not in `ALLOWED_HOSTS`), and `Host: hidden-refuge-27954.onrender.com`.
2. **Settings & Passive `GET` Laziness:**
   - Assert `SESSION_SAVE_EVERY_REQUEST is False` and `CSRF_USE_SESSIONS is False`.
   - Anonymous `GET` to homepage / Wagtail page / `/conjugaison/...` creates `0` `Session` rows, sets no `sessionid` cookie, and still resolves `request.session['geoip']` and `request.session['request_ips']` in memory.
3. **Dead Cookie Cleanup & No Eager Insert on Expired Cookie:**
   - Request with a non-existent or expired `sessionid` cookie does **not** insert a new `Session` row and returns `Set-Cookie: sessionid=""; Max-Age=0` (with `.le-francais.online` domain on `.online` requests).
4. **Stateless Routes & Bot Guard:**
   - `POST /listen_request/` and `/api/auth/*` create `0` anonymous `Session` rows (while `/api/auth/login/` still returns a valid authenticated user `session_key`).
   - `SemrushBot`, `GPTBot`, `UptimeRobot/2.0`, `Go-http-client/1.1`, and `python-requests/2.28.2` do not create anonymous `Session` rows even if a view writes session state; empty `User-Agent` passive `GET`s create `0` DB rows while empty-UA password-reset / auth flows succeed.
   - Real consumer Android UA containing `Cubot` is **not** classified as a bot and can create a session normally.
5. **Ephemeral Keys Across Auth Lifecycle, `logout()`, Cached GeoIP & 15-Minute Refresh:**
   - Returning `sessionid` cookie reuses cached `geoip` inside `GeoIpSessionMiddleware` before `request.user` (`SimpleLazyObject`) is evaluated (`ensure_loaded_if_cookie`).
   - `geoip` and `request_ips` survive `django.contrib.auth.login()` (`cycle_key()` / `flush()`) and are persisted in `session_data` on save.
   - Silent `django.contrib.auth.logout()` (`session.flush()` with no flash message) deletes the `sessionid` cookie and inserts `0` DB rows; `logout()` followed by a flash message creates a **48-hour anonymous** session (does not leak 31-day authenticated status).
   - Authenticated request inside the 15-minute window with unchanged IP/headers does not rewrite the DB; changing IP or `request_ips` inside the 15-minute window saves immediately (`_auth_meta_changed`); advancing `last_activity` past 15 minutes triggers both DB `save()` and `Set-Cookie` with 31-day `max_age`.
6. **Anonymous 48h → 31d Tiered Promotion:**
   - First `/ads/*` AJAX impression with no cookie creates a `Session` row with ~48h `expire_date` and 48h `Set-Cookie` `max_age`.
   - Second request (passive `GET`, `session.modified == False`) presenting that `sessionid` cookie promotes both Postgres `expire_date` and `Set-Cookie` `max_age` to **31 days** once.
   - Third request (passive `GET` after promotion) performs `0` DB writes and emits no `Set-Cookie`.
7. **Passive Flag Cookies (`lf_woc`, `lf_wop`) & EU Banner:**
   - Visiting `/conjugaison/...` or a `set_was_on_page_cookie=True` Wagtail page queues `lf_woc` / signed `lf_wop` without creating a DB session; `get_was_on_conjugations` / `get_was_on_pages` see queued flags in the **same** request; `lf_wop` caps at 10 most recent slugs (<450 bytes); corrupt `lf_wop` degrades safely to `{}`.
   - Folding `lf_woc`/`lf_wop` into a saved ad session writes them to `request.session`, emits `delete_cookie` **only** when those cookies were present in `request.COOKIES`, and emits zero redundant `Max-Age=0` headers when absent.
   - `base.html` suppresses `#cookiesMessage` when `lf_cookie_notice=1` is present and writes `path=/; max-age=2678400; SameSite=Lax` in JS.
8. **`ads_clean_sessions` Management Command & `bin/cull_logs.sh`:**
   - Deletes expired sessions in batches; deletes >48h anonymous sessions with no `ads_cappings` or only expired `ads_cappings`; preserves authenticated sessions and <48h anonymous sessions; prunes expired `ads_labels`/`ads_cappings` on retained >48h ad-capped rows **without** modifying `last_activity`; handles empty `to_update` cleanly (`if to_update:`); `--dry-run` mutates `0` rows; `--sleep-ms` throttles between batches.
   - `bin/cull_logs.sh` uses Unix `LF` (`\n`, zero `\r`) and invokes `ads_clean_sessions` + `cull_logs 30`.

---

## 5. Production Rollout & Post-Purge Runbook

1. **Deploy & Verify `/healthz/`:**
   - Deploy `fix/session-bloat-and-healthcheck` (merged to `render`) to `hidden-refuge-27954`.
   - Verify `https://www.le-francais.online/healthz/` and `https://www.le-francais.ru/healthz/` return `200 OK` (`ok`) with no `Set-Cookie` header.
   - In Render Dashboard (`hidden-refuge-27954` → Settings), set **Health Check Path** to `/healthz/`.
2. **Purge Existing ~2.8M Orphan Rows:**
   - Run `/app/.heroku/python/bin/python3 /app/manage.py ads_clean_sessions --dry-run` on Render shell to confirm deletion counts.
   - Run `/app/.heroku/python/bin/python3 /app/manage.py ads_clean_sessions --sleep-ms 50` (deletes in `10,000`-row batches with ~20 MB RAM, no long locks, and gentle WAL pacing so checkpoint recycling keeps up).
3. **Online Vacuum & B-Tree Index Compaction (Zero Downtime, PostgreSQL 15):**
   - Run on `le-francais-database` (`dpg-cg5l6cvdvk4pls5mu300-a`):
     ```sql
     VACUUM (ANALYZE) user_sessions_session;
     REINDEX TABLE CONCURRENTLY user_sessions_session;
     ```
   - Running standard non-blocking `VACUUM (ANALYZE)` (not `VACUUM FULL`) **before** `REINDEX TABLE CONCURRENTLY` clears the ~2.8M dead heap tuple TIDs first so PostgreSQL 15's `REINDEX TABLE CONCURRENTLY` builds compact few-MB B-tree indexes (`pkey`, `expire_date`, `user_id`) in a single pass without indexing dead pointers and without taking an exclusive lock, immediately freeing shared-buffer RAM in Render Postgres.
