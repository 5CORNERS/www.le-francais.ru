# SES Feedback Auto-Unsubscribe & Anonymous Comment Captcha Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Automatically unsubscribe complaining and permanently bouncing addresses via a cryptographically verified AWS SNS/SES webhook (plus a backfill CLI command for existing suppressed addresses), and block comment-confirmation spam bots by requiring a `django-simple-captcha` image challenge whenever the comment form requires an email address.

**Architecture:** `mass_mailer` gains a `SesFeedbackEvent` audit model, an atomic `unsubscribe_email()` service that disables all six non-essential email switches (`mass_mailer.Profile`, `pybb` topic subscriptions, `pybb` forum subscriptions, `pybb` profile `receive_emails`/`autosubscribe`, `forum.ForumUserPreference.email_on_reply`, and `django_comments_xtd.XtdComment.followup`), a `cryptography`-backed `/ses/event-webhook/` SNS receiver supporting both SES Identity `notificationType` and Configuration Set `eventType`, and an `unsubscribe_ses_suppressed` management command. `home` gains `CaptchaXtdCommentForm` (fail-closed via a thread-local request-user context bound on `/comments/post/` and `/comments/api/comment/`) and a `home/templates/comments/form.html` override rendering the image captcha, refresh button, and inline field errors for anonymous/email-less commenters.

