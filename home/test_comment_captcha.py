# -*- coding: utf-8 -*-
import json
import re
from unittest import mock

from captcha.models import CaptchaStore
from django.core import mail
from django.test import TestCase, override_settings
from django_comments.forms import CommentSecurityForm
from django_comments_xtd.conf import settings as xtd_settings
from django_comments_xtd.models import XtdComment
from wagtail.core.models import Page, Site

from custom_user.models import User
from home.models import ArticlePage, PageWithSidebar


@override_settings(
    COMMENTS_XTD_THREADED_EMAILS=False,
    COMMENTS_XTD_CONFIRM_EMAIL=True,
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage',
)
class CommentCaptchaIntegrationTests(TestCase):
    def setUp(self):
        # django_comments_xtd.conf.settings caches django.conf.settings once at first access
        # and does not react to @override_settings, so disable threaded emails directly.
        threaded_patcher = mock.patch.object(xtd_settings, 'COMMENTS_XTD_THREADED_EMAILS', False)
        threaded_patcher.start()
        self.addCleanup(threaded_patcher.stop)

        root = Page.get_first_root_node()
        if root is None:
            root = Page.add_root(title='Root', slug='root')
        self.home_page = PageWithSidebar(
            title='Home',
            slug='test-home-cap',
            is_nav_root=True,
            live=True,
        )
        root.add_child(instance=self.home_page)
        Site.objects.update_or_create(
            is_default_site=True,
            defaults={'hostname': 'testserver', 'port': 80, 'root_page': self.home_page},
        )
        self.article = ArticlePage(
            title='French Article',
            slug='french-article',
            allow_comments=True,
            without_sightbar=True,
            live=True,
        )
        self.home_page.add_child(instance=self.article)
        CaptchaStore.objects.all().delete()
        mail.outbox = []

    def _base_post_data(self, comment_text='Merci beaucoup!'):
        sec = CommentSecurityForm(self.article)
        return {
            'content_type': 'home.articlepage',
            'object_pk': str(self.article.pk),
            'timestamp': sec['timestamp'].value(),
            'security_hash': sec['security_hash'].value(),
            'honeypot': '',
            'reply_to': '0',
            'followup': '',
            'comment': comment_text,
            'next': '/comments/sent/',
        }

    def test_anonymous_get_renders_captcha_and_refresh_endpoint_works(self):
        resp = self.client.get(self.article.url)
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode('utf-8')
        self.assertIn('name="captcha_0"', html)
        self.assertIn('name="captcha_1"', html)
        self.assertEqual(CaptchaStore.objects.count(), 1)

        refresh = self.client.get('/captcha/refresh/', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(refresh.status_code, 200)
        payload = json.loads(refresh.content.decode('utf-8'))
        self.assertIn('key', payload)
        self.assertIn('image_url', payload)

    def test_authenticated_user_with_email_skips_captcha_render_and_posts_without_captcha(self):
        user = User.objects.create_user(
            username='loggedstudent',
            email='student@example.com',
            password='pw',
            first_name='Logged',
            last_name='Student',
        )
        self.client.force_login(user)

        get_resp = self.client.get(self.article.url)
        self.assertEqual(get_resp.status_code, 200)
        self.assertNotIn('name="captcha_0"', get_resp.content.decode('utf-8'))
        self.assertEqual(CaptchaStore.objects.count(), 0)

        data = self._base_post_data('Logged in comment')
        post_resp = self.client.post('/comments/post/', data)
        self.assertEqual(post_resp.status_code, 302)
        self.assertEqual(XtdComment.objects.filter(comment='Logged in comment').count(), 1)

        api_data = self._base_post_data('Logged in API comment')
        api_data.pop('honeypot', None)
        api_data['name'] = ''
        api_data['email'] = ''
        api_data['followup'] = False
        api_resp = self.client.post(
            '/comments/api/comment/',
            data=json.dumps(api_data),
            content_type='application/json',
        )
        self.assertEqual(api_resp.status_code, 201)
        self.assertEqual(XtdComment.objects.filter(comment='Logged in API comment').count(), 1)

    def test_authenticated_user_without_email_still_requires_captcha(self):
        user_no_email = User(username='noemailuser', email='')
        user_no_email.set_password('pw')
        user_no_email.save()
        self.client.force_login(user_no_email)

        get_resp = self.client.get(self.article.url)
        self.assertIn('name="captcha_0"', get_resp.content.decode('utf-8'))

        data = self._base_post_data('Sneaky comment')
        data['name'] = 'NoEmail'
        data['email'] = 'victim@example.org'
        post_resp = self.client.post('/comments/post/', data)
        self.assertEqual(post_resp.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(XtdComment.objects.count(), 0)

    def test_anonymous_post_and_api_rejected_without_valid_captcha_sending_zero_emails(self):
        data = self._base_post_data('Spam bot comment')
        data['name'] = 'Bot'
        data['email'] = 'victim@example.org'

        # Missing captcha on HTML endpoint
        resp_missing = self.client.post('/comments/post/', data)
        self.assertEqual(resp_missing.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)

        # Wrong captcha on HTML endpoint -> renders visible error text
        challenge_key = CaptchaStore.generate_key()
        bad_data = dict(data, captcha_0=challenge_key, captcha_1='WRONG')
        resp_wrong = self.client.post('/comments/post/', bad_data)
        self.assertEqual(resp_wrong.status_code, 200)
        self.assertIn('Неверный код с картинки', resp_wrong.content.decode('utf-8'))
        self.assertEqual(len(mail.outbox), 0)

        # Missing captcha on REST API endpoint -> HTTP 400 and zero emails
        api_data = dict(data, followup=False)
        api_data.pop('honeypot', None)
        api_resp = self.client.post(
            '/comments/api/comment/',
            data=json.dumps(api_data),
            content_type='application/json',
        )
        self.assertEqual(api_resp.status_code, 400)
        self.assertIn('captcha', api_resp.content.decode('utf-8'))
        self.assertEqual(len(mail.outbox), 0)

    def test_anonymous_preview_then_send_succeeds_with_fresh_captcha(self):
        key1 = CaptchaStore.generate_key()
        store1 = CaptchaStore.objects.get(hashkey=key1)

        preview_data = self._base_post_data('Human previewed comment')
        preview_data.update({
            'name': 'Marie',
            'email': 'marie@example.org',
            'captcha_0': key1,
            'captcha_1': store1.response,
            'preview': 'preview',
        })
        preview_resp = self.client.post('/comments/post/', preview_data)
        self.assertEqual(preview_resp.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)

        html = preview_resp.content.decode('utf-8')
        match = re.search(r'name="captcha_0"\s+value="([0-9a-f]+)"', html)
        self.assertIsNotNone(match)
        key2 = match.group(1)
        self.assertNotEqual(key1, key2)
        store2 = CaptchaStore.objects.get(hashkey=key2)

        send_data = self._base_post_data('Human previewed comment')
        send_data.update({
            'name': 'Marie',
            'email': 'marie@example.org',
            'captcha_0': key2,
            'captcha_1': store2.response,
            'post': 'send',
        })
        send_resp = self.client.post('/comments/post/', send_data)
        self.assertEqual(send_resp.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['marie@example.org'])
