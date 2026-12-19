import base64
import datetime
import logging
import re
import time

import geoip2.errors
from django.conf import settings
from django.contrib.gis.geoip2 import GeoIP2
from django.contrib.sessions.exceptions import SuspiciousSession
from django.core.exceptions import SuspiciousOperation
from django.http import HttpResponse, HttpResponsePermanentRedirect
from django.middleware import csrf
from django.utils import timezone
from django.utils.cache import patch_vary_headers
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.encoding import force_bytes, force_text
from django.utils.http import cookie_date
from django_session_header.middleware import SessionHeaderMixin
from user_sessions.middleware import SessionMiddleware
from ads.utils import clear_session_data as ads_clear_session_data

from home.consts import IP_HEADERS_LIST
from le_francais.session_flags import (
    fold_queued_flags_into_session,
    is_auth_session,
)

try:
    from importlib import import_module
except ImportError:
    from django.utils.importlib import import_module

try:
    from django.utils.deprecation import MiddlewareMixin
except ImportError:
    class MiddlewareMixin(object):
        pass


EPHEMERAL_KEYS = ('geoip', 'request_ips')
ANONYMOUS_SHORT_SESSION_AGE = 48 * 3600
AUTHENTICATED_REFRESH_INTERVAL = 15 * 60
PROMOTION_REMAINING_THRESHOLD = 25 * 86400
LEGACY_CUSTOM_SESSION_STORE_SALT = 'django.contrib.sessionsCustomSessionStore'


def decode_session_data_compat(store, session_data):
    """
    Decode session_data with store._hash() ('SessionStore' salt) first, falling
    back to 'CustomSessionStore' salt used by commit 8d996947.
    Returns (decoded_dict, used_legacy_salt).
    """
    try:
        encoded_data = base64.b64decode(force_bytes(session_data))
        hash_bytes, serialized = encoded_data.split(b':', 1)
        hash_str = hash_bytes.decode('ascii')
        expected_hash = store._hash(serialized)
        if constant_time_compare(hash_str, expected_hash):
            return store.serializer().loads(serialized), False
        legacy_hash = salted_hmac(LEGACY_CUSTOM_SESSION_STORE_SALT, serialized).hexdigest()
        if constant_time_compare(hash_str, legacy_hash):
            return store.serializer().loads(serialized), True
        raise SuspiciousSession('Session data corrupted')
    except Exception as exc:
        if isinstance(exc, SuspiciousOperation):
            logger = logging.getLogger('django.security.%s' % exc.__class__.__name__)
            logger.warning(force_text(exc))
        return {}, False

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


# This code is from
# https://github.com/ryanhiebert/django-session-header


class AdsMergingSessionStoreMixin(object):
    def save(self, must_create=False):
        if not must_create and self.session_key:
            from django.db import router, transaction
            from user_sessions.models import Session as UserSession
            from ads.utils import merge_ads_session_state

            session_data_dict = self._get_session(no_load=False)
            using = router.db_for_write(UserSession)
            with transaction.atomic(using=using):
                existing = (
                    UserSession.objects.using(using)
                    .select_for_update()
                    .filter(session_key=self.session_key)
                    .first()
                )
                if existing is not None:
                    try:
                        db_data = self.decode(existing.session_data)
                    except Exception:
                        db_data = {}
                    merge_ads_session_state(session_data_dict, db_data)
                    ads_clear_session_data(session_data_dict)
                return super(AdsMergingSessionStoreMixin, self).save(must_create=False)
        return super(AdsMergingSessionStoreMixin, self).save(must_create=must_create)


class SessionHeaderMiddleware(SessionMiddleware):
    def __init__(self, get_response=None):
        engine = import_module(settings.SESSION_ENGINE)
        super(SessionMiddleware, self).__init__(get_response)
        bases = (CustomSessionStoreMixin, AdsMergingSessionStoreMixin, SessionHeaderMixin, engine.SessionStore)
        self.SessionStore = type('SessionStore', bases, {})

    def process_request(self, request):
        super().process_request(request)
        sessionid = request.META.get(u'HTTP_X_SESSIONID')
        if sessionid:
            request.session = self.SessionStore(sessionid)
            request.session.csrf_exempt = True

    def process_response(self, request, response):
        response = super().process_response(request, response)
        if request.session.session_key:
            response['X-SessionID'] = request.session.session_key
        return response


class SessionHeaderMixin(object):
    def __init__(self, session_key=None):
        super(SessionHeaderMixin, self).__init__(session_key)
        self.csrf_exempt = False


class CsrfViewMiddleware(csrf.CsrfViewMiddleware):
    def process_view(self, request, *args, **kwargs):
        if not request.session.csrf_exempt:
            supr = super(CsrfViewMiddleware, self)
            return supr.process_view(request, *args, **kwargs)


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
        self._rehash_needed = False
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
        self._rehash_needed = False
        self._override_expiry_seconds = None

    def decode(self, session_data):
        data, used_legacy = decode_session_data_compat(self, session_data)
        if used_legacy:
            self._rehash_needed = True
        return data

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
        if self._session_key is None and not hasattr(self, '_session_cache'):
            self._session_cache = {}
        self._merging_ephemeral_for_save = True
        try:
            return super(CustomSessionStoreMixin, self).save(must_create=must_create)
        finally:
            self._merging_ephemeral_for_save = False