**Tech Stack:** Python 3.7.16, Django 1.11.29, PostgreSQL 16, `cryptography` (X.509 RSA PKCS#1v1.5), `boto3` (`sesv2`), `django-ses==2.0.0`, `django-comments-xtd==2.7.2`, `django-simple-captcha~=0.5.3`, `pybbm`, Micromamba (`tools\bin\micromamba.exe`).

**Spec:** `docs/superpowers/specs/2026-12-29-ses-unsubscribe-and-comment-captcha-design.md`

## Global Constraints

- **Target repository & branch:** `C:\Users\anton\PycharmProjects\le-francais`, branch `feature/ses-unsubscribe-and-comment-captcha` (based on `render`).
- **Python 3.7.16 strict compatibility:** No walrus operator (`:=`), no positional-only parameters (`/`), no `match/case`, no `importlib.metadata` from stdlib.
- **Django 1.11.29 compatibility:** Explicit `on_delete` on every `ForeignKey` / `OneToOneField`; `django.conf.urls.url` regex routing; `django.contrib.postgres.fields.JSONField` for Postgres JSONB columns.
- **Command execution rule (`AGENTS.md` §4):** Never invoke `python.exe` directly. Always run via Micromamba from `C:\Users\anton\PycharmProjects\le-francais` (and ensure portable PostgreSQL on `127.0.0.1:5433` is running first: `.\tools\pgsql\bin\pg_isready.exe -h 127.0.0.1 -p 5433`; if not accepting connections, start it with `.\tools\pgsql\bin\pg_ctl.exe -D tools\data -l tools\postgres.log -o "-p 5433" -w start`):
  ```powershell
  Set-Location C:\Users\anton\PycharmProjects\le-francais
  $env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
  .\tools\bin\micromamba.exe run -p .\tools\env python manage.py test <dotted.test.path>
  ```
- **No new Python/C dependencies:** Do not edit `requirements.txt` or `Dockerfile`; use already-installed `cryptography`, `requests`, `boto3`, `django_ses`, `captcha`, and `django_comments_xtd`.
- **Public repository privacy (`AGENTS.md` §5.8):** Never commit real user email addresses, server IPs, or secret paths in code, tests, comments, or commit messages.
- **Git staging:** Stage specific files by name (`git add <file1> <file2>`), never `git add .` or `git add -A`, and do not push unless asked.

## Review Focus

1. **Display-name / angle-bracket recipient strings in SES or backfill files** (e.g. `"Ivan Petrov <User@Example.COM>"`): `normalize_email_address()` must extract and lowercase `user@example.com` via `email.utils.parseaddr` so `User.objects.filter(email__iexact=...)` matches and `SesFeedbackEvent.email` stores a valid email address. *(Pinned in Task 2)*
2. **SNS `SigningCertURL` hosted on an attacker-controlled `amazonaws.com` S3 bucket or plain HTTP** (e.g. `https://attacker.s3.eu-west-1.amazonaws.com/cert.pem` or `http://sns.eu-west-1.amazonaws.com/cert.pem`): strict host check `^sns\.[a-z0-9-]+\.amazonaws\.com$` + `https` + `.pem` must reject it before any network fetch. *(Pinned in Task 3)*
3. **SNS `Notification` payloads with and without the optional `Subject` key**: AWS SNS omits `Subject` from the signed canonical string when `Subject` is absent/`None`, and includes `Subject\n<value>\n` when non-empty; both shapes must verify cleanly. *(Pinned in Task 3)*
4. **Logged-in user whose `user.email` is empty (`""`)** (e.g. social-auth account without confirmed email): because `comments/form.html` shows the email input when `not request.user.is_authenticated or not request.user.email`, `CaptchaXtdCommentForm` must still require `captcha` for that user so bots cannot bypass captcha with an email-less account. *(Pinned in Task 5)*
5. **Anonymous user clicking "Preview" (`preview`) before "Send" (`post`)**: `django-simple-captcha` consumes a `CaptchaStore` challenge on first valid `.clean()`; re-rendering `comments/preview.html` must issue a fresh challenge in `comments/form.html` so submitting the previewed comment succeeds on the next POST. *(Pinned in Task 5)*

---

## File Map

| File | Action | Responsibility |
|---|---|---|
| `mass_mailer/models.py` | Modify | Add `PROFILE_STATUS_COMPLAINED = 'complained'` to `Profile.status` choices and add `SesFeedbackEvent` audit model |
| `mass_mailer/migrations/0039_sesfeedbackevent_and_profile_status.py` | Create | Database migration for `Profile.status` choices and `SesFeedbackEvent` table |
| `mass_mailer/admin.py` | Modify | Register `SesFeedbackEventAdmin` as read-only in Django Admin |
| `mass_mailer/test_ses_models.py` | Create | Model & admin read-only tests for `SesFeedbackEvent` and `Profile.status` |
| `mass_mailer/ses_unsubscribe.py` | Create | `normalize_email_address()`, `unsubscribe_email()`, and `preview_unsubscribe_email()` across all 6 targets |
| `mass_mailer/test_ses_unsubscribe.py` | Create | Unit tests for `unsubscribe_email()` and `preview_unsubscribe_email()` |
| `mass_mailer/ses_webhook.py` | Create | `cryptography`-backed SNS X.509 verifier and `SesSnsWebhookView` (`/ses/event-webhook/`) |
| `mass_mailer/urls.py` | Modify | Route `^ses/event-webhook/$` to `SesSnsWebhookView.as_view()` |
| `le_francais/settings/base.py` | Modify | Add `AWS_SES_SNS_TOPIC_ARNS` (Task 3) and `COMMENTS_XTD_FORM_CLASS` (Task 5) |
| `mass_mailer/test_ses_webhook.py` | Create | End-to-end cryptographic SNS webhook tests (Complaint, Permanent/Transient Bounce, SubscriptionConfirmation, SSRF/signature/TopicArn rejections) |
| `mass_mailer/management/commands/unsubscribe_ses_suppressed.py` | Create | Backfill CLI command (`--from-ses`, `--file`, `--reasons`, `--dry-run`) |
| `mass_mailer/test_unsubscribe_command.py` | Create | Unit tests for `unsubscribe_ses_suppressed` |
| `home/comment_forms.py` | Create | `comment_requires_captcha()`, `comment_request_user()`, and `CaptchaXtdCommentForm` |
| `home/comment_views.py` | Create | `post_comment_with_captcha` and `CommentCreateWithCaptcha` binding `request.user` |
| `home/templates/comments/form.html` | Create | Comment form template override with conditional captcha, inline refresh button, and field error display |
| `le_francais/urls.py` | Modify | Mount `^captcha/` and wrap `^comments/post/$` & `^comments/api/comment/$` before `django_comments_xtd.urls` |
| `home/test_comment_captcha.py` | Create | Integration tests for anonymous, email-less authenticated, and full authenticated commenting across HTML form, Preview→Send, and REST API |

---

### Task 1: `SesFeedbackEvent` Audit Model, `Profile` Complaint Status & Read-Only Admin

**Files:**
- Modify: `mass_mailer/models.py:62-80` and append `SesFeedbackEvent` at end of `mass_mailer/models.py`
- Create: `mass_mailer/migrations/0039_sesfeedbackevent_and_profile_status.py` (via `makemigrations mass_mailer`)
- Modify: `mass_mailer/admin.py`
- Test: `mass_mailer/test_ses_models.py`

**Interfaces:**
- Consumes: `settings.AUTH_USER_MODEL`, `django.contrib.postgres.fields.JSONField`
- Produces:
  - `mass_mailer.models.PROFILE_STATUS_COMPLAINED = 'complained'`
  - `mass_mailer.models.SesFeedbackEvent` with constants `EVENT_COMPLAINT = 'complaint'`, `EVENT_BOUNCE_PERMANENT = 'bounce_permanent'`, `EVENT_BOUNCE_TRANSIENT = 'bounce_transient'`, `SOURCE_SNS = 'sns'`, `SOURCE_BACKFILL = 'backfill'`

- [ ] **Step 1: Write the failing model and admin tests**

Create `mass_mailer/test_ses_models.py`:

```python
# -*- coding: utf-8 -*-
from django.contrib.admin.sites import AdminSite
from django.test import RequestFactory, TestCase

from custom_user.models import User
from mass_mailer.admin import SesFeedbackEventAdmin
from mass_mailer.models import (
    PROFILE_STATUS_COMPLAINED,
    Profile,
    SesFeedbackEvent,
)


class SesFeedbackEventModelTests(TestCase):
    def test_create_event_and_profile_complained_status(self):
        user = User.objects.create_user(
            username='sesmodeluser',
            email='sesmodel@example.com',
            password='pw',
        )
        profile, _ = Profile.objects.get_or_create(user=user)
        profile.subscribed = False
        profile.status = PROFILE_STATUS_COMPLAINED
        profile.save()
        profile.refresh_from_db()
        self.assertEqual(profile.status, 'complained')

        event = SesFeedbackEvent.objects.create(
            email='sesmodel@example.com',
            user=user,
            event_type=SesFeedbackEvent.EVENT_COMPLAINT,
            subtype='abuse',
            source=SesFeedbackEvent.SOURCE_SNS,
            sns_message_id='sns-msg-1',
            ses_message_id='ses-msg-1',
            feedback_id='fb-1',
            action_taken=True,
            details={'topic_subs_deleted': 2},
        )
        self.assertIn('sesmodel@example.com', str(event))
        self.assertIn('complaint', str(event))
        self.assertEqual(event.details['topic_subs_deleted'], 2)

    def test_admin_is_read_only(self):
        superuser = User.objects.create_superuser(
            username='sesadmin',
            email='sesadmin@example.com',
            password='pw',
        )
        event = SesFeedbackEvent.objects.create(
            email='target@example.com',
            event_type=SesFeedbackEvent.EVENT_BOUNCE_PERMANENT,
        )
        ma = SesFeedbackEventAdmin(SesFeedbackEvent, AdminSite())
        request = RequestFactory().get('/django-admin/mass_mailer/sesfeedbackevent/')
        request.user = superuser
        self.assertFalse(ma.has_add_permission(request))
        self.assertFalse(ma.has_delete_permission(request, obj=event))
```

- [ ] **Step 2: Run test to verify it fails**

Run in PowerShell from `C:\Users\anton\PycharmProjects\le-francais`:
```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
.\tools\bin\micromamba.exe run -p .\tools\env python manage.py test mass_mailer.test_ses_models
```
Expected: FAIL with `ImportError: cannot import name 'SesFeedbackEventAdmin'` / `PROFILE_STATUS_COMPLAINED`.

- [ ] **Step 3: Implement `Profile` status choice, `SesFeedbackEvent`, migration, and `SesFeedbackEventAdmin`**

In `mass_mailer/models.py`, update lines 62-67:
```python
PROFILE_STATUS_OK = 'ok'
PROFILE_STATUS_EMAIL_NOT_EXIST = 'not_exist'
PROFILE_STATUS_COMPLAINED = 'complained'
PROFILE_STATUS_CHOICES = [
	(PROFILE_STATUS_OK, 'OK'),
	(PROFILE_STATUS_EMAIL_NOT_EXIST, 'Email not exist'),
	(PROFILE_STATUS_COMPLAINED, 'Spam complaint'),
]
```

At the end of `mass_mailer/models.py`, append:
```python
from django.contrib.postgres.fields import JSONField as PostgresJSONField


class SesFeedbackEvent(models.Model):
	EVENT_COMPLAINT = 'complaint'
	EVENT_BOUNCE_PERMANENT = 'bounce_permanent'
	EVENT_BOUNCE_TRANSIENT = 'bounce_transient'
	EVENT_CHOICES = [
		(EVENT_COMPLAINT, 'Complaint'),
		(EVENT_BOUNCE_PERMANENT, 'Permanent bounce'),
		(EVENT_BOUNCE_TRANSIENT, 'Transient bounce'),
	]

	SOURCE_SNS = 'sns'
	SOURCE_BACKFILL = 'backfill'
	SOURCE_CHOICES = [
		(SOURCE_SNS, 'SNS webhook'),
		(SOURCE_BACKFILL, 'Backfill CLI'),
	]

	email = models.EmailField(db_index=True)
	user = models.ForeignKey(
		settings.AUTH_USER_MODEL,
		on_delete=models.SET_NULL,
		null=True,
		blank=True,
		related_name='ses_feedback_events',
	)
	event_type = models.CharField(max_length=32, choices=EVENT_CHOICES, db_index=True)
	subtype = models.CharField(max_length=64, blank=True, default='')
	source = models.CharField(max_length=16, choices=SOURCE_CHOICES, default=SOURCE_SNS)
	sns_message_id = models.CharField(max_length=128, blank=True, default='', db_index=True)
	ses_message_id = models.CharField(max_length=128, blank=True, default='')
	feedback_id = models.CharField(max_length=128, blank=True, default='')
	action_taken = models.BooleanField(default=True)
	details = PostgresJSONField(default=dict, blank=True)
	created_at = models.DateTimeField(auto_now_add=True, db_index=True)

	class Meta:
		ordering = ['-created_at']
		verbose_name = 'SES feedback event'
		verbose_name_plural = 'SES feedback events'

	def __str__(self):
		return '{} [{}] ({})'.format(self.email, self.event_type, self.source)
```

In `mass_mailer/admin.py`, import `SesFeedbackEvent` and append:
```python
@admin.register(SesFeedbackEvent)
class SesFeedbackEventAdmin(admin.ModelAdmin):
	list_display = ['created_at', 'email', 'user', 'event_type', 'subtype', 'source', 'action_taken']
	list_filter = ['event_type', 'source', 'action_taken', ('created_at', DateFieldListFilter)]
	search_fields = ['email', 'user__username', 'sns_message_id', 'ses_message_id', 'feedback_id']
	readonly_fields = [
		'created_at', 'email', 'user', 'event_type', 'subtype', 'source',
		'sns_message_id', 'ses_message_id', 'feedback_id', 'action_taken', 'details',
	]

	def has_add_permission(self, request):
		return False

	def has_delete_permission(self, request, obj=None):
		return False
```

Generate the migration (rename to `0039_sesfeedbackevent_and_profile_status.py` if auto-named differently, or pass `--name sesfeedbackevent_and_profile_status`):
```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
.\tools\bin\micromamba.exe run -p .\tools\env python manage.py makemigrations mass_mailer --name sesfeedbackevent_and_profile_status
```

- [ ] **Step 4: Run tests and migration check to verify they pass**

```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
.\tools\bin\micromamba.exe run -p .\tools\env python manage.py makemigrations --check --dry-run
.\tools\bin\micromamba.exe run -p .\tools\env python manage.py test mass_mailer.test_ses_models
```
Expected: No missing migrations; all tests in `mass_mailer.test_ses_models` PASS.

- [ ] **Step 5: Commit**

```powershell
git add mass_mailer/models.py mass_mailer/admin.py mass_mailer/migrations/0039_sesfeedbackevent_and_profile_status.py mass_mailer/test_ses_models.py
git commit -m "feat(mailer): add SesFeedbackEvent audit model and complaint profile status"
```

---

### Task 2: Shared Atomic Unsubscribe Service (`mass_mailer/ses_unsubscribe.py`)

**Files:**
- Create: `mass_mailer/ses_unsubscribe.py`
- Test: `mass_mailer/test_ses_unsubscribe.py`

**Interfaces:**
- Consumes: `mass_mailer.models.{Profile, SesFeedbackEvent, PROFILE_STATUS_COMPLAINED, PROFILE_STATUS_EMAIL_NOT_EXIST}`, `pybb.models.{Topic, ForumSubscription}`, `pybb.util.get_pybb_profile`, `forum.models.ForumUserPreference`, `django_comments_xtd.models.XtdComment`
- Produces:
  - `normalize_email_address(raw_email) -> str`
  - `unsubscribe_email(email, reason, subtype='', source=SesFeedbackEvent.SOURCE_SNS, sns_message_id='', ses_message_id='', feedback_id='', record_event=True) -> dict`
  - `preview_unsubscribe_email(email) -> dict`

- [ ] **Step 1: Write the failing unit tests**

Create `mass_mailer/test_ses_unsubscribe.py`:

```python
# -*- coding: utf-8 -*-
from django.contrib.contenttypes.models import ContentType
from django.contrib.sites.models import Site
from django.test import TestCase
from django.utils import timezone
from django_comments_xtd.models import XtdComment
from pybb import util as pybb_util
from pybb.models import Category, Forum, ForumSubscription, Topic

from custom_user.models import User
from forum.models import ForumUserPreference
from mass_mailer.models import (
    PROFILE_STATUS_COMPLAINED,
    PROFILE_STATUS_EMAIL_NOT_EXIST,
    Profile,
    SesFeedbackEvent,
)
from mass_mailer.ses_unsubscribe import (
    normalize_email_address,
    preview_unsubscribe_email,
    unsubscribe_email,
)


class UnsubscribeEmailServiceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='subuser',
            email='SubUser@Example.com',
            password='pw',
        )
        self.category = Category.objects.create(name='Cat')
        self.forum = Forum.objects.create(name='General', category=self.category)
        self.topic = Topic.objects.create(forum=self.forum, name='Bonjour', user=self.user)
        self.topic.subscribers.add(self.user)
        ForumSubscription.objects.create(
            user=self.user,
            forum=self.forum,
            type=ForumSubscription.TYPE_NOTIFY,
        )
        ForumUserPreference.objects.create(user=self.user, email_on_reply=True)

        pybb_profile = pybb_util.get_pybb_profile(self.user)
        pybb_profile.receive_emails = True
        pybb_profile.autosubscribe = True
        pybb_profile.save()

        self.site = Site.objects.get_current()
        self.ct = ContentType.objects.get_for_model(User)
        self.user_comment = XtdComment.objects.create(
            content_type=self.ct,
            object_pk=str(self.user.pk),
            site=self.site,
            user=self.user,
            user_name=self.user.username,
            user_email='SubUser@Example.com',
            comment='Follow me',
            submit_date=timezone.now(),
            followup=True,
            is_public=True,
        )

    def test_normalize_email_handles_display_name_and_case(self):
        self.assertEqual(
            normalize_email_address('  "Ivan Petrov" <SubUser@Example.COM> '),
            'subuser@example.com',
        )
        self.assertEqual(normalize_email_address('not-an-email'), '')
        self.assertEqual(normalize_email_address(''), '')

    def test_complaint_unsubscribes_all_six_targets_and_logs_event(self):
        result = unsubscribe_email(
            'Ivan <SUBUSER@example.com>',
            reason=SesFeedbackEvent.EVENT_COMPLAINT,
            subtype='abuse',
            sns_message_id='sns-100',
            ses_message_id='ses-100',
            feedback_id='fb-100',
        )
        self.assertFalse(result['duplicate'])
        self.assertEqual(result['email'], 'subuser@example.com')
        self.assertEqual(result['topic_subs_deleted'], 1)
        self.assertEqual(result['forum_subs_deleted'], 1)
        self.assertEqual(result['pybb_profiles_disabled'], 1)
        self.assertEqual(result['forum_prefs_disabled'], 1)
        self.assertEqual(result['comment_followups_disabled'], 1)

        profile = Profile.objects.get(user=self.user)
        self.assertFalse(profile.subscribed)
        self.assertEqual(profile.status, PROFILE_STATUS_COMPLAINED)

        self.assertEqual(self.topic.subscribers.filter(pk=self.user.pk).count(), 0)
        self.assertEqual(ForumSubscription.objects.filter(user=self.user).count(), 0)

        pybb_profile = pybb_util.get_pybb_profile(self.user)
        pybb_profile.refresh_from_db()
        self.assertFalse(pybb_profile.receive_emails)
        self.assertFalse(pybb_profile.autosubscribe)

        pref = ForumUserPreference.objects.get(user=self.user)
        self.assertFalse(pref.email_on_reply)

        self.user_comment.refresh_from_db()
        self.assertFalse(self.user_comment.followup)

        events = SesFeedbackEvent.objects.filter(email='subuser@example.com')
        self.assertEqual(events.count(), 1)
        self.assertTrue(events[0].action_taken)

    def test_duplicate_sns_message_id_is_idempotent_noop(self):
        unsubscribe_email(
            'subuser@example.com',
            reason=SesFeedbackEvent.EVENT_COMPLAINT,
            sns_message_id='sns-dup-1',
        )
        second = unsubscribe_email(
            'subuser@example.com',
            reason=SesFeedbackEvent.EVENT_COMPLAINT,
            sns_message_id='sns-dup-1',
        )
        self.assertTrue(second['duplicate'])
        self.assertEqual(
            SesFeedbackEvent.objects.filter(sns_message_id='sns-dup-1').count(),
            1,
        )

    def test_permanent_bounce_does_not_downgrade_existing_complained_status(self):
        unsubscribe_email(
            'subuser@example.com',
            reason=SesFeedbackEvent.EVENT_COMPLAINT,
            sns_message_id='sns-c1',
        )
        unsubscribe_email(
            'subuser@example.com',
            reason=SesFeedbackEvent.EVENT_BOUNCE_PERMANENT,
            subtype='General',
            sns_message_id='sns-b1',
        )
        profile = Profile.objects.get(user=self.user)
        self.assertEqual(profile.status, PROFILE_STATUS_COMPLAINED)

    def test_unknown_email_creates_standalone_profile_and_disables_anon_comment_followup(self):
        anon_comment = XtdComment.objects.create(
            content_type=self.ct,
            object_pk=str(self.user.pk),
            site=self.site,
            user=None,
            user_name='Visitor',
            user_email='visitor@example.org',
            comment='Anon followup',
            submit_date=timezone.now(),
            followup=True,
            is_public=True,
        )
        result = unsubscribe_email(
            'visitor@example.org',
            reason=SesFeedbackEvent.EVENT_BOUNCE_PERMANENT,
            subtype='NoEmail',
            sns_message_id='sns-anon-1',
        )
        self.assertEqual(result['users_matched'], 0)
        self.assertEqual(result['comment_followups_disabled'], 1)
        anon_comment.refresh_from_db()
        self.assertFalse(anon_comment.followup)

        standalone = Profile.objects.get(user__isnull=True, _email='visitor@example.org')
        self.assertFalse(standalone.subscribed)
        self.assertEqual(standalone.status, PROFILE_STATUS_EMAIL_NOT_EXIST)

    def test_preview_unsubscribe_does_not_mutate_database(self):
        summary = preview_unsubscribe_email('subuser@example.com')
        self.assertEqual(summary['users_matched'], 1)
        self.assertEqual(summary['topic_subs'], 1)
        self.assertEqual(summary['forum_subs'], 1)
        self.assertEqual(summary['comment_followups'], 1)
        self.assertEqual(self.topic.subscribers.filter(pk=self.user.pk).count(), 1)
        self.assertEqual(SesFeedbackEvent.objects.count(), 0)
```

- [ ] **Step 2: Run test to verify it fails**

```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
.\tools\bin\micromamba.exe run -p .\tools\env python manage.py test mass_mailer.test_ses_unsubscribe
```
Expected: FAIL with `ModuleNotFoundError: No module named 'mass_mailer.ses_unsubscribe'`.

- [ ] **Step 3: Implement `mass_mailer/ses_unsubscribe.py`**

Create `mass_mailer/ses_unsubscribe.py`:

```python
# -*- coding: utf-8 -*-
from email.utils import parseaddr

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.validators import validate_email as django_validate_email
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django_comments_xtd.models import XtdComment
from pybb import util as pybb_util
from pybb.models import ForumSubscription, Topic

from forum.models import ForumUserPreference
from mass_mailer.models import (
    PROFILE_STATUS_COMPLAINED,
    PROFILE_STATUS_EMAIL_NOT_EXIST,
    Profile,
    SesFeedbackEvent,
)

User = get_user_model()
TopicSubscription = Topic.subscribers.through


def normalize_email_address(raw_email):
    """Extract and lowercase an RFC-5322 email address, or return '' if invalid."""
    if not raw_email:
        return ''
    _, addr = parseaddr(str(raw_email).strip())
    candidate = (addr or '').strip().lower()
    if not candidate:
        return ''
    try:
        django_validate_email(candidate)
    except ValidationError:
        return ''
    return candidate


def _append_profile_comment(existing, note):
    prefix = (existing or '').strip()
    combined = '{}; {}'.format(prefix, note) if prefix else note
    return combined[:1024]


def _target_profile_status(current_status, reason):
    if current_status == PROFILE_STATUS_COMPLAINED:
        return PROFILE_STATUS_COMPLAINED
    if reason == SesFeedbackEvent.EVENT_COMPLAINT:
        return PROFILE_STATUS_COMPLAINED
    return PROFILE_STATUS_EMAIL_NOT_EXIST


def preview_unsubscribe_email(raw_email):
    """Read-only inspection of how many active subscriptions match `raw_email`."""
    email = normalize_email_address(raw_email)
    if not email:
        return {
            'email': '',
            'users_matched': 0,
            'mailer_profiles_subscribed': 0,
            'topic_subs': 0,
            'forum_subs': 0,
            'pybb_profiles_enabled': 0,
            'forum_prefs_enabled': 0,
            'comment_followups': 0,
        }

    users = list(User.objects.filter(email__iexact=email))
    pybb_enabled = 0
    prefs_enabled = 0
    for user in users:
        pybb_prof = pybb_util.get_pybb_profile(user)
        if getattr(pybb_prof, 'receive_emails', True) or getattr(pybb_prof, 'autosubscribe', False):
            pybb_enabled += 1
        pref = ForumUserPreference.objects.filter(user=user).first()
        if pref is None or pref.email_on_reply:
            prefs_enabled += 1

    comment_q = Q(user_email__iexact=email)
    if users:
        comment_q = comment_q | Q(user__in=users)

    mailer_q = Q(user__isnull=True, _email__iexact=email, subscribed=True)
    if users:
        mailer_q = mailer_q | Q(user__in=users, subscribed=True)

    return {
        'email': email,
        'users_matched': len(users),
        'mailer_profiles_subscribed': Profile.objects.filter(mailer_q).count(),
        'topic_subs': TopicSubscription.objects.filter(user__in=users).count() if users else 0,
        'forum_subs': ForumSubscription.objects.filter(user__in=users).count() if users else 0,
        'pybb_profiles_enabled': pybb_enabled,
        'forum_prefs_enabled': prefs_enabled,
        'comment_followups': XtdComment.objects.filter(comment_q, followup=True).count(),
    }


def unsubscribe_email(
    raw_email,
    reason,
    subtype='',
    source=SesFeedbackEvent.SOURCE_SNS,
    sns_message_id='',
    ses_message_id='',
    feedback_id='',
    record_event=True,
):
    """Atomically disable all non-essential email subscriptions for `raw_email`."""
    email = normalize_email_address(raw_email)
    if not email:
        return {'email': '', 'skipped': True, 'duplicate': False}

    with transaction.atomic():
        if sns_message_id and SesFeedbackEvent.objects.filter(
            sns_message_id=sns_message_id,
            email=email,
        ).exists():
            return {'email': email, 'skipped': False, 'duplicate': True}

        users = list(User.objects.filter(email__iexact=email))
        note = 'SES {} ({}) at {}'.format(
            reason,
            subtype or source,
            timezone.now().strftime('%Y-%m-%d %H:%M UTC'),
        )

        mailer_updated = 0
        for user in users:
            profile, _ = Profile.objects.get_or_create(user=user)
            new_status = _target_profile_status(profile.status, reason)
            if profile.subscribed or profile.status != new_status:
                mailer_updated += 1
            profile.subscribed = False
            profile.status = new_status
            profile.comment = _append_profile_comment(profile.comment, note)
            profile.save(update_fields=['subscribed', 'status', 'comment'])

        standalone_profiles = list(
            Profile.objects.filter(user__isnull=True, _email__iexact=email)
        )
        for profile in standalone_profiles:
            new_status = _target_profile_status(profile.status, reason)
            if profile.subscribed or profile.status != new_status:
                mailer_updated += 1
            profile.subscribed = False
            profile.status = new_status
            profile.comment = _append_profile_comment(profile.comment, note)
            profile.save(update_fields=['subscribed', 'status', 'comment'])

        if not users and not standalone_profiles:
            Profile.objects.create(
                user=None,
                _email=email,
                subscribed=False,
                status=_target_profile_status(None, reason),
                comment=note,
            )
            mailer_updated += 1

        topic_subs_deleted = 0
        forum_subs_deleted = 0
        pybb_profiles_disabled = 0
        forum_prefs_disabled = 0

        if users:
            topic_subs_deleted, _ = TopicSubscription.objects.filter(user__in=users).delete()
            forum_subs_deleted, _ = ForumSubscription.objects.filter(user__in=users).delete()

            for user in users:
                pybb_prof = pybb_util.get_pybb_profile(user)
                if pybb_prof is not None:
                    changed_fields = []
                    if getattr(pybb_prof, 'receive_emails', False):
                        pybb_prof.receive_emails = False
                        changed_fields.append('receive_emails')
                    if getattr(pybb_prof, 'autosubscribe', False):
                        pybb_prof.autosubscribe = False
                        changed_fields.append('autosubscribe')
                    if changed_fields:
                        pybb_prof.save(update_fields=changed_fields)
                        pybb_profiles_disabled += 1

                pref, created = ForumUserPreference.objects.get_or_create(
                    user=user,
                    defaults={'email_on_reply': False},
                )
                if created:
                    forum_prefs_disabled += 1
                elif pref.email_on_reply:
                    pref.email_on_reply = False
                    pref.save(update_fields=['email_on_reply'])
                    forum_prefs_disabled += 1

        comment_q = Q(user_email__iexact=email)
        if users:
            comment_q = comment_q | Q(user__in=users)
        comment_followups_disabled = XtdComment.objects.filter(
            comment_q,
            followup=True,
        ).update(followup=False)

        summary = {
            'email': email,
            'skipped': False,
            'duplicate': False,
            'users_matched': len(users),
            'mailer_profiles_updated': mailer_updated,
            'topic_subs_deleted': topic_subs_deleted,
            'forum_subs_deleted': forum_subs_deleted,
            'pybb_profiles_disabled': pybb_profiles_disabled,
            'forum_prefs_disabled': forum_prefs_disabled,
            'comment_followups_disabled': comment_followups_disabled,
        }

        if record_event:
            SesFeedbackEvent.objects.create(
                email=email,
                user=users[0] if len(users) == 1 else None,
                event_type=reason,
                subtype=(subtype or '')[:64],
                source=source,
                sns_message_id=(sns_message_id or '')[:128],
                ses_message_id=(ses_message_id or '')[:128],
                feedback_id=(feedback_id or '')[:128],
                action_taken=True,
                details=summary,
            )

        return summary
```

- [ ] **Step 4: Run tests to verify they pass**

```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
.\tools\bin\micromamba.exe run -p .\tools\env python manage.py test mass_mailer.test_ses_unsubscribe
```
Expected: All 6 tests in `mass_mailer.test_ses_unsubscribe` PASS.

- [ ] **Step 5: Commit**

```powershell
git add mass_mailer/ses_unsubscribe.py mass_mailer/test_ses_unsubscribe.py
git commit -m "feat(mailer): add atomic SES unsubscribe service across mailer, forum and comments"
```

---

### Task 3: `cryptography`-Backed AWS SNS/SES Webhook (`/ses/event-webhook/`)

**Files:**
- Create: `mass_mailer/ses_webhook.py`
- Modify: `mass_mailer/urls.py`
- Modify: `le_francais/settings/base.py:382-395`
- Test: `mass_mailer/test_ses_webhook.py`

**Interfaces:**
- Consumes: `mass_mailer.ses_unsubscribe.{normalize_email_address, unsubscribe_email}`, `mass_mailer.models.SesFeedbackEvent`, `django_ses.signals.{bounce_received, complaint_received}`, `settings.AWS_SES_SNS_TOPIC_ARNS`
- Produces:
  - `mass_mailer.ses_webhook.SesSnsWebhookView` mounted at `/ses/event-webhook/` (`reverse('mass_mailer:ses_event_webhook')`)
  - `mass_mailer.ses_webhook.is_trusted_sns_cert_url(url) -> bool`
  - `mass_mailer.ses_webhook.verify_sns_signature(notification) -> bool`

- [ ] **Step 1: Write the failing cryptographic webhook tests**

Create `mass_mailer/test_ses_webhook.py`:

```python
# -*- coding: utf-8 -*-
import base64
import datetime
import json
from unittest.mock import MagicMock, patch

from cryptography import x509
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID
from django.test import TestCase, override_settings
from pybb.models import Category, Forum, Topic

from custom_user.models import User
from mass_mailer import ses_webhook
from mass_mailer.models import PROFILE_STATUS_COMPLAINED, Profile, SesFeedbackEvent


def _generate_test_cert():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048, backend=default_backend())
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, u'sns.eu-west-1.amazonaws.com')])
    now = datetime.datetime.utcnow()
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=7))
        .sign(key, hashes.SHA256(), default_backend())
    )
    pem = cert.public_bytes(serialization.Encoding.PEM)
    return key, pem


class SesSnsWebhookTests(TestCase):
    CERT_URL = 'https://sns.eu-west-1.amazonaws.com/SimpleNotificationService-test.pem'
    TOPIC_ARN = 'arn:aws:sns:eu-west-1:123456789012:le-francais-ses-feedback'

    @classmethod
    def setUpClass(cls):
        super(SesSnsWebhookTests, cls).setUpClass()
        cls.priv_key, cls.cert_pem = _generate_test_cert()

    def setUp(self):
        ses_webhook._CERT_CACHE.clear()
        self.user = User.objects.create_user(
            username='hookuser',
            email='hookuser@example.com',
            password='pw',
        )
        cat = Category.objects.create(name='Cat')
        forum = Forum.objects.create(name='Forum', category=cat)
        self.topic = Topic.objects.create(forum=forum, name='Topic', user=self.user)
        self.topic.subscribers.add(self.user)

    def _sign_envelope(self, payload, sig_version='1'):
        env = dict(payload)
        env.setdefault('SigningCertURL', self.CERT_URL)
        env.setdefault('SignatureVersion', sig_version)
        env.setdefault('TopicArn', self.TOPIC_ARN)
        env.setdefault('Timestamp', '2026-12-29T12:00:00.000Z')
        env.setdefault('MessageId', 'msg-001')

        canonical = ses_webhook.build_sns_canonical_bytes(env)
        algo = hashes.SHA1() if sig_version == '1' else hashes.SHA256()
        sig = self.priv_key.sign(canonical, padding.PKCS1v15(), algo)
        env['Signature'] = base64.b64encode(sig).decode('ascii')
        return env

    def _mock_cert_response(self):
        resp = MagicMock()
        resp.status_code = 200
        resp.content = self.cert_pem
        return resp

    def test_rejects_s3_or_http_signing_cert_urls_without_network_fetch(self):
        for bad_url in (
            'https://attacker.s3.eu-west-1.amazonaws.com/cert.pem',
            'http://sns.eu-west-1.amazonaws.com/SimpleNotificationService-1.pem',
            'https://sns.eu-west-1.amazonaws.com.evil.org/SimpleNotificationService-1.pem',
            'https://sns.eu-west-1.amazonaws.com/not-a-pem.txt',
        ):
            self.assertFalse(ses_webhook.is_trusted_sns_cert_url(bad_url), bad_url)

        env = self._sign_envelope({
            'Type': 'Notification',
            'SigningCertURL': 'https://attacker.s3.eu-west-1.amazonaws.com/cert.pem',
            'Message': json.dumps({'notificationType': 'Complaint'}),
        })
        with patch('mass_mailer.ses_webhook.requests.get') as mock_get:
            resp = self.client.post(
                '/ses/event-webhook/',
                data=json.dumps(env),
                content_type='application/json',
            )
            self.assertEqual(resp.status_code, 400)
            mock_get.assert_not_called()
        self.assertEqual(self.topic.subscribers.count(), 1)

    def test_subscription_confirmation_fetches_subscribe_url(self):
        sub_url = 'https://sns.eu-west-1.amazonaws.com/?Action=ConfirmSubscription&Token=abc'
        env = self._sign_envelope({
            'Type': 'SubscriptionConfirmation',
            'Token': 'abc',
            'Message': 'Confirm subscription',
            'SubscribeURL': sub_url,
        })
        with patch('mass_mailer.ses_webhook.requests.get') as mock_get:
            confirm_resp = MagicMock(status_code=200)
            mock_get.side_effect = [self._mock_cert_response(), confirm_resp]
            resp = self.client.post(
                '/ses/event-webhook/',
                data=json.dumps(env),
                content_type='application/json',
            )
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(mock_get.call_count, 2)
            self.assertEqual(mock_get.call_args_list[1][0][0], sub_url)

    def test_identity_complaint_without_subject_and_configset_complaint_with_subject(self):
        # 1) Identity notification (`notificationType`, no Subject key, SHA1 SignatureVersion 1)
        msg1 = {
            'notificationType': 'Complaint',
            'mail': {'messageId': 'ses-id-1'},
            'complaint': {
                'feedbackId': 'fb-1',
                'complaintFeedbackType': 'abuse',
                'complainedRecipients': [{'emailAddress': 'hookuser@example.com'}],
            },
        }
        env1 = self._sign_envelope({'Type': 'Notification', 'MessageId': 'sns-1', 'Message': json.dumps(msg1)})
        with patch('mass_mailer.ses_webhook.requests.get', return_value=self._mock_cert_response()):
            resp1 = self.client.post('/ses/event-webhook/', data=json.dumps(env1), content_type='application/json')
        self.assertEqual(resp1.status_code, 200)
        self.assertEqual(self.topic.subscribers.filter(pk=self.user.pk).count(), 0)
        self.assertEqual(Profile.objects.get(user=self.user).status, PROFILE_STATUS_COMPLAINED)

        # 2) Configuration Set event (`eventType`, non-empty Subject, SHA256 SignatureVersion 2)
        other = User.objects.create_user(username='otheruser', email='other@example.com', password='pw')
        self.topic.subscribers.add(other)
        msg2 = {
            'eventType': 'Complaint',
            'mail': {'messageId': 'ses-id-2'},
            'complaint': {
                'feedbackId': 'fb-2',
                'complaintFeedbackType': 'abuse',
                'complainedRecipients': [{'emailAddress': 'other@example.com'}],
            },
        }
        env2 = self._sign_envelope(
            {
                'Type': 'Notification',
                'MessageId': 'sns-2',
                'Subject': 'Amazon SES Email Event Notification',
                'Message': json.dumps(msg2),
            },
            sig_version='2',
        )
        with patch('mass_mailer.ses_webhook.requests.get', return_value=self._mock_cert_response()):
            resp2 = self.client.post('/ses/event-webhook/', data=json.dumps(env2), content_type='application/json')
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(self.topic.subscribers.filter(pk=other.pk).count(), 0)

    def test_permanent_bounce_unsubscribes_but_transient_bounce_does_not(self):
        transient_msg = {
            'notificationType': 'Bounce',
            'mail': {'messageId': 'ses-t1'},
            'bounce': {
                'bounceType': 'Transient',
                'bounceSubType': 'MailboxFull',
                'feedbackId': 'fb-t1',
                'bouncedRecipients': [{'emailAddress': 'hookuser@example.com'}],
            },
        }
        env_t = self._sign_envelope({'Type': 'Notification', 'MessageId': 'sns-t1', 'Message': json.dumps(transient_msg)})
        with patch('mass_mailer.ses_webhook.requests.get', return_value=self._mock_cert_response()):
            resp_t = self.client.post('/ses/event-webhook/', data=json.dumps(env_t), content_type='application/json')
        self.assertEqual(resp_t.status_code, 200)
        self.assertEqual(self.topic.subscribers.filter(pk=self.user.pk).count(), 1)
        ev = SesFeedbackEvent.objects.get(sns_message_id='sns-t1')
        self.assertFalse(ev.action_taken)
        self.assertEqual(ev.event_type, SesFeedbackEvent.EVENT_BOUNCE_TRANSIENT)

        perm_msg = {
            'notificationType': 'Bounce',
            'mail': {'messageId': 'ses-p1'},
            'bounce': {
                'bounceType': 'Permanent',
                'bounceSubType': 'General',
                'feedbackId': 'fb-p1',
                'bouncedRecipients': [{'emailAddress': 'hookuser@example.com'}],
            },
        }
        env_p = self._sign_envelope({'Type': 'Notification', 'MessageId': 'sns-p1', 'Message': json.dumps(perm_msg)})
        with patch('mass_mailer.ses_webhook.requests.get', return_value=self._mock_cert_response()):
            resp_p = self.client.post('/ses/event-webhook/', data=json.dumps(env_p), content_type='application/json')
        self.assertEqual(resp_p.status_code, 200)
        self.assertEqual(self.topic.subscribers.filter(pk=self.user.pk).count(), 0)

    @override_settings(AWS_SES_SNS_TOPIC_ARNS=['arn:aws:sns:eu-west-1:999999999999:allowed-topic'])
    def test_rejects_tampered_signature_and_disallowed_topic_arn(self):
        msg = {
            'notificationType': 'Complaint',
            'mail': {'messageId': 'ses-x'},
            'complaint': {'complainedRecipients': [{'emailAddress': 'hookuser@example.com'}]},
        }
        env = self._sign_envelope({'Type': 'Notification', 'MessageId': 'sns-x', 'Message': json.dumps(msg)})
        with patch('mass_mailer.ses_webhook.requests.get', return_value=self._mock_cert_response()):
            resp_forbidden = self.client.post('/ses/event-webhook/', data=json.dumps(env), content_type='application/json')
        self.assertEqual(resp_forbidden.status_code, 403)
        self.assertEqual(self.topic.subscribers.filter(pk=self.user.pk).count(), 1)

        env_tampered = dict(env)
        env_tampered['Message'] = json.dumps({'notificationType': 'Delivery'})
        with override_settings(AWS_SES_SNS_TOPIC_ARNS=[]):
            with patch('mass_mailer.ses_webhook.requests.get', return_value=self._mock_cert_response()):
                resp_bad = self.client.post('/ses/event-webhook/', data=json.dumps(env_tampered), content_type='application/json')
        self.assertEqual(resp_bad.status_code, 400)
```

- [ ] **Step 2: Run test to verify it fails**

```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
.\tools\bin\micromamba.exe run -p .\tools\env python manage.py test mass_mailer.test_ses_webhook
```
Expected: FAIL with `ImportError: cannot import name 'ses_webhook'`.

- [ ] **Step 3: Implement `mass_mailer/ses_webhook.py`, wire `/ses/event-webhook/`, and add `AWS_SES_SNS_TOPIC_ARNS` setting**

Create `mass_mailer/ses_webhook.py`:

```python
# -*- coding: utf-8 -*-
import base64
import collections
import json
import logging
import re
from urllib.parse import urlparse

import requests
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from django.conf import settings
from django.contrib.auth import get_user_model
from django.http import HttpResponse, HttpResponseBadRequest, HttpResponseForbidden
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from django.views.generic import View
from django_ses import signals as ses_signals

from mass_mailer.models import SesFeedbackEvent
from mass_mailer.ses_unsubscribe import normalize_email_address, unsubscribe_email

logger = logging.getLogger(__name__)
User = get_user_model()

_SNS_HOST_RE = re.compile(r'^sns\.[a-z0-9-]+\.amazonaws\.com$')
_CERT_CACHE = collections.OrderedDict()
_CERT_CACHE_MAX = 32


def is_trusted_sns_url(url):
    if not url or not isinstance(url, str):
        return False
    parsed = urlparse(url)
    if parsed.scheme != 'https':
        return False
    host = (parsed.hostname or '').lower()
    return bool(_SNS_HOST_RE.match(host))


def is_trusted_sns_cert_url(url):
    if not is_trusted_sns_url(url):
        return False
    path = urlparse(url).path or ''
    return path.endswith('.pem')


def build_sns_canonical_bytes(notification):
    msg_type = notification.get('Type')
    if msg_type == 'Notification':
        fields = ('Message', 'MessageId', 'Subject', 'Timestamp', 'TopicArn', 'Type')
    elif msg_type in ('SubscriptionConfirmation', 'UnsubscribeConfirmation'):
        fields = ('Message', 'MessageId', 'SubscribeURL', 'Timestamp', 'Token', 'TopicArn', 'Type')
    else:
        return None

    chunks = []
    for field in fields:
        value = notification.get(field)
        if value is None or value == '':
            if field == 'Subject':
                continue
            if value is None:
                continue
        chunks.append(field)
        chunks.append('\n')
        chunks.append(str(value))
        chunks.append('\n')
    return ''.join(chunks).encode('utf-8')


def _load_signing_certificate(cert_url):
    if cert_url in _CERT_CACHE:
        return _CERT_CACHE[cert_url]

    try:
        resp = requests.get(cert_url, timeout=5)
    except requests.RequestException as exc:
        logger.warning('Failed to fetch SNS signing certificate %s: %s', cert_url, exc)
        return None

    if resp.status_code != 200:
        logger.warning('SNS signing certificate HTTP %s from %s', resp.status_code, cert_url)
        return None

    try:
        cert = x509.load_pem_x509_certificate(resp.content, default_backend())
    except ValueError as exc:
        logger.warning('Invalid X.509 certificate from %s: %s', cert_url, exc)
        return None

    if len(_CERT_CACHE) >= _CERT_CACHE_MAX:
        _CERT_CACHE.popitem(last=False)
    _CERT_CACHE[cert_url] = cert
    return cert


def verify_sns_signature(notification):
    cert_url = notification.get('SigningCertURL')
    if not is_trusted_sns_cert_url(cert_url):
        logger.warning('Rejected untrusted SNS SigningCertURL: %s', cert_url)
        return False

    sig_version = str(notification.get('SignatureVersion', ''))
    if sig_version == '1':
        hash_algo = hashes.SHA1()
    elif sig_version == '2':
        hash_algo = hashes.SHA256()
    else:
        logger.warning('Unsupported SNS SignatureVersion: %s', sig_version)
        return False

    raw_sig = notification.get('Signature')
    if not raw_sig:
        return False
    try:
        signature = base64.b64decode(raw_sig)
    except (ValueError, TypeError):
        return False

    canonical = build_sns_canonical_bytes(notification)
    if not canonical:
        return False

    cert = _load_signing_certificate(cert_url)
    if cert is None:
        return False

    try:
        cert.public_key().verify(signature, canonical, padding.PKCS1v15(), hash_algo)
    except InvalidSignature:
        logger.warning('Invalid SNS signature for MessageId=%s', notification.get('MessageId'))
        return False
    return True


@method_decorator(csrf_exempt, name='dispatch')
class SesSnsWebhookView(View):
    http_method_names = ['post']

    def post(self, request, *args, **kwargs):
        raw_body = request.body
        try:
            notification = json.loads(raw_body.decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            return HttpResponseBadRequest('Invalid JSON.')

        if not isinstance(notification, dict):
            return HttpResponseBadRequest('Expected JSON object.')

        if not verify_sns_signature(notification):
            return HttpResponseBadRequest('SNS signature verification failed.')

        allowed_arns = getattr(settings, 'AWS_SES_SNS_TOPIC_ARNS', None) or []
        topic_arn = notification.get('TopicArn', '')
        if allowed_arns and topic_arn not in allowed_arns:
            logger.warning('Rejected SNS notification from unapproved TopicArn: %s', topic_arn)
            return HttpResponseForbidden('Unapproved TopicArn.')

        msg_type = notification.get('Type')
        if msg_type == 'SubscriptionConfirmation':
            sub_url = notification.get('SubscribeURL', '')
            if not is_trusted_sns_url(sub_url):
                return HttpResponseBadRequest('Untrusted SubscribeURL.')
            try:
                requests.get(sub_url, timeout=10)
            except requests.RequestException as exc:
                logger.error('Failed to confirm SNS subscription: %s', exc)
                return HttpResponseBadRequest('Subscription confirmation failed.')
            return HttpResponse('OK')

        if msg_type == 'Notification':
            self._process_notification(notification, raw_body)

        return HttpResponse('OK')

    def _process_notification(self, notification, raw_body):
        raw_message = notification.get('Message', '')
        try:
            message = json.loads(raw_message)
        except (ValueError, TypeError):
            logger.info('Ignoring non-JSON SNS Message (MessageId=%s)', notification.get('MessageId'))
            return

        if not isinstance(message, dict):
            return

        sns_message_id = notification.get('MessageId', '')
        mail_obj = message.get('mail') or {}
        ses_message_id = mail_obj.get('messageId', '')
        kind = (message.get('eventType') or message.get('notificationType') or '').strip().lower()

        if kind == 'complaint':
            complaint_obj = message.get('complaint') or {}
            subtype = complaint_obj.get('complaintFeedbackType') or ''
            feedback_id = complaint_obj.get('feedbackId') or ''
            for rec in complaint_obj.get('complainedRecipients') or []:
                addr = rec.get('emailAddress') if isinstance(rec, dict) else ''
                if addr:
                    unsubscribe_email(
                        addr,
                        reason=SesFeedbackEvent.EVENT_COMPLAINT,
                        subtype=subtype,
                        source=SesFeedbackEvent.SOURCE_SNS,
                        sns_message_id=sns_message_id,
                        ses_message_id=ses_message_id,
                        feedback_id=feedback_id,
                    )
            ses_signals.complaint_received.send(
                sender=self.__class__,
                mail_obj=mail_obj,
                complaint_obj=complaint_obj,
                raw_message=raw_body,
            )

        elif kind == 'bounce':
            bounce_obj = message.get('bounce') or {}
            bounce_type = (bounce_obj.get('bounceType') or '').strip()
            subtype = bounce_obj.get('bounceSubType') or ''
            feedback_id = bounce_obj.get('feedbackId') or ''

            if bounce_type.lower() == 'permanent':
                for rec in bounce_obj.get('bouncedRecipients') or []:
                    addr = rec.get('emailAddress') if isinstance(rec, dict) else ''
                    if addr:
                        unsubscribe_email(
                            addr,
                            reason=SesFeedbackEvent.EVENT_BOUNCE_PERMANENT,
                            subtype=subtype,
                            source=SesFeedbackEvent.SOURCE_SNS,
                            sns_message_id=sns_message_id,
                            ses_message_id=ses_message_id,
                            feedback_id=feedback_id,
                        )
            else:
                for rec in bounce_obj.get('bouncedRecipients') or []:
                    addr = normalize_email_address(rec.get('emailAddress') if isinstance(rec, dict) else '')
                    if addr and not (
                        sns_message_id and SesFeedbackEvent.objects.filter(
                            sns_message_id=sns_message_id,
                            email=addr,
                        ).exists()
                    ):
                        matched_user = User.objects.filter(email__iexact=addr).first()
                        SesFeedbackEvent.objects.create(
                            email=addr,
                            user=matched_user,
                            event_type=SesFeedbackEvent.EVENT_BOUNCE_TRANSIENT,
                            subtype=(subtype or bounce_type)[:64],
                            source=SesFeedbackEvent.SOURCE_SNS,
                            sns_message_id=(sns_message_id or '')[:128],
                            ses_message_id=(ses_message_id or '')[:128],
                            feedback_id=(feedback_id or '')[:128],
                            action_taken=False,
                            details={'bounceType': bounce_type, 'bounceSubType': subtype},
                        )

            ses_signals.bounce_received.send(
                sender=self.__class__,
                mail_obj=mail_obj,
                bounce_obj=bounce_obj,
                raw_message=raw_body,
            )
```

In `mass_mailer/urls.py`, add the webhook route:
```python
from django.conf.urls import url
from . import views
from .ses_webhook import SesSnsWebhookView

urlpatterns = [
	url('^unsubscribe/(?P<key>[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12})/$', views.unsubscribe, name='unsubscribe'),
	url('^subscribe/(?P<key>[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12})/$', views.subscribe, name='subscribe'),
	url('^subscribe-user/$', views.subscribe_user, name='subscribe_user'),
	url('^ses/event-webhook/$', SesSnsWebhookView.as_view(), name='ses_event_webhook'),
]
```

In `le_francais/settings/base.py` right below `AWS_SES_SECRET_ACCESS_KEY = ...` (around line 390), add:
```python
AWS_SES_SNS_TOPIC_ARNS = [
    arn.strip()
    for arn in os.getenv('AWS_SES_SNS_TOPIC_ARNS', '').split(',')
    if arn.strip()
]
```

- [ ] **Step 4: Run tests to verify they pass**

```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
.\tools\bin\micromamba.exe run -p .\tools\env python manage.py test mass_mailer.test_ses_webhook
```
Expected: All 5 test methods in `mass_mailer.test_ses_webhook` PASS.

- [ ] **Step 5: Commit**

```powershell
git add mass_mailer/ses_webhook.py mass_mailer/urls.py le_francais/settings/base.py mass_mailer/test_ses_webhook.py
git commit -m "feat(mailer): add cryptography-verified AWS SNS webhook for SES complaints and hard bounces"
```

---

### Task 4: Backfill Management Command (`unsubscribe_ses_suppressed`)

**Files:**
- Create: `mass_mailer/management/__init__.py` (if absent)
- Create: `mass_mailer/management/commands/__init__.py` (if absent)
- Create: `mass_mailer/management/commands/unsubscribe_ses_suppressed.py`
- Test: `mass_mailer/test_unsubscribe_command.py`

**Interfaces:**
- Consumes: `mass_mailer.ses_unsubscribe.{normalize_email_address, preview_unsubscribe_email, unsubscribe_email}`, `mass_mailer.models.SesFeedbackEvent`, `boto3.client('sesv2', ...)`
- Produces: CLI command `python manage.py unsubscribe_ses_suppressed [--from-ses] [--file PATH] [--reasons COMPLAINT,BOUNCE] [--default-reason complaint|bounce] [--dry-run]`

- [ ] **Step 1: Write the failing command tests**

Create `mass_mailer/test_unsubscribe_command.py`:

```python
# -*- coding: utf-8 -*-
import os
import tempfile
from io import StringIO
from unittest.mock import MagicMock, patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from pybb.models import Category, Forum, Topic

from custom_user.models import User
from mass_mailer.models import (
    PROFILE_STATUS_COMPLAINED,
    PROFILE_STATUS_EMAIL_NOT_EXIST,
    Profile,
    SesFeedbackEvent,
)


class UnsubscribeSesSuppressedCommandTests(TestCase):
    def setUp(self):
        self.u1 = User.objects.create_user(username='cmd1', email='cmd1@example.com', password='pw')
        self.u2 = User.objects.create_user(username='cmd2', email='cmd2@example.com', password='pw')
        cat = Category.objects.create(name='Cat')
        forum = Forum.objects.create(name='Forum', category=cat)
        self.topic = Topic.objects.create(forum=forum, name='Topic', user=self.u1)
        self.topic.subscribers.add(self.u1, self.u2)

    def test_requires_at_least_one_source(self):
        with self.assertRaises(CommandError):
            call_command('unsubscribe_ses_suppressed')

    def test_from_ses_paginates_and_combines_with_file_respecting_dry_run_and_idempotency(self):
        mock_sesv2 = MagicMock()
        mock_sesv2.list_suppressed_destinations.side_effect = [
            {
                'SuppressedDestinationSummaries': [
                    {'EmailAddress': 'cmd1@example.com', 'Reason': 'BOUNCE'},
                ],
                'NextToken': 'tok-2',
            },
            {
                'SuppressedDestinationSummaries': [
                    {'EmailAddress': 'cmd2@example.com', 'Reason': 'BOUNCE'},
                ],
            },
        ]

        fd, tmp_path = tempfile.mkstemp(suffix='.txt')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                # cmd1 appears as complaint in file -> complaint must win over bounce
                f.write('# historical complaints\n')
                f.write('cmd1@example.com,complaint\n')
                f.write('nonuser@example.org,bounce\n')

            # 1) Dry run mutates nothing
            out_dry = StringIO()
            with patch('mass_mailer.management.commands.unsubscribe_ses_suppressed.boto3.client', return_value=mock_sesv2):
                call_command(
                    'unsubscribe_ses_suppressed',
                    '--from-ses',
                    '--file',
                    tmp_path,
                    '--dry-run',
                    stdout=out_dry,
                )
            self.assertIn('DRY RUN', out_dry.getvalue())
            self.assertEqual(self.topic.subscribers.count(), 2)
            self.assertEqual(SesFeedbackEvent.objects.count(), 0)

            # Reset side_effect for live run
            mock_sesv2.list_suppressed_destinations.side_effect = [
                {
                    'SuppressedDestinationSummaries': [
                        {'EmailAddress': 'cmd1@example.com', 'Reason': 'BOUNCE'},
                    ],
                    'NextToken': 'tok-2',
                },
                {
                    'SuppressedDestinationSummaries': [
                        {'EmailAddress': 'cmd2@example.com', 'Reason': 'BOUNCE'},
                    ],
                },
            ]
            out_live = StringIO()
            with patch('mass_mailer.management.commands.unsubscribe_ses_suppressed.boto3.client', return_value=mock_sesv2):
                call_command(
                    'unsubscribe_ses_suppressed',
                    '--from-ses',
                    '--file',
                    tmp_path,
                    stdout=out_live,
                )
            self.assertEqual(self.topic.subscribers.count(), 0)
            self.assertEqual(Profile.objects.get(user=self.u1).status, PROFILE_STATUS_COMPLAINED)
            self.assertEqual(Profile.objects.get(user=self.u2).status, PROFILE_STATUS_EMAIL_NOT_EXIST)
            self.assertEqual(SesFeedbackEvent.objects.filter(source=SesFeedbackEvent.SOURCE_BACKFILL).count(), 3)

            # 2) Re-running same file does not create duplicate backfill audit events
            call_command('unsubscribe_ses_suppressed', '--file', tmp_path, stdout=StringIO())
            self.assertEqual(SesFeedbackEvent.objects.filter(source=SesFeedbackEvent.SOURCE_BACKFILL).count(), 3)
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
```

- [ ] **Step 2: Run test to verify it fails**

```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
.\tools\bin\micromamba.exe run -p .\tools\env python manage.py test mass_mailer.test_unsubscribe_command
```
Expected: FAIL with `CommandError: Unknown command: 'unsubscribe_ses_suppressed'`.

- [ ] **Step 3: Implement `mass_mailer/management/commands/unsubscribe_ses_suppressed.py`**

Create `mass_mailer/management/__init__.py` (empty), `mass_mailer/management/commands/__init__.py` (empty), and `mass_mailer/management/commands/unsubscribe_ses_suppressed.py`:

```python
# -*- coding: utf-8 -*-
import boto3
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from mass_mailer.models import SesFeedbackEvent
from mass_mailer.ses_unsubscribe import (
    normalize_email_address,
    preview_unsubscribe_email,
    unsubscribe_email,
)


def _map_reason(raw_reason, default_event_reason):
    token = (raw_reason or '').strip().lower()
    if token in ('complaint', 'complaints'):
        return SesFeedbackEvent.EVENT_COMPLAINT
    if token in ('bounce', 'bounces', 'bounce_permanent', 'permanent'):
        return SesFeedbackEvent.EVENT_BOUNCE_PERMANENT
    return default_event_reason


def _merge_reason(entries, email, event_reason):
    existing = entries.get(email)
    if existing == SesFeedbackEvent.EVENT_COMPLAINT:
        return
    entries[email] = event_reason


class Command(BaseCommand):
    help = 'Unsubscribe addresses from the AWS SES v2 suppression list and/or an input file.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--from-ses',
            action='store_true',
            help='Fetch suppressed destinations from AWS SES v2 (eu-west-1).',
        )
        parser.add_argument(
            '--file',
            dest='file_path',
            default='',
            help='UTF-8 file with one `email` or `email,reason` per line.',
        )
        parser.add_argument(
            '--reasons',
            default='COMPLAINT,BOUNCE',
            help='Comma-separated SES suppression reasons for --from-ses (default: COMPLAINT,BOUNCE).',
        )
        parser.add_argument(
            '--default-reason',
            default='complaint',
            choices=['complaint', 'bounce'],
            help='Default reason for --file lines that omit `,reason` (default: complaint).',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Inspect affected records without modifying the database.',
        )

    def handle(self, *args, **options):
        from_ses = options['from_ses']
        file_path = options['file_path']
        dry_run = options['dry_run']
        default_reason = _map_reason(options['default_reason'], SesFeedbackEvent.EVENT_COMPLAINT)

        if not from_ses and not file_path:
            raise CommandError('Specify at least one of --from-ses or --file PATH.')

        entries = {}

        if from_ses:
            reasons = [r.strip().upper() for r in options['reasons'].split(',') if r.strip()]
            client = boto3.client(
                'sesv2',
                aws_access_key_id=getattr(settings, 'AWS_SES_ACCESS_KEY_ID', None),
                aws_secret_access_key=getattr(settings, 'AWS_SES_SECRET_ACCESS_KEY', None),
                region_name=getattr(settings, 'AWS_SES_REGION_NAME', 'eu-west-1'),
            )
            next_token = None
            while True:
                kwargs = {'Reasons': reasons}
                if next_token:
                    kwargs['NextToken'] = next_token
                resp = client.list_suppressed_destinations(**kwargs)
                for item in resp.get('SuppressedDestinationSummaries') or []:
                    addr = normalize_email_address(item.get('EmailAddress'))
                    if addr:
                        _merge_reason(
                            entries,
                            addr,
                            _map_reason(item.get('Reason'), default_reason),
                        )
                next_token = resp.get('NextToken')
                if not next_token:
                    break

        if file_path:
            with open(file_path, 'r', encoding='utf-8') as f:
                for raw_line in f:
                    line = raw_line.strip()
                    if not line or line.startswith('#'):
                        continue
                    if ',' in line:
                        raw_addr, raw_reason = line.rsplit(',', 1)
                        reason = _map_reason(raw_reason, default_reason)
                    else:
                        raw_addr = line
                        reason = default_reason
                    addr = normalize_email_address(raw_addr)
                    if addr:
                        _merge_reason(entries, addr, reason)

        totals = {
            'addresses': len(entries),
            'users_matched': 0,
            'topic_subs': 0,
            'forum_subs': 0,
            'pybb_profiles': 0,
            'forum_prefs': 0,
            'comment_followups': 0,
            'mailer_profiles': 0,
        }

        for email in sorted(entries.keys()):
            reason = entries[email]
            if dry_run:
                info = preview_unsubscribe_email(email)
                totals['users_matched'] += info['users_matched']
                totals['topic_subs'] += info['topic_subs']
                totals['forum_subs'] += info['forum_subs']
                totals['pybb_profiles'] += info['pybb_profiles_enabled']
                totals['forum_prefs'] += info['forum_prefs_enabled']
                totals['comment_followups'] += info['comment_followups']
                totals['mailer_profiles'] += info['mailer_profiles_subscribed']
            else:
                already_logged = SesFeedbackEvent.objects.filter(
                    email=email,
                    event_type=reason,
                    source=SesFeedbackEvent.SOURCE_BACKFILL,
                ).exists()
                res = unsubscribe_email(
                    email,
                    reason=reason,
                    source=SesFeedbackEvent.SOURCE_BACKFILL,
                    record_event=not already_logged,
                )
                totals['users_matched'] += res['users_matched']
                totals['topic_subs'] += res['topic_subs_deleted']
                totals['forum_subs'] += res['forum_subs_deleted']
                totals['pybb_profiles'] += res['pybb_profiles_disabled']
                totals['forum_prefs'] += res['forum_prefs_disabled']
                totals['comment_followups'] += res['comment_followups_disabled']
                totals['mailer_profiles'] += res['mailer_profiles_updated']

        prefix = 'DRY RUN' if dry_run else 'APPLIED'
        self.stdout.write(
            '{}: addresses={addresses} users={users_matched} mailer={mailer_profiles} '
            'topic_subs={topic_subs} forum_subs={forum_subs} pybb_profiles={pybb_profiles} '
            'forum_prefs={forum_prefs} comment_followups={comment_followups}'.format(
                prefix, **totals
            )
        )
```

- [ ] **Step 4: Run tests to verify they pass**

```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
.\tools\bin\micromamba.exe run -p .\tools\env python manage.py test mass_mailer.test_unsubscribe_command
```
Expected: All tests in `mass_mailer.test_unsubscribe_command` PASS.

- [ ] **Step 5: Commit**

```powershell
git add mass_mailer/management/__init__.py mass_mailer/management/commands/__init__.py mass_mailer/management/commands/unsubscribe_ses_suppressed.py mass_mailer/test_unsubscribe_command.py
git commit -m "feat(mailer): add unsubscribe_ses_suppressed backfill management command"
```

---

### Task 5: Anonymous Comment Image Captcha (`django-simple-captcha`)

**Files:**
- Create: `home/comment_forms.py`
- Create: `home/comment_views.py`
- Create: `home/templates/comments/form.html`
- Modify: `le_francais/settings/base.py:555-568`
- Modify: `le_francais/urls.py:90-95`
- Test: `home/test_comment_captcha.py`

**Interfaces:**
- Consumes: `captcha.fields.CaptchaField`, `captcha.models.CaptchaStore`, `django_comments_xtd.forms.XtdCommentForm`, `django_comments.views.comments.post_comment`, `django_comments_xtd.api.CommentCreate`
- Produces:
  - `home.comment_forms.comment_requires_captcha(user) -> bool`
  - `home.comment_forms.comment_request_user(user)` context manager
  - `home.comment_forms.CaptchaXtdCommentForm` (`COMMENTS_XTD_FORM_CLASS`)
  - `home.comment_views.post_comment_with_captcha` (`^comments/post/$`)
  - `home.comment_views.CommentCreateWithCaptcha` (`^comments/api/comment/$`)
  - `^captcha/` URL mount (`captcha-image`, `captcha-refresh`)

- [ ] **Step 1: Write the failing integration tests**

Create `home/test_comment_captcha.py`:

```python
# -*- coding: utf-8 -*-
import json
import re

from captcha.models import CaptchaStore
from django.core import mail
from django.test import TestCase, override_settings
from django_comments.forms import CommentSecurityForm
from django_comments_xtd.models import XtdComment
from wagtail.core.models import Page, Site

from custom_user.models import User
from home.models import ArticlePage, PageWithSidebar


@override_settings(
    COMMENTS_XTD_THREADED_EMAILS=False,
    COMMENTS_XTD_CONFIRM_EMAIL=True,
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
)
class CommentCaptchaIntegrationTests(TestCase):
    def setUp(self):
        root = Page.get_first_root_node()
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
        api_data['name'] = ''
        api_data['email'] = ''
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
        api_resp = self.client.post(
            '/comments/api/comment/',
            data=json.dumps(data),
            content_type='application/json',
        )
        self.assertEqual(api_resp.status_code, 400)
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
```

- [ ] **Step 2: Run test to verify it fails**

```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
.\tools\bin\micromamba.exe run -p .\tools\env python manage.py test home.test_comment_captcha
```
Expected: FAIL (`name="captcha_0"` not found in response, `/captcha/refresh/` 404).

- [ ] **Step 3: Implement `home/comment_forms.py`, `home/comment_views.py`, `home/templates/comments/form.html`, settings, and URLs**

Create `home/comment_forms.py`:

```python
# -*- coding: utf-8 -*-
from contextlib import contextmanager
import threading

from captcha.fields import CaptchaField
from django.utils.translation import ugettext_lazy as _
from django_comments_xtd.forms import XtdCommentForm

_comment_ctx = threading.local()


def comment_requires_captcha(user):
    """Require captcha whenever the comment form requires an email input."""
    return not (
        user is not None
        and getattr(user, 'is_authenticated', False)
        and bool((getattr(user, 'email', '') or '').strip())
    )


def get_current_comment_user():
    return getattr(_comment_ctx, 'user', None)


@contextmanager
def comment_request_user(user):
    previous = getattr(_comment_ctx, 'user', None)
    _comment_ctx.user = user
    try:
        yield
    finally:
        _comment_ctx.user = previous


class CaptchaXtdCommentForm(XtdCommentForm):
    captcha = CaptchaField(
        label=_('Проверочный код'),
        help_text=_('Введите символы с картинки'),
        error_messages={
            'invalid': _('Неверный код с картинки, попробуйте ещё раз.'),
            'required': _('Пожалуйста, введите символы с картинки.'),
        },
    )

    def __init__(self, *args, **kwargs):
        super(CaptchaXtdCommentForm, self).__init__(*args, **kwargs)
        user = get_current_comment_user()
        if not comment_requires_captcha(user):
            self.fields.pop('captcha', None)
        elif 'captcha' in self.fields:
            widgets = getattr(self.fields['captcha'].widget, 'widgets', None)
            if widgets and len(widgets) > 1:
                existing_cls = widgets[1].attrs.get('class', '')
                widgets[1].attrs['class'] = (existing_cls + ' form-control d-inline-block w-auto ml-2').strip()
                widgets[1].attrs['placeholder'] = _('код с картинки')
```

Create `home/comment_views.py`:

```python
# -*- coding: utf-8 -*-
from django_comments.views.comments import post_comment
from django_comments_xtd.api import views as xtd_api_views

from home.comment_forms import comment_request_user


def post_comment_with_captcha(request, next=None, using=None):
    with comment_request_user(request.user):
        return post_comment(request, next=next, using=using)


class CommentCreateWithCaptcha(xtd_api_views.CommentCreate):
    def post(self, request, *args, **kwargs):
        with comment_request_user(request.user):
            return super(CommentCreateWithCaptcha, self).post(request, *args, **kwargs)
```

Create `home/templates/comments/form.html`:

```html
{% load i18n %}
{% load comments %}

<form method="POST" action="{% comment_form_target %}">
    {% csrf_token %}
    <fieldset>
        <input type="hidden" name="next" value="{% url 'comments-xtd-sent' %}"/>

        <div class="alert alert-danger" data-comment-element="errors" hidden>
        </div>

        {% if form.non_field_errors %}
        <div class="alert alert-danger">
            {% for error in form.non_field_errors %}<div>{{ error }}</div>{% endfor %}
        </div>
        {% endif %}

        {% for field in form %}
        {% if field.is_hidden %}<div>{{ field }}</div>{% endif %}
        {% endfor %}

        <div style="display:none">{{ form.honeypot }}</div>

        <div class="row form-group {% if 'comment' in form.errors %}has-danger{% endif %}">
            <div class="offset-md-1 col-md-10">
                {{ form.comment }}
                {% for error in form.comment.errors %}
                <div class="text-danger small mt-1">{{ error }}</div>
                {% endfor %}
            </div>
        </div>

        {% if not request.user.is_authenticated or not request.user.get_full_name %}
        <div class="row form-group {% if 'name' in form.errors %}has-danger{% endif %}">
            <label for="id_name" class="col-form-label col-md-3 text-right">
                {{ form.name.label }}
            </label>
            <div class="col-md-7">
                {{ form.name }}
                {% for error in form.name.errors %}
                <div class="text-danger small mt-1">{{ error }}</div>
                {% endfor %}
            </div>
        </div>
        {% endif %}

        {% if not request.user.is_authenticated or not request.user.email %}
        <div class="row form-group {% if 'email' in form.errors %}has-danger{% endif %}">
            <label for="id_email" class="col-form-label col-md-3 text-right">
                {{ form.email.label }}
            </label>
            <div class="col-md-7">
                {{ form.email }}
                <span class="form-text small">{{ form.email.help_text }}</span>
                {% for error in form.email.errors %}
                <div class="text-danger small mt-1">{{ error }}</div>
                {% endfor %}
            </div>
        </div>
        {% endif %}

        {% if not request.user.is_authenticated %}
        <div class="row form-group {% if 'url' in form.errors %}has-error{% endif %}">
            <label for="id_url" class="col-form-label col-md-3 text-right">
                {{ form.url.label }}
            </label>
            <div class="col-md-7">
                {{ form.url }}
                {% for error in form.url.errors %}
                <div class="text-danger small mt-1">{{ error }}</div>
                {% endfor %}
            </div>
        </div>
        {% endif %}

        {% if not request.user.is_authenticated or not request.user.email %}
        {% if form.captcha %}
        <div class="row form-group {% if 'captcha' in form.errors %}has-danger{% endif %}">
            <label for="{{ form.captcha.id_for_label }}" class="col-form-label col-md-3 text-right">
                {{ form.captcha.label }}
            </label>
            <div class="col-md-7">
                <div class="d-flex align-items-center flex-wrap comment-captcha-box">
                    {{ form.captcha }}
                    <button type="button"
                            class="btn btn-sm btn-outline-secondary ml-2 js-captcha-refresh"
                            data-refresh-url="{% url 'captcha-refresh' %}"
                            title="{% trans 'Обновить картинку' %}">&#x21bb;</button>
                </div>
                {% if form.captcha.help_text %}
                <span class="form-text small">{{ form.captcha.help_text }}</span>
                {% endif %}
                {% for error in form.captcha.errors %}
                <div class="text-danger small mt-1">{{ error }}</div>
                {% endfor %}
            </div>
        </div>
        <script>
        (function () {
            var buttons = document.querySelectorAll('.js-captcha-refresh');
            for (var i = 0; i < buttons.length; i++) {
                if (buttons[i].dataset.bound) continue;
                buttons[i].dataset.bound = '1';
                buttons[i].addEventListener('click', function () {
                    var btn = this;
                    var box = btn.closest('.comment-captcha-box');
                    if (!box) return;
                    fetch(btn.getAttribute('data-refresh-url'), {
                        headers: {'X-Requested-With': 'XMLHttpRequest'},
                        credentials: 'same-origin'
                    }).then(function (r) { return r.json(); }).then(function (data) {
                        var img = box.querySelector('img.captcha');
                        var hidden = box.querySelector('input[name="captcha_0"]');
                        var input = box.querySelector('input[name="captcha_1"]');
                        if (img && data.image_url) img.src = data.image_url;
                        if (hidden && data.key) hidden.value = data.key;
                        if (input) { input.value = ''; input.focus(); }
                    });
                });
            }
        })();
        </script>
        {% endif %}
        {% endif %}

        <div class="row form-group">
            <div class="offset-md-3 col-md-7">
                <div class="custom-control custom-checkbox">
                    {{ form.followup }}
                    <label for="id_followup{% if cid %}_{{ cid }}{% endif %}" class="custom-control-label">&nbsp;{{ form.followup.label }}</label>
                </div>
            </div>
        </div>
    </fieldset>

    <div class="row form-group">
        <div class="offset-md-3 col-md-7">
            <input type="submit" name="post" value="{% trans 'send' %}" class="btn btn-primary" />
            <input type="submit" name="preview" value="{% trans 'preview' %}" class="btn btn-secondary" />
        </div>
    </div>
</form>
```

In `le_francais/settings/base.py` around line 557 (`COMMENTS_XTD_CONFIRM_EMAIL = True`), add:
```python
COMMENTS_XTD_FORM_CLASS = 'home.comment_forms.CaptchaXtdCommentForm'
```

In `le_francais/urls.py`:
1. Import `CommentCreateWithCaptcha` and `post_comment_with_captcha`:
   ```python
   from home.comment_views import CommentCreateWithCaptcha, post_comment_with_captcha
   ```
2. Right **before** `url(r'^comments/', include('django_comments_xtd.urls')),`, mount `captcha.urls` and the two comment POST wrappers:
   ```python
   url(r'^captcha/', include('captcha.urls')),
   url(r'^comments/post/$', post_comment_with_captcha, name='comments-post-comment'),
   url(r'^comments/api/comment/$', CommentCreateWithCaptcha.as_view(), name='comments-xtd-api-create'),
   url(r'^comments/', include('django_comments_xtd.urls')),
   ```

- [ ] **Step 4: Run tests and full verification suite**

```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
.\tools\bin\micromamba.exe run -p .\tools\env python manage.py check
.\tools\bin\micromamba.exe run -p .\tools\env python manage.py makemigrations --check --dry-run
.\tools\bin\micromamba.exe run -p .\tools\env python manage.py test home.test_comment_captcha mass_mailer.test_ses_models mass_mailer.test_ses_unsubscribe mass_mailer.test_ses_webhook mass_mailer.test_unsubscribe_command
```
Expected: `System check identified no issues`, no missing migrations, and all tests across all 5 test modules PASS.

- [ ] **Step 5: Commit**

```powershell
git add home/comment_forms.py home/comment_views.py home/templates/comments/form.html le_francais/settings/base.py le_francais/urls.py home/test_comment_captcha.py
git commit -m "feat(comments): require image captcha on comment form whenever email is required"
```
