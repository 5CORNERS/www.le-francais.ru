# VK & Social OAuth Missing-Email Confirmation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Enable OAuth logins without provider-supplied email (such as phone-only VKontakte accounts) to collect and verify an email address via a confirmation link, link existing or new accounts, and log in with one click on all future VK logins.

**Architecture:** Re-enable `social_core.pipeline.social_auth.social_user` in `SOCIAL_AUTH_PIPELINE` and insert a `@partial_step(save_to_session=False)` pipeline function `custom_user.pipeline.require_verified_email` backed by `social_django`'s existing `Partial` and `Code` models (zero DB migrations). Dedicated `custom_user` prompt and scanner-safe confirmation views manage email entry, rate-limited SES delivery, cross-device `next` redirect preservation, and atomic code verification before resuming `/complete/<backend>/`.

**Tech Stack:** Python 3.7.16 (Micromamba `tools\env` locally; Docker build on Render), Django 1.11.29, Wagtail 2.1, `social-auth-app-django==4.0.0`, `social-auth-core==3.3.3`, `django-allauth==0.37.0`, PostgreSQL 16 (port 5433 locally), Windows PowerShell 5.1.

**Spec:** `docs/superpowers/specs/2026-12-11-vk-oauth-email-confirmation-design.md`

## Global Constraints

- **Python 3.7.16 strictly:** No `:=` walrus operator, no positional-only `/` parameters, no `match/case`.
- **Django 1.11.29 patterns:** Use `django.conf.urls.url`, `django.urls.reverse`, `django.utils.http.urlquote`, `from __future__ import unicode_literals` where appropriate.
- **Micromamba execution rule:** Never run bare `python` directly on Windows; always run through `$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"; .\tools\bin\micromamba.exe run -p tools\env python ...`.
- **Local PostgreSQL 5433:** Before running `manage.py test`, ensure local PostgreSQL is running (`.\tools\pgsql\bin\pg_isready.exe -h 127.0.0.1 -p 5433; if ($LASTEXITCODE -ne 0) { .\tools\pgsql\bin\pg_ctl.exe -D tools\data -l tools\postgres.log -o "-p 5433" -w start }`).
- **Zero database migrations:** Do NOT create new migrations; `social_auth_partial` and `social_auth_code` already exist in local and production PostgreSQL.
- **`SERIALIZABLE_TYPES` compliance:** Only store `str` and `int` values (never `float`) in `partial.data['kwargs']` because `social_core.pipeline.utils.SERIALIZABLE_TYPES` silently drops `float`.
- **File formatting:** All newly created files must be UTF-8 (no BOM) with CRLF (`\r\n`) line endings (`BareLF == 0`). Preserve existing encoding/line endings on modified files.
- **Git mandate (`AGENTS.md:172`):** Target branch is `render`. Do NOT run `git add` or `git commit` unless the user explicitly instructs you to commit.

## Review Focus

1. **Email link-scanner prefetching (`HEAD`/`GET` on confirmation link):** Automated mail scanners hitting `/accounts/social/confirm-email/?partial_token=...&code=...` must never consume `Code` or `Partial` or create/log in the user; only `POST` advances to `/complete/<backend>/` (pinned by `test_new_vk_user_without_email_full_flow_and_repeat_one_click_login` in Task 2).
2. **Re-opening / double-clicking an already-confirmed email link:** When `Partial` has already been consumed and `Code.verified` is `True` (`<= 24h`), visiting `/accounts/social/confirm-email/` must redirect to `/` if already logged in as that email or render a friendly *"E-mail уже подтверждён"* state rather than an error or HTTP 500 (pinned by `test_new_vk_user_without_email_full_flow_and_repeat_one_click_login` in Task 2).
3. **Cross-partial code replay & mid-flow email swapping:** Submitting a `Code` minted for Partial A (or for an earlier email before clicking *"Указать другой e-mail"*) against Partial B or a new email must be rejected via `pending_code` binding and atomic `Code.objects.filter(pk=..., verified=False).update(verified=True) == 1` (pinned by `test_consume_code_rejects_mismatched_expired_and_replayed_codes` in Task 1 and `test_change_email_invalidates_previous_code` in Task 2).
4. **Mixed-case & whitespace email matching on existing accounts (`Option A`):** Entering `  marie@example.com  ` when an existing `User` has `Marie@Example.com` (and an existing `EmailAddress` row) must link the existing `User` without creating duplicate `EmailAddress` rows or raising `IntegrityError` (pinned by `test_create_allauth_email_handles_mixed_case_without_duplicates` in Task 1 and `test_existing_user_option_a_mixed_case_and_cross_device_next` in Task 2).
5. **Abandoned partial followed by fresh OAuth login & `AuthAlreadyAssociated` visibility:** Starting a fresh OAuth login after abandoning an unconfirmed partial must not resume the old partial (`save_to_session=False`), and `AuthAlreadyAssociated` redirects to `/accounts/login/` must display a visible Russian error banner (pinned by `test_abandoned_partial_does_not_hijack_fresh_login_and_already_associated_banner` in Task 2).

---

