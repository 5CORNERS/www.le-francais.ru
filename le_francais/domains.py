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


def is_ru_host(host):
    clean = normalize_host(host)
    return clean == RU_ROOT or clean.endswith('.' + RU_ROOT)


def set_current_tld(tld):
    _THREAD_STATE.active_tld = tld


def get_request_tld(request=None):
    if request is None:
        return getattr(_THREAD_STATE, 'active_tld', 'online')
    if getattr(request, 'active_tld', None) in ('online', 'ru'):
        return request.active_tld
    try:
        host = request.get_host()
    except Exception:
        host = request.META.get('HTTP_HOST', '')
    return 'ru' if is_ru_host(host) else 'online'


def get_portal_domain(tld='online'):
    return 'www.le-francais.online' if tld == 'online' else 'www.le-francais.ru'


def get_courses_domain(tld='online'):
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
