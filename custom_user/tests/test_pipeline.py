from django.test import TestCase
from django.contrib.auth import get_user_model
from allauth.account.models import EmailAddress
from custom_user.pipeline import create_allauth_email

User = get_user_model()


class CreateAllauthEmailPipelineTests(TestCase):
    def test_creates_verified_email_for_new_user(self):
        user = User.objects.create_user(username='oauthnew', email='oauthnew@example.com', password='pw')
        create_allauth_email(backend=None, user=user, response={})
        ea = EmailAddress.objects.filter(user=user, email=user.email).first()
        self.assertIsNotNone(ea)
        self.assertTrue(ea.verified)
        self.assertTrue(ea.primary)

    def test_updates_existing_unverified_email_to_verified(self):
        user = User.objects.create_user(username='oauthexisting', email='oauthexisting@example.com', password='pw')
        ea = EmailAddress.objects.create(user=user, email=user.email, verified=False, primary=True)
        create_allauth_email(backend=None, user=user, response={})
        ea.refresh_from_db()
        self.assertTrue(ea.verified)


import time
from datetime import timedelta
from unittest.mock import MagicMock

from django.conf import settings
from django.core import mail
from django.test import RequestFactory
from django.utils import timezone
from social_core.exceptions import InvalidEmail
from social_django.models import Code, DjangoStorage, Partial
from social_django.strategy import DjangoStrategy