### Task 1: Social Email Verification Core, Email Templates & OAuth Pipeline

**Files:**
- Create: `custom_user/social_email.py`
- Create: `home/templates/account/email/social_email_confirmation_subject.txt`
- Create: `home/templates/account/email/social_email_confirmation_message.txt`
- Create: `home/templates/account/email/social_email_confirmation_message.html`
- Modify: `custom_user/pipeline.py:1-21`
- Modify: `le_francais/settings/base.py:450-496`
- Test: `custom_user/tests/test_pipeline.py`

**Interfaces:**
- Consumes: `social_django.models.Partial`, `social_django.models.Code`, `social_core.pipeline.partial.partial_step`, `social_core.exceptions.InvalidEmail`, `social_core.utils.constant_time_compare`, `allauth.account.models.EmailAddress`, `django.conf.settings.DEFAULT_FROM_EMAIL`.
- Produces in `custom_user/social_email.py`:
  - `SOCIAL_EMAIL_TOKEN_TTL_SECONDS = 86400`
  - `SOCIAL_EMAIL_PRUNE_AGE_SECONDS = 172800`
  - `SOCIAL_EMAIL_RESEND_COOLDOWN_SECONDS = 60`
  - `SOCIAL_EMAIL_MAX_SENDS_PER_PARTIAL = 5`
  - `SocialEmailForm(forms.Form)` with `email = forms.EmailField(max_length=254)` and `clean_email() -> str` (stripped + lowercased)
  - `get_provider_label(backend_name: str) -> str`
  - `get_social_email_prompt_url() -> str`
  - `get_social_email_confirm_url() -> str`
  - `prune_expired_social_tokens() -> None`
  - `is_partial_valid(partial) -> bool`
  - `is_code_valid_for_partial(partial, code_str: str) -> Tuple[bool, Optional[Code], Optional[str]]`
  - `consume_code_for_partial_kwargs(kwargs_dict: dict, verification_code: str) -> Optional[str]`
  - `issue_confirmation_code_and_send_email(request, partial, email: str) -> Tuple[bool, Optional[str]]`
- Produces in `custom_user/pipeline.py`:
  - `create_allauth_email(backend, user, response, *args, **kwargs)` (case-insensitive `email__iexact` lookup)
  - `require_verified_email(strategy, details, backend, user=None, is_new=False, *args, **kwargs)` decorated with `@partial_step(save_to_session=False)`
- Produces in `le_francais/settings/base.py`:
  - `SOCIAL_AUTH_PIPELINE` with `'social_core.pipeline.social_auth.social_user'` active and `'custom_user.pipeline.require_verified_email'` placed immediately before `'social_core.pipeline.social_auth.associate_by_email'`.

- [ ] **Step 1: Write the failing unit tests in `custom_user/tests/test_pipeline.py`**

Append `SocialEmailCoreAndPipelineTests` to `custom_user/tests/test_pipeline.py`:

```python
import time
from datetime import timedelta
from unittest.mock import MagicMock

from django.conf import settings
from django.core import mail
from django.test import RequestFactory
from django.utils import timezone
from social_core.exceptions import InvalidEmail
from social_django.models import Code, Partial
from social_django.storage import DjangoStorage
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
```

- [ ] **Step 2: Run the tests to verify they fail (RED)**

Run in PowerShell:
```powershell
Set-Location C:\Users\anton\PycharmProjects\le-francais
.\tools\pgsql\bin\pg_isready.exe -h 127.0.0.1 -p 5433
if ($LASTEXITCODE -ne 0) { .\tools\pgsql\bin\pg_ctl.exe -D tools\data -l tools\postgres.log -o "-p 5433" -w start }
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
.\tools\bin\micromamba.exe run -p tools\env python manage.py test custom_user.tests.test_pipeline --settings=le_francais.settings.dev
```
Expected: Existing 2 tests in `CreateAllauthEmailPipelineTests` pass; new tests in `SocialEmailCoreAndPipelineTests` FAIL/ERROR (`ModuleNotFoundError: No module named 'custom_user.social_email'`, `AssertionError: 'social_core.pipeline.social_auth.social_user' not found`).

- [ ] **Step 3: Create the 3 email templates (UTF-8 no BOM, CRLF)**

Create `home/templates/account/email/social_email_confirmation_subject.txt`:
```text
Подтверждение e-mail для входа на Le-Francais.online
```

Create `home/templates/account/email/social_email_confirmation_message.txt`:
```text
Здравствуйте!

Вы входите на сайт Le-Francais.online через {{ provider_label }}. Поскольку {{ provider_label }} не передал ваш адрес электронной почты, пожалуйста, подтвердите e-mail по ссылке ниже:

{{ confirm_url }}

Ссылка действительна в течение 24 часов. После подтверждения вы сможете входить через {{ provider_label }} в один клик.

Если вы не запрашивали вход, просто проигнорируйте это письмо.

С уважением,
команда Le-Francais.online
```

