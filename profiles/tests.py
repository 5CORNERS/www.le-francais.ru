# -*- coding: utf-8 -*-
from __future__ import unicode_literals

from unittest.mock import MagicMock, patch

from django.http import Http404
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import resolve, reverse
from wagtail.core.models import Page, Site

from custom_user.models import User
from log_errors.models import ExceptionLog


@override_settings(STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class ForumUserViewTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.rf = RequestFactory()
        root_page = Page.objects.first() or Page.add_root(title='Root', slug='root')
        Site.objects.update_or_create(
            is_default_site=True,
            defaults={
                'hostname': 'www.le-francais.online',
                'port': 80,
                'root_page': root_page,
            },
        )
        self.user = User.objects.create_user(
            username='Алексей Греков',
            email='alexey.grekov@example.com',
            password='password123',
        )

    def test_nonexistent_username_returns_404_and_no_exception_log(self):
        before_count = ExceptionLog.objects.count()
        response = self.client.get(
            '/forum/users/nonexistent_bot_user_xyz/',
            HTTP_HOST='www.le-francais.online',
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(ExceptionLog.objects.count(), before_count)

    def test_unique_case_insensitive_match_redirects_301_preserving_query_string(self):
        before_count = ExceptionLog.objects.count()
        lower_url = '/forum/users/%D0%B0%D0%BB%D0%B5%D0%BA%D1%81%D0%B5%D0%B9%20%D0%B3%D1%80%D0%B5%D0%BA%D0%BE%D0%B2/'
        expected_url = '/forum/users/%D0%90%D0%BB%D0%B5%D0%BA%D1%81%D0%B5%D0%B9%20%D0%93%D1%80%D0%B5%D0%BA%D0%BE%D0%B2/'

        resp = self.client.get(lower_url, HTTP_HOST='www.le-francais.online')
        self.assertEqual(resp.status_code, 301)
        self.assertEqual(resp['Location'], expected_url)

        resp_qs = self.client.get(lower_url + '?foo=1', HTTP_HOST='www.le-francais.online')
        self.assertEqual(resp_qs.status_code, 301)
        self.assertEqual(resp_qs['Location'], expected_url + '?foo=1')
        self.assertEqual(ExceptionLog.objects.count(), before_count)

    def test_ambiguous_case_insensitive_match_raises_404(self):
        from profiles.views import ForumUserView

        req = self.rf.get('/forum/users/alex/', HTTP_HOST='www.le-francais.online')
        exact_qs = MagicMock()
        exact_qs.first.return_value = None
        dup1 = MagicMock(username='Alex')
        dup2 = MagicMock(username='ALEX')

        def fake_filter(**kwargs):
            if 'username' in kwargs:
                return exact_qs
            if 'username__iexact' in kwargs:
                return [dup1, dup2]
            return []

        with patch('profiles.views.User.objects.filter', side_effect=fake_filter):
            with self.assertRaises(Http404):
                ForumUserView.as_view()(req, username='alex')

    def test_exact_username_resolves_to_forum_user_view_and_sets_target_user(self):
        from profiles.views import ForumUserView

        match = resolve('/forum/users/Алексей Греков/')
        self.assertIs(match.func.view_class, ForumUserView)

        req = self.rf.get(
            '/forum/users/%D0%90%D0%BB%D0%B5%D0%BA%D1%81%D0%B5%D0%B9%20%D0%93%D1%80%D0%B5%D0%BA%D0%BE%D0%B2/',
            HTTP_HOST='www.le-francais.online',
        )
        req.user = self.user
        response = ForumUserView.as_view()(req, username='Алексей Греков')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context_data['target_user'], self.user)

    def test_pybb_user_reverse_still_works(self):
        url = reverse('pybb:user', kwargs={'username': 'Алексей Греков'})
        self.assertEqual(
            url,
            '/forum/users/%D0%90%D0%BB%D0%B5%D0%BA%D1%81%D0%B5%D0%B9%20%D0%93%D1%80%D0%B5%D0%BA%D0%BE%D0%B2/',
        )
