import datetime
import time

import geoip2.errors
from django.conf import settings
from django.contrib.gis.geoip2 import GeoIP2
from django.http import HttpResponsePermanentRedirect
from django.middleware import csrf
from django.utils import timezone
from django.utils.http import cookie_date
from django_session_header.middleware import SessionHeaderMixin
from user_sessions.middleware import SessionMiddleware
from ads.utils import clear_session_data as ads_clear_session_data

from home.consts import IP_HEADERS_LIST

try:
    from importlib import import_module
except ImportError:
    from django.utils.importlib import import_module

try:
    from django.utils.deprecation import MiddlewareMixin
except ImportError:
    class MiddlewareMixin(object):
        pass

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
        bases = (AdsMergingSessionStoreMixin, SessionHeaderMixin, engine.SessionStore)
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


class CustomSessionMiddleware(SessionHeaderMiddleware):
    def __init__(self, get_response=None):
        super(CustomSessionMiddleware, self).__init__(get_response)
        engine = import_module(settings.SESSION_ENGINE)
        self.CustomSessionStore = type(
            'CustomSessionStore',
            (AdsMergingSessionStoreMixin, engine.SessionStore),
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
        request.session['request_ips'] = {k:request.META.get(k, '') for k in IP_HEADERS_LIST}


class GeoIpSessionMiddleware(MiddlewareMixin):
    def process_request(self, request):
        # This method uses GeoLite2 data created by MaxMind, available from
        # https://www.maxmind.com
        now = timezone.now()
        ip = request.session.ip
        try:
            if 'geoip' in request.session and 'country_code' in request.session['geoip']:
                geoip_dict = request.session['geoip']
                last_check = datetime.datetime.fromisoformat(
                    geoip_dict['last_check'])
                last_check_ip = geoip_dict.get('last_check_ip', '')
                if (now - last_check).days > 1 or last_check_ip != ip:
                    g = GeoIP2()
                    geoip_dict['last_check'] = now.isoformat()
                    for k, v in g.city(ip).items():
                        geoip_dict[k] = v
                    request.session['geoip'] = {
                        'country_code': geoip_dict.get('country_code', ''),
                        'country_name': geoip_dict.get('country_name', ''),
                        'region': geoip_dict.get('region', ''),
                        'city': geoip_dict.get('city'),
                        'last_check': geoip_dict.get('last_check', ''),
                        'last_check_ip': ip
                    }
            else:
                g = GeoIP2()
                geoip_dict = {
                    'last_check': now.isoformat(),
                    'last_check_ip': ip,
                }
                for k, v in g.city(ip).items():
                    geoip_dict[k] = v
                request.session['geoip'] = geoip_dict

            user = request.user
            if user.is_authenticated and (
            user.country_code, user.city, user.region) != (
            geoip_dict['country_code'], geoip_dict['city'],
            geoip_dict['region']):
                user.country_code = geoip_dict['country_code']
                user.city = geoip_dict['city']
                user.country_name = geoip_dict['country_name']
                user.region = geoip_dict['region']
                user.save(update_fields=['country_code','city','country_name','region'])
        except geoip2.errors.AddressNotFoundError:
            geoip_dict = {
                'last_check': now.isoformat(),
                'last_check_ip': ip,
            }
            request.session['geoip'] = geoip_dict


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