Create `home/templates/account/email/social_email_confirmation_message.html`:
```html
<!DOCTYPE html>
<html lang="ru">
<head><meta charset="utf-8"></head>
<body style="font-family: Arial, sans-serif; color: #222; line-height: 1.5;">
  <p>Здравствуйте!</p>
  <p>
    Вы входите на сайт <strong>Le-Francais.online</strong> через {{ provider_label }}.
    Поскольку {{ provider_label }} не передал ваш адрес электронной почты, пожалуйста,
    подтвердите e-mail, нажав на кнопку ниже:
  </p>
  <p style="margin: 24px 0;">
    <a href="{{ confirm_url }}"
       style="display: inline-block; padding: 12px 24px; background-color: #007bff; color: #ffffff; text-decoration: none; border-radius: 4px; font-weight: bold;">
      Подтвердить e-mail и войти
    </a>
  </p>
  <p style="font-size: 13px; color: #555;">
    Если кнопка не работает, скопируйте и откройте ссылку в браузере:<br>
    <a href="{{ confirm_url }}">{{ confirm_url }}</a>
  </p>
  <p style="font-size: 13px; color: #555;">
    Ссылка действительна 24 часа. После подтверждения вы сможете входить через {{ provider_label }} в один клик.
    Если вы не запрашивали вход, просто проигнорируйте это письмо.
  </p>
</body>
</html>
```

- [ ] **Step 4: Create `custom_user/social_email.py` (UTF-8 no BOM, CRLF)**

Create `custom_user/social_email.py`:

```python
# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import time
from datetime import timedelta

from django import forms
from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from django.utils.http import urlquote
from social_core.utils import constant_time_compare
from social_django.models import Code, Partial

SOCIAL_EMAIL_TOKEN_TTL_SECONDS = 86400
SOCIAL_EMAIL_PRUNE_AGE_SECONDS = 172800
SOCIAL_EMAIL_RESEND_COOLDOWN_SECONDS = 60
SOCIAL_EMAIL_MAX_SENDS_PER_PARTIAL = 5

PROVIDER_LABELS = {
    'vk-oauth2': 'ВКонтакте',
    'facebook': 'Facebook',
    'mailru-oauth2': 'Mail.ru',
    'yandex-oauth2': 'Яндекс',
    'odnoklassniki-oauth2': 'Одноклассники',
    'google-oauth2': 'Google',
}


class SocialEmailForm(forms.Form):
    email = forms.EmailField(
        max_length=254,
        error_messages={
            'required': 'Пожалуйста, укажите адрес электронной почты.',
            'invalid': 'Пожалуйста, введите корректный адрес электронной почты.',
        },
    )

    def clean_email(self):
        return self.cleaned_data['email'].strip().lower()


def get_provider_label(backend_name):
    return PROVIDER_LABELS.get(backend_name, 'социальную сеть')


def get_social_email_prompt_url():
    try:
        return reverse('custom_user:social_email_prompt')
    except NoReverseMatch:
        return '/accounts/social/email/'


def get_social_email_confirm_url():
    try:
        return reverse('custom_user:social_email_confirm')
    except NoReverseMatch:
        return '/accounts/social/confirm-email/'


def prune_expired_social_tokens():
    cutoff = timezone.now() - timedelta(seconds=SOCIAL_EMAIL_PRUNE_AGE_SECONDS)
    Partial.objects.filter(timestamp__lt=cutoff).delete()
    Code.objects.filter(timestamp__lt=cutoff).delete()


def is_partial_valid(partial):
    if partial is None:
        return False
    now = timezone.now()
    if partial.timestamp is not None:
        if now - partial.timestamp > timedelta(seconds=SOCIAL_EMAIL_TOKEN_TTL_SECONDS):
            return False
    created_at = (partial.kwargs or {}).get('partial_created_at')
    if created_at is not None:
        try:
            if int(time.time()) - int(created_at) > SOCIAL_EMAIL_TOKEN_TTL_SECONDS:
                return False
        except (TypeError, ValueError):
            return False
    return True


def is_code_valid_for_partial(partial, code_str):
    if not code_str or not is_partial_valid(partial):
        return False, None, None
    kwargs = partial.kwargs or {}
    pending_email = kwargs.get('pending_email')
    pending_code = kwargs.get('pending_code')
    if not pending_email or not pending_code:
        return False, None, None
    if not constant_time_compare(code_str, pending_code):
        return False, None, None
    code_obj = Code.get_code(code_str)
    if code_obj is None or code_obj.verified:
        return False, None, None
    if code_obj.email.strip().lower() != pending_email.strip().lower():
        return False, None, None
    if timezone.now() - code_obj.timestamp > timedelta(seconds=SOCIAL_EMAIL_TOKEN_TTL_SECONDS):
        return False, None, None
    return True, code_obj, pending_email.strip().lower()


def consume_code_for_partial_kwargs(kwargs_dict, verification_code):
    if not verification_code or not isinstance(kwargs_dict, dict):
        return None
    pending_email = kwargs_dict.get('pending_email')
    pending_code = kwargs_dict.get('pending_code')
    created_at = kwargs_dict.get('partial_created_at')
    if not pending_email or not pending_code or created_at is None:
        return None
    try:
        if int(time.time()) - int(created_at) > SOCIAL_EMAIL_TOKEN_TTL_SECONDS:
            return None
    except (TypeError, ValueError):
        return None
    if not constant_time_compare(verification_code, pending_code):
        return None
    code_obj = Code.get_code(verification_code)
    if code_obj is None or code_obj.verified:
        return None
    if code_obj.email.strip().lower() != pending_email.strip().lower():
        return None
    if timezone.now() - code_obj.timestamp > timedelta(seconds=SOCIAL_EMAIL_TOKEN_TTL_SECONDS):
        return None
    updated = Code.objects.filter(pk=code_obj.pk, verified=False).update(verified=True)
    if updated != 1:
        return None
    return pending_email.strip().lower()


def issue_confirmation_code_and_send_email(request, partial, email):
    normalized_email = email.strip().lower()
    now_ts = int(time.time())
    data = dict(partial.data or {})
    kwargs = dict(data.get('kwargs') or {})

    send_count = int(kwargs.get('email_send_count') or 0)
    last_sent = kwargs.get('last_email_sent_at')
    if send_count >= SOCIAL_EMAIL_MAX_SENDS_PER_PARTIAL:
        return False, 'max_sends'
    if last_sent is not None and (now_ts - int(last_sent)) < SOCIAL_EMAIL_RESEND_COOLDOWN_SECONDS:
        return False, 'cooldown'

    code_obj = Code.make_code(normalized_email)
    kwargs['pending_email'] = normalized_email
    kwargs['pending_code'] = code_obj.code
    kwargs['last_email_sent_at'] = now_ts
    kwargs['email_send_count'] = send_count + 1
    data['kwargs'] = kwargs
    partial.data = data
    partial.save(update_fields=['data'])

    confirm_path = '{0}?partial_token={1}&code={2}'.format(
        get_social_email_confirm_url(),
        urlquote(partial.token),
        urlquote(code_obj.code),
    )
    confirm_url = request.build_absolute_uri(confirm_path)
    context = {
        'provider_label': get_provider_label(partial.backend),
        'confirm_url': confirm_url,
        'email': normalized_email,
    }
    subject = render_to_string(
        'account/email/social_email_confirmation_subject.txt', context
    ).strip()
    text_body = render_to_string(
        'account/email/social_email_confirmation_message.txt', context
    )
    html_body = render_to_string(
        'account/email/social_email_confirmation_message.html', context
    )

    msg = EmailMultiAlternatives(
        subject=subject,
        body=text_body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[normalized_email],
    )
    msg.attach_alternative(html_body, 'text/html')
    msg.send(fail_silently=False)
    return True, None
```

