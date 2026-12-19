# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import datetime
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model, login, logout
from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponse
from django.test import Client, RequestFactory, TestCase, override_settings
from django.utils import timezone
from django.utils.functional import SimpleLazyObject
from user_sessions.models import Session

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
            'Mozilla/5.0 (compatible; SemrushBot/7~bl; +http://www.semrush.com/bot.html)',
            'Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; GPTBot/1.4)',
            'Mozilla/5.0+(compatible; UptimeRobot/2.0; http://www.uptimerobot.com/)',
            'Go-http-client/1.1',
            'python-requests/2.28.2',
        ):
            _req, resp = self._run_request(path='/', ua=bot_ua, view_fn=mutate_view)
            self.assertNotIn(settings.SESSION_COOKIE_NAME, resp.cookies)
        self.assertEqual(Session.objects.count(), 0)

        # Empty UA passive GET creates 0 DB sessions under lazy sessions
        _req, resp = self._run_request(path='/', ua='')
        self.assertNotIn(settings.SESSION_COOKIE_NAME, resp.cookies)
        self.assertEqual(Session.objects.count(), 0)

        # Real consumer handset containing 'cubot' must NOT be blocked
        _req, resp = self._run_request(path='/', ua=CUBOT_UA, view_fn=mutate_view)
        self.assertIn(settings.SESSION_COOKIE_NAME, resp.cookies)
        self.assertEqual(Session.objects.count(), 1)

    def test_robots_txt_full_stack_empty_ua_creates_zero_sessions_and_no_cookie(self):
        client = Client()
        resp = client.get(
            '/robots.txt',
            HTTP_USER_AGENT='',
            HTTP_HOST='www.le-francais.online',
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Session.objects.count(), 0)
        self.assertNotIn(settings.SESSION_COOKIE_NAME, resp.cookies)

    def test_cookieless_geoip_middleware_leaves_lazy_user_unevaluated_and_omits_vary_cookie(self):
        lazy_evaluated = []

        def _get_lazy_user():
            lazy_evaluated.append(True)
            return AnonymousUser()

        req, resp = self._run_request('/', user=SimpleLazyObject(_get_lazy_user))
        self.assertEqual(lazy_evaluated, [])
        self.assertFalse(req.session.accessed)
        self.assertNotIn('Cookie', resp.get('Vary', ''))
        self.assertEqual(Session.objects.count(), 0)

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
        # 7. >48h anon with corrupt non-base64 session_data -> deleted cleanly via C fast-path (also forces > batch_size=2 dense-page chunking)
        Session.objects.create(
            session_key='sess_anon_corrupt_b64',
            session_data='!!!not-valid-base64!!!',
            expire_date=now + datetime.timedelta(days=20),
            user=None,
            ip='127.0.0.1',
            user_agent=CHROME_UA,
        )
        Session.objects.filter(session_key='sess_anon_corrupt_b64').update(
            last_activity=now - datetime.timedelta(hours=65)
        )

        # Dry run mutates 0 rows, emits progress, and does not double-count expired rows in Phase 2
        out_dry = StringIO()
        call_command('ads_clean_sessions', '--batch-size', '2', '--dry-run', stdout=out_dry)
        self.assertEqual(Session.objects.count(), 7)
        dry_output = out_dry.getvalue()
        self.assertIn('[Phase 1]', dry_output)
        self.assertIn('[Phase 2]', dry_output)
        self.assertIn(
            '[DRY-RUN] expired_deleted=1 anon_scanned=4 anon_deleted=3 anon_pruned=1',
            dry_output,
        )

        # Real run with small batch size=2 (exercises >batch_size dense-page chunking)
        out = StringIO()
        call_command('ads_clean_sessions', '--batch-size', '2', '--anon-hours', '48', '--sleep-ms', '0', stdout=out)
        self.assertIn('[DONE] expired_deleted=1 anon_scanned=4 anon_deleted=3 anon_pruned=1', out.getvalue())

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

    def test_legacy_custom_session_store_hmac_salt_decodes_rehashes_and_survives_cleanup(self):
        LegacyStore = type(str('CustomSessionStore'), (UserSessionStore,), {})
        legacy_store = LegacyStore()
        now = timezone.now()
        recent_iso = (now - datetime.timedelta(days=1)).isoformat()

        auth_key = 'legacy_auth_session_key_123456'
        auth_encoded = legacy_store.encode({
            '_auth_user_id': str(self.user.pk),
            '_auth_user_backend': 'django.contrib.auth.backends.ModelBackend',
            '_auth_user_hash': self.user.get_session_auth_hash(),
        })
        Session.objects.create(
            session_key=auth_key,
            session_data=auth_encoded,
            expire_date=now + datetime.timedelta(days=29),
            user=self.user,
            ip='8.8.8.8',
            user_agent=CHROME_UA,
        )

        anon_key = 'legacy_anon_caps_session_12345'
        anon_encoded = legacy_store.encode({
            'ads_cappings': {
                'Promo': {
                    'first_time': recent_iso,
                    'last_time': recent_iso,
                    'times': [recent_iso],
                }
            },
        })
        Session.objects.create(
            session_key=anon_key,
            session_data=anon_encoded,
            expire_date=now + datetime.timedelta(days=28),
            user=None,
            ip='8.8.8.8',
            user_agent=CHROME_UA,
        )
        Session.objects.filter(session_key=anon_key).update(
            last_activity=now - datetime.timedelta(days=3)
        )

        # Canonical Session.get_decoded() fails before rehash
        self.assertEqual(Session.objects.get(session_key=auth_key).get_decoded(), {})

        # CustomSessionMiddleware decodes the legacy auth session and transparently rehashes it
        mw = CustomSessionMiddleware()
        req = RequestFactory().get('/', HTTP_USER_AGENT=CHROME_UA, REMOTE_ADDR='8.8.8.8')
        req.COOKIES[settings.SESSION_COOKIE_NAME] = auth_key
        mw.process_request(req)
        req.session.ensure_loaded_if_cookie()
        self.assertEqual(req.session.get('_auth_user_id'), str(self.user.pk))
        req.user = self.user
        resp = mw.process_response(req, HttpResponse('ok'))
        self.assertIn(settings.SESSION_COOKIE_NAME, resp.cookies)
        self.assertEqual(
            Session.objects.get(session_key=auth_key).get_decoded().get('_auth_user_id'),
            str(self.user.pk),
        )

        # ads_clean_sessions preserves and re-encodes legacy >48h anon ads_cappings row
        out = StringIO()
        call_command('ads_clean_sessions', '--batch-size', '10', '--anon-hours', '48', stdout=out)
        self.assertTrue(Session.objects.filter(session_key=anon_key).exists())
        self.assertIn(
            'Promo',
            Session.objects.get(session_key=anon_key).get_decoded().get('ads_cappings', {}),
        )