class SocialEmailCoreAndPipelineTests(TestCase):
    def setUp(self):
        self.rf = RequestFactory()

    def _make_partial(self, backend='vk-oauth2', kwargs_extra=None):
        kwargs = {
            'uid': '999001',
            'details': {'username': 'vkuser', 'email': ''},
            'response': {'id': 999001},
            'partial_created_at': int(time.time()),
        }
        if kwargs_extra:
            kwargs.update(kwargs_extra)
        return Partial.objects.create(
            token='tok' + str(Partial.objects.count() + 1).zfill(29),
            next_step=5,
            backend=backend,
            data={'args': [], 'kwargs': kwargs},
        )

    def test_pipeline_settings_enable_social_user_and_require_verified_email(self):
        pipeline = list(settings.SOCIAL_AUTH_PIPELINE)
        self.assertIn('social_core.pipeline.social_auth.social_user', pipeline)
        self.assertIn('custom_user.pipeline.require_verified_email', pipeline)
        self.assertLess(
            pipeline.index('social_core.pipeline.social_auth.social_user'),
            pipeline.index('custom_user.pipeline.require_verified_email'),
        )
        self.assertLess(
            pipeline.index('custom_user.pipeline.require_verified_email'),
            pipeline.index('social_core.pipeline.social_auth.associate_by_email'),
        )

    def test_create_allauth_email_handles_mixed_case_without_duplicates(self):
        user = User.objects.create_user(
            username='mixedcase', email='Student@Example.com', password='pw'
        )
        ea = EmailAddress.objects.create(
            user=user, email='student@example.com', verified=False, primary=True
        )
        create_allauth_email(backend=None, user=user, response={})
        self.assertEqual(EmailAddress.objects.filter(user=user).count(), 1)
        ea.refresh_from_db()
        self.assertTrue(ea.verified)

    def test_issue_confirmation_email_cooldown_and_max_sends(self):
        from custom_user.social_email import (
            SOCIAL_EMAIL_MAX_SENDS_PER_PARTIAL,
            issue_confirmation_code_and_send_email,
        )

        partial = self._make_partial()
        req = self.rf.post('/accounts/social/email/', HTTP_HOST='www.le-francais.online', secure=True)

        ok, err = issue_confirmation_code_and_send_email(req, partial, 'newuser@example.com')
        self.assertTrue(ok)
        self.assertIsNone(err)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('https://www.le-francais.online/accounts/social/confirm-email/', mail.outbox[0].body)
        self.assertIn('&code=', mail.outbox[0].body)
        self.assertNotIn('&amp;', mail.outbox[0].body)
        partial.refresh_from_db()
        self.assertEqual(partial.kwargs['pending_email'], 'newuser@example.com')
        self.assertTrue(partial.kwargs['pending_code'])
        self.assertIsInstance(partial.kwargs['last_email_sent_at'], int)

        # Immediate resend hits cooldown
        ok2, err2 = issue_confirmation_code_and_send_email(req, partial, 'newuser@example.com')
        self.assertFalse(ok2)
        self.assertEqual(err2, 'cooldown')
        self.assertEqual(len(mail.outbox), 1)

        # Max sends cap enforced even after cooldown elapses
        data = dict(partial.data)
        kw = dict(data['kwargs'])
        kw['last_email_sent_at'] = int(time.time()) - 120
        kw['email_send_count'] = SOCIAL_EMAIL_MAX_SENDS_PER_PARTIAL
        data['kwargs'] = kw
        partial.data = data
        partial.save(update_fields=['data'])

        ok3, err3 = issue_confirmation_code_and_send_email(req, partial, 'newuser@example.com')
        self.assertFalse(ok3)
        self.assertEqual(err3, 'max_sends')

    def test_consume_code_rejects_mismatched_expired_and_replayed_codes(self):
        from custom_user.social_email import consume_code_for_partial_kwargs

        code_a = Code.make_code('a@example.com')
        code_b = Code.make_code('b@example.com')
        now_ts = int(time.time())

        # Cross-partial / replaced pending_code mismatch
        kwargs_b = {
            'pending_email': 'b@example.com',
            'pending_code': code_b.code,
            'partial_created_at': now_ts,
        }
        self.assertIsNone(consume_code_for_partial_kwargs(kwargs_b, code_a.code))

        # Expired partial_created_at (>24h)
        kwargs_expired = {
            'pending_email': 'b@example.com',
            'pending_code': code_b.code,
            'partial_created_at': now_ts - 90000,
        }
        self.assertIsNone(consume_code_for_partial_kwargs(kwargs_expired, code_b.code))

        # Expired Code timestamp (>24h)
        old_code = Code.make_code('old@example.com')
        Code.objects.filter(pk=old_code.pk).update(timestamp=timezone.now() - timedelta(hours=25))
        kwargs_old_code = {
            'pending_email': 'old@example.com',
            'pending_code': old_code.code,
            'partial_created_at': now_ts,
        }
        self.assertIsNone(consume_code_for_partial_kwargs(kwargs_old_code, old_code.code))

        # Valid first consumption succeeds, immediate replay fails atomically
        self.assertEqual(consume_code_for_partial_kwargs(kwargs_b, code_b.code), 'b@example.com')
        self.assertIsNone(consume_code_for_partial_kwargs(kwargs_b, code_b.code))

    def test_require_verified_email_pauses_without_session_token_and_resumes_on_valid_code(self):
        from custom_user.pipeline import require_verified_email

        req = self.rf.get('/complete/vk-oauth2/', HTTP_HOST='www.le-francais.online', secure=True)
        req.session = {'next': 'https://courses.le-francais.online/lesson/1/'}
        strategy = DjangoStrategy(DjangoStorage, request=req)
        backend = MagicMock()
        backend.name = 'vk-oauth2'

        # 1. No-op when email is already provided
        out_has_email = require_verified_email(
            strategy=strategy,
            details={'email': 'known@example.com'},
            backend=backend,
            pipeline_index=5,
            user=None,
        )
        self.assertEqual(out_has_email, {})

        # 1b. Whitespace-only provider email still pauses instead of bypassing
        resp_ws = require_verified_email(
            strategy=strategy,
            details={'email': '   ', 'username': 'vkuser_ws'},
            backend=backend,
            pipeline_index=5,
            user=None,
            uid='777122',
            response={'id': 777122},
        )
        self.assertEqual(resp_ws.status_code, 302)
        self.assertIn('/accounts/social/email/?partial_token=', resp_ws['Location'])

        # 2. Pauses when user is None and email is empty, without saving partial token to session
        resp = require_verified_email(
            strategy=strategy,
            details={'email': '', 'username': 'vkuser'},
            backend=backend,
            pipeline_index=5,
            user=None,
            uid='777123',
            response={'id': 777123},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn('/accounts/social/email/?partial_token=', resp['Location'])
        self.assertNotIn('partial_pipeline_token', req.session)

        partial = Partial.objects.latest('id')
        self.assertEqual(partial.kwargs['next_url'], 'https://courses.le-francais.online/lesson/1/')
        self.assertIsInstance(partial.kwargs['partial_created_at'], int)

        # 3. Resuming with invalid code raises InvalidEmail
        bad_req = self.rf.get(
            '/complete/vk-oauth2/',
            {'partial_token': partial.token, 'verification_code': 'wrongcode'},
        )
        bad_req.session = {}
        bad_strategy = DjangoStrategy(DjangoStorage, request=bad_req)
        with self.assertRaises(InvalidEmail):
            require_verified_email(
                strategy=bad_strategy,
                details={'email': ''},
                backend=backend,
                pipeline_index=5,
                user=None,
                pending_email='verified@example.com',
                pending_code='expectedcode',
                partial_created_at=int(time.time()),
            )

        # 4. Resuming with valid code injects verified email into details
        code_obj = Code.make_code('verified@example.com')
        good_req = self.rf.get(
            '/complete/vk-oauth2/',
            {'partial_token': partial.token, 'verification_code': code_obj.code},
        )
        good_req.session = {}
        good_strategy = DjangoStrategy(DjangoStorage, request=good_req)
        resumed = require_verified_email(
            strategy=good_strategy,
            details={'email': '', 'username': 'vkuser'},
            backend=backend,
            pipeline_index=5,
            user=None,
            pending_email='verified@example.com',
            pending_code=code_obj.code,
            partial_created_at=int(time.time()),
        )
        self.assertEqual(resumed['details']['email'], 'verified@example.com')
        code_obj.refresh_from_db()
        self.assertTrue(code_obj.verified)


import re
from urllib.parse import parse_qs, urlparse
from unittest.mock import patch

from django.test import Client, override_settings
from django.urls import reverse
from social_django.models import UserSocialAuth
from wagtail.core.models import Page, Site


@override_settings(STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class SocialEmailOAuthFlowIntegrationTests(TestCase):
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
    def _complete_vk(self, client, user_data_payload, token_payload=None, query=None):
        token_resp = {'access_token': 'vk-test-token'}
        if token_payload:
            token_resp.update(token_payload)
        params = {'code': 'fake-code', 'state': 'fake-state'}
        if query:
            params.update(query)
        with patch('social_core.backends.vk.VKOAuth2.validate_state', return_value='fake-state'), \
                patch('social_core.backends.vk.VKOAuth2.request_access_token', return_value=token_resp), \
                patch('social_core.backends.vk.VKOAuth2.user_data', return_value=user_data_payload):
            return client.get(
                reverse('social:complete', args=['vk-oauth2']),
                params,
                HTTP_HOST='www.le-francais.online',
                secure=True,
            )

    def _extract_confirm_path_and_query(self, email_message):
        match = re.search(r'https?://[^/\s]+(/accounts/social/confirm-email/\?[^\s<"]+)', email_message.body)
        self.assertIsNotNone(match, msg='Confirmation URL not found in email body')
        full_rel = match.group(1)
        parsed = urlparse(full_rel)
        qs = parse_qs(parsed.query)
        return full_rel, qs['partial_token'][0], qs['code'][0]

    def test_new_vk_user_without_email_full_flow_and_repeat_one_click_login(self):
        client = Client()
        vk_profile = {'id': 555001, 'first_name': 'Jean', 'last_name': 'Dupont', 'screen_name': 'jdupont'}

        # 1. VK returns no email -> redirects to prompt
        resp = self._complete_vk(client, vk_profile)
        self.assertEqual(resp.status_code, 302)
        self.assertIn('/accounts/social/email/?partial_token=', resp['Location'])
        partial_token = parse_qs(urlparse(resp['Location']).query)['partial_token'][0]

        # 2. GET prompt renders form
        prompt_get = client.get(resp['Location'], HTTP_HOST='www.le-francais.online', secure=True)
        self.assertEqual(prompt_get.status_code, 200)
        self.assertContains(prompt_get, 'ВКонтакте')

        # 3. POST email sends confirmation email and PRG-redirects to sent=1
        prompt_post = client.post(
            reverse('custom_user:social_email_prompt'),
            {'partial_token': partial_token, 'email': 'jean@example.com'},
            HTTP_HOST='www.le-francais.online',
            secure=True,
        )
        self.assertEqual(prompt_post.status_code, 302)
        self.assertIn('sent=1', prompt_post['Location'])
        self.assertEqual(len(mail.outbox), 1)
        confirm_rel, tok, code = self._extract_confirm_path_and_query(mail.outbox[0])
        self.assertEqual(tok, partial_token)

        # 4. Review Focus #1: HEAD and GET on confirm link do NOT burn Partial or Code
        head_resp = client.head(confirm_rel, HTTP_HOST='www.le-francais.online', secure=True)
        self.assertEqual(head_resp.status_code, 200)
        get_resp = client.get(confirm_rel, HTTP_HOST='www.le-francais.online', secure=True)
        self.assertEqual(get_resp.status_code, 200)
        self.assertContains(get_resp, 'Подтвердить e-mail и войти')
        self.assertTrue(Partial.objects.filter(token=partial_token).exists())
        self.assertFalse(Code.objects.get(code=code).verified)
        self.assertFalse(User.objects.filter(email='jean@example.com').exists())

        # 5. POST confirm -> redirects to /complete/vk-oauth2/... -> creates User + EmailAddress + UserSocialAuth
        confirm_post = client.post(
            reverse('custom_user:social_email_confirm'),
            {'partial_token': tok, 'code': code},
            HTTP_HOST='www.le-francais.online',
            secure=True,
        )
        self.assertEqual(confirm_post.status_code, 302)
        self.assertIn('/complete/vk-oauth2/', confirm_post['Location'])

        final_resp = client.get(confirm_post['Location'], HTTP_HOST='www.le-francais.online', secure=True)
        self.assertEqual(final_resp.status_code, 302)
        self.assertIn('/accounts/username/change_new', final_resp['Location'])

        user = User.objects.get(email='jean@example.com')
        self.assertTrue(UserSocialAuth.objects.filter(user=user, provider='vk-oauth2', uid='555001').exists())
        ea = EmailAddress.objects.get(user=user, email='jean@example.com')
        self.assertTrue(ea.verified)
        self.assertTrue(ea.primary)
        self.assertEqual(int(client.session['_auth_user_id']), user.pk)

        # 6. Review Focus #2: Re-opening confirm link redirects to / when logged in,
        #    or shows friendly already_verified page when anonymous
        reopen_logged_in = client.get(confirm_rel, HTTP_HOST='www.le-francais.online', secure=True)
        self.assertEqual(reopen_logged_in.status_code, 302)
        self.assertEqual(reopen_logged_in['Location'], '/')

        anon_reopen = Client().get(confirm_rel, HTTP_HOST='www.le-francais.online', secure=True)
        self.assertEqual(anon_reopen.status_code, 200)
        self.assertContains(anon_reopen, 'уже подтверждён')

        # 7. Subsequent VK login (still with NO email) logs straight into jean@example.com in 1 click
        client.logout()
        repeat_resp = self._complete_vk(client, vk_profile)
        self.assertEqual(repeat_resp.status_code, 302)
        self.assertEqual(repeat_resp['Location'], '/')
        self.assertEqual(int(client.session['_auth_user_id']), user.pk)

    def test_existing_user_option_a_mixed_case_and_cross_device_next(self):
        existing = User.objects.create_user(
            username='existing_marie', email='Marie@Example.com', password='pw'
        )
        existing._cup_amount = 5
        existing.save(update_fields=['_cup_amount'])
        EmailAddress.objects.create(user=existing, email='marie@example.com', verified=False, primary=True)

        laptop_client = Client()
        # Simulate ?next= saved in session by social:begin
        session = laptop_client.session
        session['next'] = 'https://courses.le-francais.online/dashboard/'
        session.save()

        vk_profile = {'id': 555002, 'first_name': 'Marie', 'last_name': 'Curie', 'screen_name': 'mcurie'}
        resp = self._complete_vk(laptop_client, vk_profile)
        self.assertEqual(resp.status_code, 302)
        partial_token = parse_qs(urlparse(resp['Location']).query)['partial_token'][0]

        laptop_client.post(
            reverse('custom_user:social_email_prompt'),
            {'partial_token': partial_token, 'email': '  marie@example.com  '},
            HTTP_HOST='www.le-francais.online',
            secure=True,
        )
        confirm_rel, tok, code = self._extract_confirm_path_and_query(mail.outbox[0])

        # Open link in a brand-new client (phone mail app, no laptop session)
        phone_client = Client()
        post_confirm = phone_client.post(
            reverse('custom_user:social_email_confirm'),
            {'partial_token': tok, 'code': code},
            HTTP_HOST='www.le-francais.online',
            secure=True,
        )
        self.assertEqual(post_confirm.status_code, 302)
        final_resp = phone_client.get(post_confirm['Location'], HTTP_HOST='www.le-francais.online', secure=True)
        self.assertEqual(final_resp.status_code, 302)
        self.assertEqual(final_resp['Location'], 'https://courses.le-francais.online/dashboard/')

        self.assertEqual(User.objects.count(), 1)
        existing.refresh_from_db()
        self.assertEqual(existing._cup_amount, 5)
        self.assertTrue(UserSocialAuth.objects.filter(user=existing, provider='vk-oauth2', uid='555002').exists())
        self.assertEqual(EmailAddress.objects.filter(user=existing).count(), 1)
        self.assertTrue(EmailAddress.objects.get(user=existing).verified)
        self.assertEqual(int(phone_client.session['_auth_user_id']), existing.pk)

    def test_change_email_invalidates_previous_code(self):
        client = Client()
        vk_profile = {'id': 555005, 'first_name': 'Luc', 'last_name': 'Martin', 'screen_name': 'lmartin'}
        resp = self._complete_vk(client, vk_profile)
        partial_token = parse_qs(urlparse(resp['Location']).query)['partial_token'][0]

        client.post(
            reverse('custom_user:social_email_prompt'),
            {'partial_token': partial_token, 'email': 'first@example.com'},
            HTTP_HOST='www.le-francais.online',
            secure=True,
        )
        first_rel, first_tok, first_code = self._extract_confirm_path_and_query(mail.outbox[0])

        # Bypass cooldown for test and switch to second@example.com
        partial = Partial.objects.get(token=partial_token)
        data = dict(partial.data)
        kw = dict(data['kwargs'])
        kw['last_email_sent_at'] = int(time.time()) - 120
        data['kwargs'] = kw
        partial.data = data
        partial.save(update_fields=['data'])

        client.post(
            reverse('custom_user:social_email_prompt'),
            {'partial_token': partial_token, 'email': 'second@example.com'},
            HTTP_HOST='www.le-francais.online',
            secure=True,
        )
        second_rel, second_tok, second_code = self._extract_confirm_path_and_query(mail.outbox[1])

        # First link is now rejected and redirects to login
        old_resp = client.get(first_rel, HTTP_HOST='www.le-francais.online', secure=True)
        self.assertEqual(old_resp.status_code, 302)
        self.assertIn('/accounts/login/', old_resp['Location'])

        # Second link succeeds
        confirm_post = client.post(
            reverse('custom_user:social_email_confirm'),
            {'partial_token': second_tok, 'code': second_code},
            HTTP_HOST='www.le-francais.online',
            secure=True,
        )
        final_resp = client.get(confirm_post['Location'], HTTP_HOST='www.le-francais.online', secure=True)
        self.assertEqual(final_resp.status_code, 302)
        self.assertTrue(User.objects.filter(email='second@example.com').exists())
        self.assertFalse(User.objects.filter(email='first@example.com').exists())

    @override_settings(DEBUG=False)
    def test_abandoned_partial_does_not_hijack_fresh_login_and_already_associated_banner(self):
        client = Client()
        # 1. Start VK login with no email and abandon the prompt
        resp1 = self._complete_vk(
            client,
            {'id': 555003, 'first_name': 'Paul', 'last_name': 'One', 'screen_name': 'paul1'},
        )
        self.assertEqual(resp1.status_code, 302)
        self.assertIn('/accounts/social/email/?partial_token=', resp1['Location'])

        # 2. In the same browser session, start fresh VK login WITH email -> must NOT hijack old partial
        resp2 = self._complete_vk(
            client,
            {'id': 555004, 'first_name': 'Claire', 'last_name': 'Two', 'screen_name': 'claire2'},
            token_payload={'email': 'fresh@example.com'},
        )
        self.assertEqual(resp2.status_code, 302)
        self.assertIn('/accounts/username/change_new', resp2['Location'])
        fresh_user = User.objects.get(email='fresh@example.com')
        self.assertEqual(int(client.session['_auth_user_id']), fresh_user.pk)

        # 3. Logged-in fresh_user tries to auth with a VK uid already linked to another user ->
        #    SocialAuthExceptionMiddleware redirects to /accounts/login/ with visible Russian alert
        other_user = User.objects.create_user(username='other_vk', email='other@example.com', password='pw')
        UserSocialAuth.objects.create(user=other_user, provider='vk-oauth2', uid='555999')

        conflict_resp = self._complete_vk(
            client,
            {'id': 555999, 'first_name': 'Other', 'last_name': 'User', 'screen_name': 'othervk'},
        )
        self.assertEqual(conflict_resp.status_code, 302)
        self.assertIn('/accounts/login/', conflict_resp['Location'])

        login_page = client.get(conflict_resp['Location'], HTTP_HOST='www.le-francais.online', secure=True)
        self.assertEqual(login_page.status_code, 200)
        self.assertContains(login_page, 'Этот аккаунт социальной сети уже привязан к другому пользователю.')

        # 4. After the social-auth banner is consumed, a second GET /accounts/login/
        #    by the logged-in user redirects back to /
        second_login_page = client.get(reverse('account_login'), HTTP_HOST='www.le-francais.online', secure=True)
        self.assertEqual(second_login_page.status_code, 302)
        self.assertEqual(second_login_page['Location'], '/')

    def _create_attacker_partial_and_code(self, vk_uid=666001, attacker_email='attacker@evil.com'):
        attacker_client = Client()
        resp = self._complete_vk(
            attacker_client,
            {'id': vk_uid, 'first_name': 'Attacker', 'last_name': 'One', 'screen_name': 'att1'},
        )
        self.assertEqual(resp.status_code, 302)
        partial_token = parse_qs(urlparse(resp['Location']).query)['partial_token'][0]
        mail_before = len(mail.outbox)
        attacker_client.post(
            reverse('custom_user:social_email_prompt'),
            {'partial_token': partial_token, 'email': attacker_email},
            HTTP_HOST='www.le-francais.online',
            secure=True,
        )
        self.assertEqual(len(mail.outbox), mail_before + 1)
        confirm_rel, tok, code = self._extract_confirm_path_and_query(mail.outbox[-1])
        return confirm_rel, tok, code

    @override_settings(DEBUG=False)
    def test_csrf_takeover_without_code_blocked_for_authenticated_victim(self):
        # Attacker starts VK OAuth with no email and gets paused partial token T
        attacker_client = Client()
        resp = self._complete_vk(
            attacker_client,
            {'id': 666001, 'first_name': 'Attacker', 'last_name': 'NoCode', 'screen_name': 'att_nocode'},
        )
        self.assertEqual(resp.status_code, 302)
        partial_token = parse_qs(urlparse(resp['Location']).query)['partial_token'][0]

        # Victim is logged in and lured to /complete/vk-oauth2/?partial_token=T
        victim = User.objects.create_user(username='victim1', email='victim1@example.com', password='pw')
        victim_client = Client()
        victim_client.force_login(victim, backend='allauth.account.auth_backends.AuthenticationBackend')

        attack_resp = victim_client.get(
            reverse('social:complete', args=['vk-oauth2']),
            {'partial_token': partial_token},
            HTTP_HOST='www.le-francais.online',
            secure=True,
        )
        self.assertEqual(attack_resp.status_code, 302)
        self.assertIn('/accounts/login/', attack_resp['Location'])
        self.assertFalse(UserSocialAuth.objects.filter(user=victim).exists())

        login_page = victim_client.get(attack_resp['Location'], HTTP_HOST='www.le-francais.online', secure=True)
        self.assertEqual(login_page.status_code, 200)
        self.assertContains(login_page, 'Не удалось подтвердить e-mail. Пожалуйста, попробуйте войти ещё раз.')

        # Subsequent GET /accounts/login/ without social-auth message redirects back to /
        next_login = victim_client.get(reverse('account_login'), HTTP_HOST='www.le-francais.online', secure=True)
        self.assertEqual(next_login.status_code, 302)
        self.assertEqual(next_login['Location'], '/')

    @override_settings(DEBUG=False)
    def test_csrf_takeover_with_attackers_valid_code_blocked_for_authenticated_victim(self):
        _, partial_token, attacker_code = self._create_attacker_partial_and_code(
            vk_uid=666002, attacker_email='attacker@evil.com'
        )

        victim = User.objects.create_user(username='victim2', email='victim2@example.com', password='pw')
        victim_client = Client()
        victim_client.force_login(victim, backend='allauth.account.auth_backends.AuthenticationBackend')

        attack_resp = victim_client.get(
            reverse('social:complete', args=['vk-oauth2']),
            {'partial_token': partial_token, 'verification_code': attacker_code},
            HTTP_HOST='www.le-francais.online',
            secure=True,
        )
        self.assertEqual(attack_resp.status_code, 302)
        self.assertIn('/accounts/login/', attack_resp['Location'])
        self.assertFalse(UserSocialAuth.objects.filter(user=victim).exists())
        self.assertFalse(Code.objects.get(code=attacker_code).verified)

        login_page = victim_client.get(attack_resp['Location'], HTTP_HOST='www.le-francais.online', secure=True)
        self.assertEqual(login_page.status_code, 200)
        self.assertContains(login_page, 'Не удалось подтвердить e-mail. Пожалуйста, попробуйте войти ещё раз.')

    def test_social_email_confirm_shared_browser_warns_without_burning_tokens(self):
        confirm_rel, partial_token, code = self._create_attacker_partial_and_code(
            vk_uid=666003, attacker_email='owner@example.com'
        )

        victim = User.objects.create_user(username='victim3', email='victim3@example.com', password='pw')
        victim_client = Client()
        victim_client.force_login(victim, backend='allauth.account.auth_backends.AuthenticationBackend')

        # GET must render warning (200), no auto-submit form, tokens intact
        get_resp = victim_client.get(confirm_rel, HTTP_HOST='www.le-francais.online', secure=True)
        self.assertEqual(get_resp.status_code, 200)
        self.assertContains(get_resp, 'victim3@example.com')
        self.assertContains(get_resp, reverse('account_logout'))
        self.assertNotContains(get_resp, 'social-confirm-form')
        self.assertTrue(Partial.objects.filter(token=partial_token).exists())
        self.assertFalse(Code.objects.get(code=code).verified)

        # POST must also render warning (200), no redirect to /complete/vk-oauth2/, tokens intact
        post_resp = victim_client.post(
            reverse('custom_user:social_email_confirm'),
            {'partial_token': partial_token, 'code': code},
            HTTP_HOST='www.le-francais.online',
            secure=True,
        )
        self.assertEqual(post_resp.status_code, 200)
        self.assertContains(post_resp, 'victim3@example.com')
        self.assertContains(post_resp, reverse('account_logout'))
        self.assertNotContains(post_resp, 'social-confirm-form')
        self.assertTrue(Partial.objects.filter(token=partial_token).exists())
        self.assertFalse(Code.objects.get(code=code).verified)
        self.assertFalse(UserSocialAuth.objects.filter(user=victim).exists())

    @override_settings(DEBUG=False)
    def test_anonymous_complete_without_verification_code_does_not_reset_partial_ttl(self):
        anon_client = Client()
        resp = self._complete_vk(
            anon_client,
            {'id': 666004, 'first_name': 'Anon', 'last_name': 'TTL', 'screen_name': 'anon_ttl'},
        )
        self.assertEqual(resp.status_code, 302)
        partial_token = parse_qs(urlparse(resp['Location']).query)['partial_token'][0]
        count_before = Partial.objects.count()

        retry_resp = anon_client.get(
            reverse('social:complete', args=['vk-oauth2']),
            {'partial_token': partial_token},
            HTTP_HOST='www.le-francais.online',
            secure=True,
        )
        self.assertEqual(retry_resp.status_code, 302)
        self.assertIn('/accounts/login/', retry_resp['Location'])
        self.assertLessEqual(Partial.objects.count(), count_before)
        self.assertFalse(Partial.objects.filter(token=partial_token).exists())

        login_page = anon_client.get(retry_resp['Location'], HTTP_HOST='www.le-francais.online', secure=True)
        self.assertEqual(login_page.status_code, 200)
        self.assertContains(login_page, 'Не удалось подтвердить e-mail. Пожалуйста, попробуйте войти ещё раз.')