- [ ] **Step 5: Update `custom_user/pipeline.py` and `le_francais/settings/base.py`**

Replace `custom_user/pipeline.py` with:

```python
import time

from allauth.account.models import EmailAddress
from django.utils.http import urlquote
from social_core.exceptions import InvalidEmail
from social_core.pipeline.partial import partial_step

from custom_user.social_email import (
    consume_code_for_partial_kwargs,
    get_social_email_prompt_url,
    prune_expired_social_tokens,
)


@partial_step(save_to_session=False)
def require_verified_email(strategy, details, backend, user=None, is_new=False, *args, **kwargs):
    """
    Pause social auth when no user is resolved and the OAuth provider omitted email.
    Resumes only after the user confirms ownership of an email address via link.
    """
    if user or details.get('email'):
        return None

    request_data = strategy.request_data()
    verification_code = request_data.get('verification_code')
    if verification_code:
        verified_email = consume_code_for_partial_kwargs(kwargs, verification_code)
        if not verified_email:
            partial_token = request_data.get('partial_token')
            if partial_token:
                strategy.clean_partial_pipeline(partial_token)
            raise InvalidEmail(backend)
        new_details = dict(details)
        new_details['email'] = verified_email
        return {'details': new_details}

    prune_expired_social_tokens()
    next_url = strategy.session_get('next', '') or request_data.get('next', '') or ''
    current_partial = kwargs.get('current_partial')
    current_partial.extend_kwargs({
        'next_url': next_url,
        'partial_created_at': int(time.time()),
    })
    prompt_url = '{0}?partial_token={1}'.format(
        get_social_email_prompt_url(),
        urlquote(current_partial.token),
    )
    return strategy.redirect(prompt_url)


def create_allauth_email(backend, user, response, *args, **kwargs):
    """
    Pipeline step to create a verified EmailAddress for django-allauth
    if the user signed up via python-social-auth.
    """
    if not user or not user.email:
        return

    email_address = EmailAddress.objects.filter(
        user=user, email__iexact=user.email
    ).first()
    if email_address is None:
        EmailAddress.objects.create(
            user=user,
            email=user.email,
            verified=True,
            primary=True,
        )
    elif not email_address.verified:
        email_address.verified = True
        email_address.save(update_fields=['verified'])
```

Edit `le_francais/settings/base.py` lines 466-480 to uncomment `'social_core.pipeline.social_auth.social_user'` and insert `'custom_user.pipeline.require_verified_email'` before `'social_core.pipeline.social_auth.associate_by_email'`:

