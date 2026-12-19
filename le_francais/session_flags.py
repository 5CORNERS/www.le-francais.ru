# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import datetime
import time

from dateutil.parser import isoparse
from django.core import signing
from django.utils import timezone
from django.utils.functional import SimpleLazyObject, empty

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
    if session is not None:
        if getattr(session, 'user_id', None) is not None:
            return True
        cache = getattr(session, '_session_cache', None)
        if isinstance(cache, dict) and cache.get('_auth_user_id'):
            return True
    user = getattr(request, 'user', None)
    if user is None:
        return False
    if (
        isinstance(user, SimpleLazyObject)
        and getattr(user, '_wrapped', None) is empty
        and session is not None
        and getattr(session, '_session_key', None) is None
        and not getattr(session, '_loaded_from_db', False)
    ):
        return False
    return bool(getattr(user, 'is_authenticated', False))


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