class CustomSessionMiddleware(SessionHeaderMiddleware):
    def __init__(self, get_response=None):
        super(CustomSessionMiddleware, self).__init__(get_response)
        engine = import_module(settings.SESSION_ENGINE)
        self.CustomSessionStore = type(
            'SessionStore',
            (CustomSessionStoreMixin, AdsMergingSessionStoreMixin, engine.SessionStore),
            {},
        )

    def process_request(self, request):
        super(SessionHeaderMiddleware, self).process_request(request)
        session_key = request.COOKIES.get(settings.SESSION_COOKIE_NAME, None)
        if request.META.get('HTTP_X_REAL_IP'):
            ip = request.META.get('HTTP_X_REAL_IP')
        elif request.META.get('HTTP_X_FORWARDED_FOR'):
            ip = request.META.get('HTTP_X_FORWARDED_FOR')
        # elif request.META.get('HTTP_CF_CONNECTING_IP'):
        #     ip = request.META.get('HTTP_CF_CONNECTING_IP')
        elif request.META.get('REMOTE_ADDR'):
            ip = request.META.get('REMOTE_ADDR')
        elif request.META.get('HTTP_X_FORWARDED'):
            ip = request.META.get('HTTP_X_FORWARDED')
        elif request.META.get('HTTP_CLIENT_IP'):
            ip = request.META.get('HTTP_CLIENT_IP')
        elif request.META.get('HTTP_FORWARDED_FOR'):
            ip = request.META.get('HTTP_FORWARDED_FOR')
        elif request.META.get('HTTP_FORWARDED'):
            ip = request.META.get('HTTP_FORWARDED')
        else:
            ip = 'UNKNOWN'
        ip = ip.split(',')[0]
        request.session = self.CustomSessionStore(
            ip=ip,
            user_agent=request.META.get('HTTP_USER_AGENT', ''),
            session_key=session_key
        )
        request.session['request_ips'] = {k: request.META.get(k, '') for k in IP_HEADERS_LIST}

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
            rehash_needed = bool(getattr(session, '_rehash_needed', False))
            should_save = bool(
                modified
                or auth_meta_changed
                or rehash_needed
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
            rehash_needed = bool(getattr(session, '_rehash_needed', False))
            should_save = bool((modified or needs_promotion or rehash_needed) and not session.is_empty())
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


class GeoIpSessionMiddleware(MiddlewareMixin):
    def process_request(self, request):
        # This method uses GeoLite2 data created by MaxMind, available from
        # https://www.maxmind.com
        if hasattr(request.session, 'ensure_loaded_if_cookie'):
            request.session.ensure_loaded_if_cookie()

        now = timezone.now()
        ip = request.session.ip
        try:
            cache = getattr(request.session, '_session_cache', None)
            cached_geoip = cache.get('geoip') if isinstance(cache, dict) else None
            geoip_dict = None
            if (
                getattr(request.session, '_loaded_from_db', False)
                and isinstance(cached_geoip, dict)
                and 'country_code' in cached_geoip
            ):
                last_check_raw = cached_geoip.get('last_check')
                last_check_ip = cached_geoip.get('last_check_ip', '')
                if last_check_raw:
                    last_check = datetime.datetime.fromisoformat(last_check_raw)
                    if (now - last_check).days < 1 and last_check_ip == ip:
                        geoip_dict = cached_geoip

            if geoip_dict is None:
                g = GeoIP2()
                city_data = g.city(ip)
                geoip_dict = {
                    'country_code': city_data.get('country_code', ''),
                    'country_name': city_data.get('country_name', ''),
                    'region': city_data.get('region', ''),
                    'city': city_data.get('city'),
                    'last_check': now.isoformat(),
                    'last_check_ip': ip,
                }
            request.session['geoip'] = geoip_dict

            if is_auth_session(request, request.session):
                user = request.user
                if user.is_authenticated and (
                    user.country_code, user.city, user.region
                ) != (
                    geoip_dict.get('country_code', ''),
                    geoip_dict.get('city'),
                    geoip_dict.get('region', ''),
                ):
                    user.country_code = geoip_dict.get('country_code', '')
                    user.city = geoip_dict.get('city')
                    user.country_name = geoip_dict.get('country_name', '')
                    user.region = geoip_dict.get('region', '')
                    user.save(update_fields=['country_code', 'city', 'country_name', 'region'])
        except geoip2.errors.AddressNotFoundError:
            geoip_dict = {
                'last_check': now.isoformat(),
                'last_check_ip': ip,
            }
            request.session['geoip'] = geoip_dict

        if (
            getattr(request.session, '_loaded_from_db', False)
            and is_auth_session(request, request.session)
            and hasattr(request.session, '_ephemeral')
            and request.session._ephemeral.get('request_ips') != getattr(request.session, '_db_request_ips', None)
        ):
            request.session._auth_meta_changed = True


class DualDomainMiddleware:
    REWRITABLE_CONTENT_TYPES = ('text/html', 'application/json', 'application/atom+xml')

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
            set_current_tld('online')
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
            new_url = "https://www.le-francais.online{}".format(request.get_full_path())
            return HttpResponsePermanentRedirect(new_url)
        return self.get_response(request)