```python
    # Checks if the current social-account is already associated in the site.
    'social_core.pipeline.social_auth.social_user',

    # Make up a username for this person, appends a random string at the end if
    # there's any collision.
    'social_core.pipeline.user.get_username',

    # Prompt and verify email when an OAuth provider (e.g. VK) omits email.
    'custom_user.pipeline.require_verified_email',

    # Associates the current social details with another user account with
    # a similar email address. Disabled by default.
    'social_core.pipeline.social_auth.associate_by_email',
```

- [ ] **Step 6: Run Task 1 tests to verify GREEN**

Run in PowerShell:
```powershell
Set-Location C:\Users\anton\PycharmProjects\le-francais
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
.\tools\bin\micromamba.exe run -p tools\env python manage.py test custom_user.tests.test_pipeline --settings=le_francais.settings.dev
```
Expected: `Ran 7 tests` — `OK` (exit code 0).

---

### Task 2: Prompt & Scanner-Safe Confirm Views, Templates, Login Error Banner & End-to-End Integration Tests

**Files:**
- Modify: `custom_user/views.py`
- Modify: `custom_user/urls.py:1-13`
- Create: `home/templates/account/social_email_prompt.html`
- Create: `home/templates/account/social_email_confirm.html`
- Modify: `home/templates/account/login.html:13-38`
- Test: `custom_user/tests/test_pipeline.py`

**Interfaces:**
- Consumes from Task 1 (`custom_user/social_email.py` & `custom_user/pipeline.py`):
  - `SocialEmailForm`, `get_provider_label`, `is_partial_valid`, `is_code_valid_for_partial`, `issue_confirmation_code_and_send_email`, `SOCIAL_EMAIL_TOKEN_TTL_SECONDS`, `require_verified_email`.
- Produces:
  - `custom_user.views.social_email_prompt(request)` at `url(r'^social/email/$', views.social_email_prompt, name='social_email_prompt')` (`/accounts/social/email/`)
  - `custom_user.views.social_email_confirm(request)` at `url(r'^social/confirm-email/$', views.social_email_confirm, name='social_email_confirm')` (`/accounts/social/confirm-email/`)
  - Templates `home/templates/account/social_email_prompt.html`, `home/templates/account/social_email_confirm.html`, and updated `home/templates/account/login.html` displaying Russian social-auth error alerts.

- [ ] **Step 1: Write the failing end-to-end integration tests in `custom_user/tests/test_pipeline.py`**

Append `SocialEmailOAuthFlowIntegrationTests` to `custom_user/tests/test_pipeline.py`:

```python
import re
from urllib.parse import parse_qs, urlparse
from unittest.mock import patch

from django.test import Client, override_settings
from django.urls import reverse
from social_django.models import UserSocialAuth


class SocialEmailOAuthFlowIntegrationTests(TestCase):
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
```

- [ ] **Step 2: Run the tests to verify the new integration tests fail (RED)**

Run in PowerShell:
```powershell
Set-Location C:\Users\anton\PycharmProjects\le-francais
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
.\tools\bin\micromamba.exe run -p tools\env python manage.py test custom_user.tests.test_pipeline --settings=le_francais.settings.dev
```
Expected: Task 1's 7 tests PASS; Task 2's 4 integration tests FAIL/ERROR (`NoReverseMatch` / `404` on `/accounts/social/email/`).

- [ ] **Step 3: Add `social_email_prompt` and `social_email_confirm` views to `custom_user/views.py` and wire `custom_user/urls.py`**

Append to `custom_user/views.py`:

