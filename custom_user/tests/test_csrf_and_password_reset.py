# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import re
from urllib.parse import parse_qs, urlparse

from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse
from user_sessions.models import Session
from wagtail.core.models import Page, Site

from custom_user.views import csrf_failure_view

User = get_user_model()


def _extract_csrf_token(html):
    match = re.search(
        r'name=["\']csrfmiddlewaretoken["\']\s+value=["\']([A-Za-z0-9]+)["\']',
        html,
    )
    if not match:
        match = re.search(
            r'value=["\']([A-Za-z0-9]+)["\']\s+name=["\']csrfmiddlewaretoken["\']',
            html,
        )
    return match.group(1) if match else None


def _extract_reset_path(email_body):
    match = re.search(r'https?://[^/\s]+(/accounts/password/reset/key/[^\s]+)', email_body)
    return match.group(1) if match else None


@override_settings(STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class PasswordResetAndCsrfTests(TestCase):
    def setUp(self):
        if not Site.objects.exists():
            root = Page.add_root(title='Root', slug='root')
            home = root.add_child(instance=Page(title='Home', slug='home', live=True))
            Site.objects.create(
                hostname='www.le-francais.online',
                port=80,
                root_page=home,
                is_default_site=True,
            )
        self.user = User.objects.create_user(
            username='reset_tester',
            email='reset_tester@example.com',
            password='OldPassword123!',
        )
        EmailAddress.objects.create(
            user=self.user,
            email=self.user.email,
            verified=True,
            primary=True,
        )
        self.host = 'www.le-francais.online'

    def _request_reset_key_url(self, client, email):
        mail.outbox = []
        resp = client.post(
            reverse('account_reset_password'),
            {'email': email},
            HTTP_HOST=self.host,
            secure=True,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(mail.outbox, 'Expected password reset email to be sent')
        reset_path = _extract_reset_path(mail.outbox[0].body)
        self.assertIsNotNone(reset_path, 'Reset URL not found in email body')
        return reset_path

    def test_password_reset_auto_logs_in_verified_user(self):
        client = Client()
        reset_path = self._request_reset_key_url(client, self.user.email)

        key_resp = client.get(reset_path, HTTP_HOST=self.host, secure=True)
        self.assertEqual(key_resp.status_code, 302)
        set_pw_path = key_resp['Location']

        form_resp = client.get(set_pw_path, HTTP_HOST=self.host, secure=True)
        self.assertEqual(form_resp.status_code, 200)

        post_resp = client.post(
            set_pw_path,
            {
                'password1': 'NewStrongPass456!',
                'password2': 'NewStrongPass456!',
                'action': 'change password',
            },
            HTTP_HOST=self.host,
            secure=True,
        )
        self.assertEqual(post_resp.status_code, 302)
        self.assertEqual(post_resp['Location'], '/')
        session_obj = Session.objects.get(session_key=client.cookies['sessionid'].value)
        self.assertEqual(session_obj.user_id, self.user.pk)
        followup = client.get(reverse('account_login'), HTTP_HOST=self.host, secure=True)
        self.assertEqual(followup.status_code, 302)
        self.assertEqual(followup['Location'], '/')

    def test_password_reset_verifies_and_logs_in_legacy_single_email_user(self):
        legacy_user = User.objects.create_user(
            username='legacy_single',
            email='legacy_single@example.com',
            password='OldPassword123!',
        )
        self.assertFalse(EmailAddress.objects.filter(user=legacy_user).exists())

        client = Client()
        reset_path = self._request_reset_key_url(client, legacy_user.email)
        key_resp = client.get(reset_path, HTTP_HOST=self.host, secure=True)
        self.assertEqual(key_resp.status_code, 302)
        set_pw_path = key_resp['Location']

        post_resp = client.post(
            set_pw_path,
            {
                'password1': 'NewStrongPass456!',
                'password2': 'NewStrongPass456!',
            },
            HTTP_HOST=self.host,
            secure=True,
        )
        self.assertEqual(post_resp.status_code, 302)
        self.assertEqual(post_resp['Location'], '/')
        session_obj = Session.objects.get(session_key=client.cookies['sessionid'].value)
        self.assertEqual(session_obj.user_id, legacy_user.pk)
        ea = EmailAddress.objects.get(user=legacy_user, email__iexact=legacy_user.email)
        self.assertTrue(ea.verified)

    def test_password_reset_does_not_auto_verify_ambiguous_multi_email_user(self):
        multi_user = User.objects.create_user(
            username='multi_unverified',
            email='primary_unverified@example.com',
            password='OldPassword123!',
        )
        EmailAddress.objects.create(
            user=multi_user,
            email='primary_unverified@example.com',
            verified=False,
            primary=True,
        )
        EmailAddress.objects.create(
            user=multi_user,
            email='secondary_unverified@example.com',
            verified=False,
            primary=False,
        )

        client = Client()
        reset_path = self._request_reset_key_url(client, 'secondary_unverified@example.com')
        key_resp = client.get(reset_path, HTTP_HOST=self.host, secure=True)
        self.assertEqual(key_resp.status_code, 302)
        set_pw_path = key_resp['Location']

        post_resp = client.post(
            set_pw_path,
            {
                'password1': 'NewStrongPass456!',
                'password2': 'NewStrongPass456!',
            },
            HTTP_HOST=self.host,
            secure=True,
        )
        self.assertEqual(post_resp.status_code, 302)
        self.assertFalse(
            EmailAddress.objects.filter(user=multi_user, verified=True).exists()
        )
        session_obj = Session.objects.get(session_key=client.cookies['sessionid'].value)
        self.assertIsNone(session_obj.user_id)

    def test_auth_and_login_modal_views_emit_never_cache_headers(self):
        client = Client()
        reset_path = self._request_reset_key_url(client, self.user.email)
        key_resp = client.get(reset_path, HTTP_HOST=self.host, secure=True)
        set_pw_path = key_resp['Location']

        paths = [
            reverse('account_login'),
            reverse('account_signup'),
            reverse('account_reset_password'),
            set_pw_path,
            reverse('modal:download_login_required'),
            reverse('modal:simple_login_required'),
        ]
        for path in paths:
            resp = client.get(path, HTTP_HOST=self.host, secure=True)
            self.assertEqual(resp.status_code, 200, msg=path)
            cache_control = resp.get('Cache-Control', '').lower()
            self.assertIn('no-cache', cache_control, msg=path)
            self.assertIn('no-store', cache_control, msg=path)

    def test_duplicate_login_post_after_csrf_rotation_redirects_authenticated_user(self):
        client = Client(enforce_csrf_checks=True)
        next_path = '/lecons_b2/season_1/lecon-61/'
        login_url = reverse('account_login') + '?next=' + next_path
        referer = 'https://{0}{1}'.format(self.host, login_url)

        get_resp = client.get(login_url, HTTP_HOST=self.host, secure=True)
        self.assertEqual(get_resp.status_code, 200)
        stale_token = _extract_csrf_token(get_resp.content.decode('utf-8'))
        self.assertIsNotNone(stale_token)

        first_post = client.post(
            reverse('account_login'),
            {
                'csrfmiddlewaretoken': stale_token,
                'login': self.user.email,
                'password': 'OldPassword123!',
                'next': next_path,
            },
            HTTP_HOST=self.host,
            HTTP_REFERER=referer,
            secure=True,
        )
        self.assertEqual(first_post.status_code, 302)
        self.assertEqual(first_post['Location'], next_path)
        rotated_cookie = client.cookies['csrftoken'].value
        self.assertNotEqual(rotated_cookie, stale_token)

        second_post = client.post(
            reverse('account_login'),
            {
                'csrfmiddlewaretoken': stale_token,
                'login': self.user.email,
                'password': 'OldPassword123!',
                'next': next_path,
            },
            HTTP_HOST=self.host,
            HTTP_REFERER=referer,
            secure=True,
        )
        self.assertEqual(second_post.status_code, 302)
        self.assertEqual(second_post['Location'], next_path)
        self.assertIn('no-store', second_post.get('Cache-Control', '').lower())

        unsafe_post = client.post(
            reverse('account_login'),
            {
                'csrfmiddlewaretoken': stale_token,
                'login': self.user.email,
                'password': 'OldPassword123!',
                'next': 'https://evil.example/phish',
            },
            HTTP_HOST=self.host,
            HTTP_REFERER=referer,
            secure=True,
        )
        self.assertEqual(unsafe_post.status_code, 302)
        self.assertEqual(unsafe_post['Location'], '/')

    @override_settings(DEBUG=False)
    def test_unauthenticated_stale_token_login_redirects_once_then_renders_403_csrf(self):
        client = Client(enforce_csrf_checks=True)
        cookie_token = 'a' * 32 + 'b' * 32
        stale_form_token = 'a' * 32 + 'c' * 32
        client.cookies['csrftoken'] = cookie_token

        next_path = '/forum/'
        referer = 'https://{0}{1}?next={2}'.format(
            self.host, reverse('account_login'), next_path
        )

        first_stale = client.post(
            reverse('account_login'),
            {
                'csrfmiddlewaretoken': stale_form_token,
                'login': self.user.email,
                'password': 'OldPassword123!',
                'next': next_path,
            },
            HTTP_HOST=self.host,
            HTTP_REFERER=referer,
            secure=True,
        )
        self.assertEqual(first_stale.status_code, 302)
        parsed = urlparse(first_stale['Location'])
        self.assertEqual(parsed.path, reverse('account_login'))
        qs = parse_qs(parsed.query)
        self.assertEqual(qs.get('csrf_retry'), ['1'])
        self.assertEqual(qs.get('next'), [next_path])

        refreshed = client.get(first_stale['Location'], HTTP_HOST=self.host, secure=True)
        self.assertEqual(refreshed.status_code, 200)
        self.assertContains(refreshed, 'Форма входа устарела')

        # Loop guard: if Referer already carries csrf_retry=1, render branded 403
        retry_referer = 'https://{0}{1}'.format(self.host, first_stale['Location'])
        second_stale = client.post(
            reverse('account_login'),
            {
                'csrfmiddlewaretoken': stale_form_token,
                'login': self.user.email,
                'password': 'OldPassword123!',
                'next': next_path,
            },
            HTTP_HOST=self.host,
            HTTP_REFERER=retry_referer,
            secure=True,
        )
        self.assertEqual(second_stale.status_code, 403)
        body = second_stale.content.decode('utf-8')
        self.assertIn('hat-logo.png', body)
        self.assertIn('Ошибка 403', body)
        self.assertIn('Обновить страницу', body)
        self.assertIn('href="/accounts/login/?next=/forum/"', body)
        self.assertIn('/forum/forum/30/', body)

        # AJAX POST must always return HTTP 403, never 302
        ajax_stale = client.post(
            reverse('account_login'),
            {
                'csrfmiddlewaretoken': stale_form_token,
                'login': self.user.email,
                'password': 'OldPassword123!',
            },
            HTTP_HOST=self.host,
            HTTP_REFERER=referer,
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            secure=True,
        )
        self.assertEqual(ajax_stale.status_code, 403)

        # Missing CSRF cookie must return HTTP 403 with cookie guidance
        no_cookie_client = Client(enforce_csrf_checks=True)
        no_cookie_resp = no_cookie_client.post(
            reverse('account_login'),
            {
                'csrfmiddlewaretoken': stale_form_token,
                'login': self.user.email,
                'password': 'OldPassword123!',
            },
            HTTP_HOST=self.host,
            HTTP_REFERER=referer,
            secure=True,
        )
        self.assertEqual(no_cookie_resp.status_code, 403)
        self.assertIn('cookie', no_cookie_resp.content.decode('utf-8').lower())

    @override_settings(DEBUG=False)
    def test_non_auth_csrf_failure_uses_safe_referer_refresh_link_and_fallback_without_site(self):
        client = Client(enforce_csrf_checks=True)
        client.cookies['csrftoken'] = 'a' * 32 + 'b' * 32
        referer = 'https://{0}/forum/topic/5973/?page=2'.format(self.host)

        resp = client.post(
            '/forum/post/move/processing/',
            {'csrfmiddlewaretoken': 'a' * 32 + 'c' * 32},
            HTTP_HOST=self.host,
            HTTP_REFERER=referer,
            secure=True,
        )
        self.assertEqual(resp.status_code, 403)
        body = resp.content.decode('utf-8')
        self.assertIn('hat-logo.png', body)
        self.assertIn('Обновить страницу', body)
        self.assertIn('href="{0}"'.format(referer), body)

        rf = RequestFactory()
        bare_req = rf.post('/forum/post/move/processing/', HTTP_HOST=self.host, secure=True)
        bare_resp = csrf_failure_view(bare_req, reason='CSRF token missing or incorrect.')
        self.assertEqual(bare_resp.status_code, 403)
        self.assertIn('Обновить страницу', bare_resp.content.decode('utf-8'))

    def test_static_csrf_scripts_sync_tokens_and_guard_double_submit(self):
        for path in ('home/static/js/csrf.js', 'home/static/js/csrf.min.js'):
            with open(path, encoding='utf-8') as f:
                content = f.read()
            self.assertIn('getCookie', content, msg=path)
            self.assertIn('csrftoken', content, msg=path)
            self.assertIn('syncFormCsrfTokens', content, msg=path)
            self.assertIn('pageshow', content, msg=path)
            self.assertIn('submit', content, msg=path)
            self.assertIn('data-csrf-submitting', content, msg=path)