```python
from datetime import timedelta as _timedelta
from django.contrib import messages as _django_messages
from django.urls import reverse as _reverse
from django.utils import timezone as _timezone
from django.utils.http import urlquote as _urlquote
from django.views.decorators.cache import never_cache as _never_cache
from django.views.decorators.http import require_http_methods as _require_http_methods
from social_django.models import Code as _SocialCode, Partial as _SocialPartial

from custom_user.social_email import (
    SOCIAL_EMAIL_TOKEN_TTL_SECONDS,
    SocialEmailForm,
    get_provider_label,
    is_code_valid_for_partial,
    is_partial_valid,
    issue_confirmation_code_and_send_email,
)


@_never_cache
@_require_http_methods(['GET', 'POST'])
def social_email_prompt(request):
    partial_token = (
        request.POST.get('partial_token') or request.GET.get('partial_token') or ''
    ).strip()
    partial = _SocialPartial.load(partial_token) if partial_token else None
    if not is_partial_valid(partial):
        _django_messages.error(
            request,
            'Сессия авторизации истекла или недействительна. Пожалуйста, войдите через соцсеть ещё раз.',
            extra_tags='social-auth',
        )
        return HttpResponseRedirect(_reverse('account_login'))

    provider_label = get_provider_label(partial.backend)
    pending_email = (partial.kwargs or {}).get('pending_email', '')
    error_message = None

    if request.method == 'POST':
        action = request.POST.get('action', '')
        if action == 'resend' and pending_email:
            ok, err = issue_confirmation_code_and_send_email(request, partial, pending_email)
            if ok:
                return HttpResponseRedirect(
                    '{0}?partial_token={1}&sent=1'.format(
                        _reverse('custom_user:social_email_prompt'),
                        _urlquote(partial.token),
                    )
                )
            error_message = (
                'Превышено количество отправок. Пожалуйста, начните вход через соцсеть заново.'
                if err == 'max_sends'
                else 'Письмо уже отправлено. Подождите минуту перед повторной отправкой.'
            )
            return render(request, 'account/social_email_prompt.html', {
                'partial_token': partial.token,
                'provider_label': provider_label,
                'pending_email': pending_email,
                'sent': True,
                'error_message': error_message,
                'form': SocialEmailForm(initial={'email': pending_email}),
            })

        form = SocialEmailForm(request.POST)
        if form.is_valid():
            email = form.cleaned_data['email']
            ok, err = issue_confirmation_code_and_send_email(request, partial, email)
            if ok:
                return HttpResponseRedirect(
                    '{0}?partial_token={1}&sent=1'.format(
                        _reverse('custom_user:social_email_prompt'),
                        _urlquote(partial.token),
                    )
                )
            error_message = (
                'Превышено количество отправок. Пожалуйста, начните вход через соцсеть заново.'
                if err == 'max_sends'
                else 'Письмо уже отправлено. Подождите минуту перед повторной отправкой.'
            )
            return render(request, 'account/social_email_prompt.html', {
                'partial_token': partial.token,
                'provider_label': provider_label,
                'pending_email': pending_email or email,
                'sent': False,
                'error_message': error_message,
                'form': form,
            })
        return render(request, 'account/social_email_prompt.html', {
            'partial_token': partial.token,
            'provider_label': provider_label,
            'pending_email': pending_email,
            'sent': False,
            'error_message': error_message,
            'form': form,
        })

    show_sent = (request.GET.get('sent') == '1') and bool(pending_email) and (request.GET.get('change') != '1')
    form = SocialEmailForm(initial={'email': pending_email} if pending_email else None)
    return render(request, 'account/social_email_prompt.html', {
        'partial_token': partial.token,
        'provider_label': provider_label,
        'pending_email': pending_email,
        'sent': show_sent,
        'error_message': None,
        'form': form,
    })


@_never_cache
@_require_http_methods(['GET', 'HEAD', 'POST'])
def social_email_confirm(request):
    if request.method == 'HEAD':
        return HttpResponse('', status=200)

    partial_token = (
        request.POST.get('partial_token') or request.GET.get('partial_token') or ''
    ).strip()
    code = (
        request.POST.get('code') or request.GET.get('code') or ''
    ).strip()

    partial = _SocialPartial.load(partial_token) if partial_token else None
    valid, _code_obj, pending_email = is_code_valid_for_partial(partial, code)

    if valid:
        if request.method == 'POST':
            complete_url = '{0}?partial_token={1}&verification_code={2}'.format(
                _reverse('social:complete', args=[partial.backend]),
                _urlquote(partial.token),
                _urlquote(code),
            )
            next_url = (partial.kwargs or {}).get('next_url') or ''
            if next_url:
                complete_url += '&next=' + _urlquote(next_url)
            return HttpResponseRedirect(complete_url)

        return render(request, 'account/social_email_confirm.html', {
            'already_verified': False,
            'partial_token': partial.token,
            'code': code,
            'email': pending_email,
            'provider_label': get_provider_label(partial.backend),
        })

    existing_code = _SocialCode.get_code(code) if code else None
    if (
        existing_code is not None
        and existing_code.verified
        and (_timezone.now() - existing_code.timestamp) <= _timedelta(seconds=SOCIAL_EMAIL_TOKEN_TTL_SECONDS)
    ):
        if request.user.is_authenticated and (request.user.email or '').strip().lower() == existing_code.email.strip().lower():
            return HttpResponseRedirect('/')
        return render(request, 'account/social_email_confirm.html', {
            'already_verified': True,
            'email': existing_code.email,
        })

    _django_messages.error(
        request,
        'Ссылка для подтверждения e-mail недействительна или устарела. Пожалуйста, войдите через соцсеть ещё раз.',
        extra_tags='social-auth',
    )
    return HttpResponseRedirect(_reverse('account_login'))
```

Update `custom_user/urls.py` to mount both routes:

```python
from django.conf.urls import url
from . import views

urlpatterns = [
	url('^/account/saw_message/$', views.SawMessageView.as_view(), name='saw_message'),
	url('admin_commands/exercise-texts/$', views.ExerciseTextEditorView.as_view(), name='exercise_texts_editor'),
	url('admin_commands/exercise-texts/save/$', views.ExerciseTextSaveView.as_view(), name='exercise_texts_save'),
	url('admin_commands/$', views.AdminCommands.as_view(), name='admin_commands'),
	url('update_timezone/$', views.update_timezone, name='update_timezone'),
	url('^add-log-message/$', views.add_log_message, name='add_log_message'),
	url('^force_login/$', views.ForceLogin.as_view(), name='force_login'),
	url('^login/config/$', views.login_config, name='login_config'),
	url(r'^social/email/$', views.social_email_prompt, name='social_email_prompt'),
	url(r'^social/confirm-email/$', views.social_email_confirm, name='social_email_confirm'),
]
```

- [ ] **Step 4: Create `social_email_prompt.html`, `social_email_confirm.html`, and update `login.html`**

Create `home/templates/account/social_email_prompt.html` (UTF-8 no BOM, CRLF):

```html
{% extends "account/base.html" %}

{% block head_title %}Подтверждение e-mail{% endblock %}

{% block content %}
  <div class="container-fluid">
    <div class="row">
      <div class="col-md-2 col-xl-3 d-none d-md-flex"></div>
      <div class="col-md-8 col-xl-5">
        <div style="padding-top:30px; padding-bottom:15px">
          <h3>Подтвердите ваш e-mail</h3>
        </div>
        <div class="col-xl-12">
          {% if error_message %}
            <div class="alert alert-warning" role="alert">{{ error_message }}</div>
          {% endif %}

          {% if sent %}
            <div class="alert alert-success" role="alert">
              Мы отправили письмо со ссылкой для подтверждения на адрес <strong>{{ pending_email }}</strong>.
              Перейдите по ссылке из письма, чтобы завершить вход через {{ provider_label }}.
            </div>
            <p class="text-muted">
              Если письмо не пришло в течение 1–2 минут, проверьте папку «Спам».
            </p>
            <form method="POST" action="{% url 'custom_user:social_email_prompt' %}" style="margin-bottom: 12px;">
              {% csrf_token %}
              <input type="hidden" name="partial_token" value="{{ partial_token }}"/>
              <input type="hidden" name="action" value="resend"/>
              <button class="btn btn-primary btn-block" type="submit">Отправить письмо повторно</button>
            </form>
            <p>
              <a href="{% url 'custom_user:social_email_prompt' %}?partial_token={{ partial_token|urlencode }}&amp;change=1">
                Указать другой e-mail
              </a>
            </p>
          {% else %}
            <p>
              {{ provider_label }} не передал ваш адрес электронной почты.
              Укажите ваш e-mail — мы отправим письмо со ссылкой для подтверждения.
              После этого вы сможете входить через {{ provider_label }} в один клик.
            </p>
            <p class="text-muted" style="font-size: 0.92rem;">
              Если у вас уже есть аккаунт на сайте, укажите e-mail от него — {{ provider_label }} привяжется к вашему существующему аккаунту.
            </p>
            <form method="POST" action="{% url 'custom_user:social_email_prompt' %}">
              {% csrf_token %}
              <input type="hidden" name="partial_token" value="{{ partial_token }}"/>
              {% if form.errors %}
                {% for field in form %}
                  {% for error in field.errors %}
                    <div class="alert alert-danger" role="alert">{{ error|escape }}</div>
                  {% endfor %}
                {% endfor %}
              {% endif %}
              <div class="form-group">
                <input class="form-control form-control-lg"
                       type="email"
                       name="email"
                       id="id_email"
                       value="{{ form.email.value|default:'' }}"
                       placeholder="E-mail"
                       required
                       autofocus="autofocus"
                       autocomplete="email">
              </div>
              <div class="form-group">
                <button class="btn btn-primary btn-lg btn-block" type="submit">Отправить ссылку для подтверждения</button>
              </div>
            </form>
          {% endif %}
        </div>
      </div>
      <div class="col-md-2 col-xl-3 d-none d-md-flex"></div>
    </div>
  </div>
{% endblock %}
```

Create `home/templates/account/social_email_confirm.html` (UTF-8 no BOM, CRLF):

```html
{% extends "account/base.html" %}

{% block head_title %}Подтверждение e-mail{% endblock %}

{% block content %}
  <div class="container-fluid">
    <div class="row">
      <div class="col-md-2 col-xl-3 d-none d-md-flex"></div>
      <div class="col-md-8 col-xl-5">
        <div style="padding-top:30px; padding-bottom:15px">
          <h3>Подтверждение e-mail</h3>
        </div>
        <div class="col-xl-12">
          {% if already_verified %}
            <div class="alert alert-info" role="alert">
              Адрес <strong>{{ email }}</strong> уже подтверждён. Теперь вы можете войти на сайт в один клик через вашу социальную сеть.
            </div>
            <p>
              <a class="btn btn-primary btn-lg btn-block" href="{% url 'account_login' %}">Перейти ко входу</a>
            </p>
          {% else %}
            <p>
              Подтверждаем адрес <strong>{{ email }}</strong> и завершаем вход через {{ provider_label }}...
            </p>
            <form id="social-confirm-form" method="POST" action="{% url 'custom_user:social_email_confirm' %}">
              {% csrf_token %}
              <input type="hidden" name="partial_token" value="{{ partial_token }}"/>
              <input type="hidden" name="code" value="{{ code }}"/>
              <button class="btn btn-primary btn-lg btn-block" type="submit">Подтвердить e-mail и войти</button>
            </form>
            <script>
              (function () {
                var form = document.getElementById('social-confirm-form');
                if (form) { form.submit(); }
              })();
            </script>
          {% endif %}
        </div>
      </div>
      <div class="col-md-2 col-xl-3 d-none d-md-flex"></div>
    </div>
  </div>
{% endblock %}
```

Edit `home/templates/account/login.html` right before `<form class="login" ...>` (lines 16-19) to render Django `messages` alerts cleanly in Russian:

```html
        <div class="col-xl-12">
          {% if messages %}
            {% for message in messages %}
              {% if 'social-auth' in message.tags or 'error' in message.tags %}
                <div class="alert alert-danger" role="alert">
                  {% if message.message == 'This account is already in use.' %}
                    Этот аккаунт социальной сети уже привязан к другому пользователю.
                  {% elif message.message == 'Email verification failed.' %}
                    Не удалось подтвердить e-mail. Пожалуйста, попробуйте войти ещё раз.
                  {% else %}
                    {{ message }}
                  {% endif %}
                </div>
              {% endif %}
            {% endfor %}
          {% endif %}

          <form class="login" method="POST" action="{% url 'account_login' %}">
```

- [ ] **Step 5: Run Task 2 integration tests to verify GREEN**

Run in PowerShell:
```powershell
Set-Location C:\Users\anton\PycharmProjects\le-francais
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
.\tools\bin\micromamba.exe run -p tools\env python manage.py test custom_user.tests.test_pipeline --settings=le_francais.settings.dev
```
Expected: `Ran 11 tests` — `OK` (exit code 0).

---

### Task 3: Full Verification Suite, Django System Check & Encoding/CRLF Audit

**Files:**
- Verify all created and modified files from Tasks 1–2.

**Interfaces:**
- Consumes: All files from Tasks 1–2.
- Produces: Verified test, system-check, syntax, migration-free, and UTF-8/CRLF evidence (no git staging/commit until explicit user instruction).

- [ ] **Step 1: Run `py_compile`, `manage.py check`, and zero-migration verification**

Run in PowerShell:
```powershell
Set-Location C:\Users\anton\PycharmProjects\le-francais
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
$pyFiles = @(
    'custom_user\social_email.py',
    'custom_user\pipeline.py',
    'custom_user\views.py',
    'custom_user\urls.py',
    'le_francais\settings\base.py',
    'custom_user\tests\test_pipeline.py'
)
.\tools\bin\micromamba.exe run -p tools\env python -m py_compile $pyFiles
Write-Output "py_compile exit=$LASTEXITCODE"
.\tools\bin\micromamba.exe run -p tools\env python manage.py check --settings=le_francais.settings.dev
Write-Output "check exit=$LASTEXITCODE"
.\tools\bin\micromamba.exe run -p tools\env python manage.py makemigrations custom_user --check --dry-run --settings=le_francais.settings.dev
Write-Output "makemigrations exit=$LASTEXITCODE"
```
Expected: `py_compile exit=0`, `check exit=0` (0 errors), `No changes detected in app 'custom_user'` (`makemigrations exit=0`).

- [ ] **Step 2: Run full `custom_user.tests.test_pipeline` and `home.test_dual_domain` test suites**

Run in PowerShell:
```powershell
Set-Location C:\Users\anton\PycharmProjects\le-francais
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
.\tools\bin\micromamba.exe run -p tools\env python manage.py test custom_user.tests.test_pipeline --settings=le_francais.settings.dev
Write-Output "pipeline tests exit=$LASTEXITCODE"
.\tools\bin\micromamba.exe run -p tools\env python -c "import os, unittest, django; os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'le_francais.settings.dev'); django.setup(); suite = unittest.defaultTestLoader.loadTestsFromName('home.test_dual_domain'); res = unittest.TextTestRunner(verbosity=2).run(suite); raise SystemExit(0 if res.wasSuccessful() else 1)"
Write-Output "dual_domain tests exit=$LASTEXITCODE"
```
Expected: `custom_user.tests.test_pipeline` `11/11 OK` (`exit=0`) and `home.test_dual_domain` `24/24 OK` (`exit=0`).

- [ ] **Step 3: Audit UTF-8 (no BOM) & CRLF on all new files and inspect `git status`**

Run in PowerShell:
```powershell
Set-Location C:\Users\anton\PycharmProjects\le-francais
$newFiles = @(
    'custom_user\social_email.py',
    'home\templates\account\social_email_prompt.html',
    'home\templates\account\social_email_confirm.html',
    'home\templates\account\email\social_email_confirmation_subject.txt',
    'home\templates\account\email\social_email_confirmation_message.txt',
    'home\templates\account\email\social_email_confirmation_message.html'
)
foreach ($f in $newFiles) {
    $bytes = [System.IO.File]::ReadAllBytes((Resolve-Path $f))
    $hasBom = ($bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF)
    $bareLf = 0
    for ($i = 0; $i -lt $bytes.Length; $i++) {
        if ($bytes[$i] -eq 0x0A -and ($i -eq 0 -or $bytes[$i - 1] -ne 0x0D)) { $bareLf++ }
    }
    Write-Output "$f | BOM=$hasBom | BareLF=$bareLf"
}
git status -s
git diff --stat
```
Expected: Every new file reports `BOM=False | BareLF=0`; `git status -s` shows only the expected modified/untracked files with nothing staged or committed.
