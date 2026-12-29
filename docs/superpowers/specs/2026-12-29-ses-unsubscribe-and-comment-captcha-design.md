# Automatic AWS SES Feedback Unsubscribe & Anonymous Comment Captcha — Design Spec

**Date:** 2026-12-29  
**Target branch:** `render` (`le-francais`)  
**Status:** Draft for owner review

---

## 1. Problem & Goals

Amazon SES (`eu-west-1`) complaint and bounce rates are elevated due to two causes identified from SES feedback reports:

1. **Repeated sends to already-suppressed addresses:** Forum subscription notifications (`pybb`), reply/mention notifications (`forum`), comment follow-up notifications (`django_comments_xtd`), and newsletters (`mass_mailer`) continue attempting delivery to addresses that previously complained or permanently bounced. Every attempt to send to an address on the SES account-level suppression list (reason: `COMPLAINT`) generates another SES complaint event against the account's complaint rate.
2. **Automated bot abuse of anonymous comments:** Bots submit arbitrary and stolen third-party email addresses to the unauthenticated `django_comments_xtd` comment form (`COMMENTS_XTD_CONFIRM_EMAIL = True`), triggering unsolicited `"запрос на подтверждение комментария"` emails that hard-bounce or get reported as spam by recipients.

### Goals
1. **Real-time AWS SES feedback webhook:** Receive AWS SNS HTTP notifications for SES **Complaints** and **Permanent Bounces**, cryptographically verify their SNS signatures, record an audit event, and atomically unsubscribe the affected address from all non-essential site emails.
2. **Backfill existing suppressed addresses:** Provide an idempotent management command to unsubscribe all addresses currently on the AWS SES account-level suppression list and/or imported from historical bounce/complaint files.
3. **Visible image captcha on anonymous comments:** Require a `django-simple-captcha` challenge whenever the comment form requires an email address (anonymous visitors, or authenticated users without an email address on their account), blocking bot submissions on both the HTML form endpoint and the REST API endpoint before any confirmation email is sent.

### Non-Goals
- Blocking strictly user-initiated transactional emails (such as an explicit password-reset request or account email change).
- Unsubscribing users on **Transient** (soft) bounces such as temporary mailbox-full or transient MTA timeouts.
- Modifying the forum post editor (`forum_editor_src/`) or logged-in users' commenting experience (when the user already has an account email).

---

## 2. Architecture Overview

The change consists of two isolated subsystems inside `le-francais` (Python 3.7 / Django 1.11):

1. **SES Feedback & Unsubscribe Subsystem (`mass_mailer`):**
   - `mass_mailer/ses_unsubscribe.py` — Pure, idempotent domain service `unsubscribe_email(email, reason, ...)` that turns off all non-essential email channels for an email address in one `transaction.atomic()` block.
   - `mass_mailer/ses_webhook.py` — CSRF-exempt `POST` webhook view (`/ses/event-webhook/`) that verifies AWS SNS X.509 message signatures using `cryptography` (already installed in production) and processes `SubscriptionConfirmation` and `Notification` payloads for both SES Identity notifications (`notificationType`) and SES Configuration Set events (`eventType`).
   - `mass_mailer.models.SesFeedbackEvent` (+ `Profile` status extension) — Audit log model visible as read-only in Django Admin.
   - `mass_mailer/management/commands/unsubscribe_ses_suppressed.py` — CLI backfill command supporting `--from-ses`, `--file <path>`, and `--dry-run`.

2. **Anonymous Comment Captcha Subsystem (`home` + `le_francais/urls.py`):**
   - `home/comment_forms.py` — `CaptchaXtdCommentForm(XtdCommentForm)` registered via `COMMENTS_XTD_FORM_CLASS`, plus a thread-local request-user context helper so `CaptchaField` is enforced fail-closed whenever an email address is required and omitted for authenticated users who already have an email.
   - `home/comment_views.py` — Thin wrappers around `django_comments.views.comments.post_comment` (`^comments/post/$`) and `django_comments_xtd.api.CommentCreate` (`^comments/api/comment/$`) binding the current `request.user` into the form context.
   - `home/templates/comments/form.html` — Template override rendering the captcha image, refresh button, text input, and inline field errors inside `{% if not request.user.is_authenticated or not request.user.email %}`.

---

## 3. Detailed Design — Part A: SES Webhook, Unsubscribe Service & Backfill

### 3.1 Why a Custom `cryptography`-Backed Verifier Instead of `django_ses`'s Default View

Inspection of `django-ses==2.0.0` in this environment revealed two incompatibilities with production:
1. `django_ses.utils.EventMessageVerifier` imports `M2Crypto`, which is **not** installed in `requirements.txt` or `Dockerfile` (whereas `cryptography` is installed and verified at image build time).
2. `django_ses.views.SESEventWebhookView` checks only `message.get('eventType')` (used by SES Configuration Sets) and ignores `message.get('notificationType')` (used by direct SES Domain Identity SNS notifications).

Writing a focused SNS verifier in `mass_mailer/ses_webhook.py` using `cryptography.x509` solves both issues without adding C/SWIG build dependencies to `Dockerfile`.

### 3.2 SNS Signature & Topic Verification (`mass_mailer/ses_webhook.py`)

- **Endpoint:** `POST /ses/event-webhook/` (`name='ses_event_webhook'`), CSRF-exempt, `POST` only (`405` on other methods).
- **Signing certificate validation:**
  1. Parse `SigningCertURL` from the outer SNS JSON envelope.
  2. Require `scheme == 'https'`, path ending in `.pem`, and hostname matching `^sns\.[a-z0-9-]+\.amazonaws\.com$` (strict regional AWS SNS host check).
  3. Download the X.509 certificate over HTTPS via `requests.get(cert_url, timeout=5)` and cache the parsed certificate object in process memory keyed by `cert_url` (bounded dict, max 32 entries).
  4. Build the canonical string-to-sign per the AWS SNS specification:
     - For `Type == 'Notification'`: fields `Message`, `MessageId`, `Subject` (if present and non-empty), `Timestamp`, `TopicArn`, `Type`.
     - For `Type in ('SubscriptionConfirmation', 'UnsubscribeConfirmation')`: fields `Message`, `MessageId`, `SubscribeURL`, `Timestamp`, `Token`, `TopicArn`, `Type`.
  5. Verify `base64.b64decode(Signature)` against the certificate's public key using `PKCS1v15()` with `hashes.SHA1()` when `SignatureVersion == '1'` or `hashes.SHA256()` when `SignatureVersion == '2'`. Reject any other `SignatureVersion` or invalid signature with `400 Bad Request` (without side effects).
- **Topic ARN allowlist (optional defense-in-depth):**
  - Setting `AWS_SES_SNS_TOPIC_ARNS`: comma-separated list parsed from env `AWS_SES_SNS_TOPIC_ARNS` (default empty list).
  - When non-empty, notifications whose `TopicArn` is not in `AWS_SES_SNS_TOPIC_ARNS` are rejected with `403 Forbidden` even if signed by AWS SNS (prevents cross-account SNS spoofing).
- **Handling `SubscriptionConfirmation`:**
  - After signature (and optional `TopicArn`) verification, validate `SubscribeURL` matches `https://sns.<region>.amazonaws.com/...` and perform `requests.get(subscribe_url, timeout=10)` so AWS SNS activates the HTTPS subscription automatically. Return `200 OK`.
- **Handling `Notification`:**
  - Parse inner JSON `notification['Message']`.
  - Determine event kind from `message.get('eventType') or message.get('notificationType')` (case-insensitive match):
    - **`Complaint`:** Extract every recipient from `message['complaint']['complainedRecipients']` (`emailAddress`), plus `complaintFeedbackType` (subtype) and `feedbackId`. Call `unsubscribe_email(email, reason=REASON_COMPLAINT, subtype=..., sns_message_id=notification.get('MessageId'), ses_message_id=mail.get('messageId'), feedback_id=...)`. Also emit `django_ses.signals.complaint_received` for compatibility.
    - **`Bounce`:** Read `bounce_type = message['bounce'].get('bounceType')` and `bounce_subtype = message['bounce'].get('bounceSubType')`.
      - If `bounce_type == 'Permanent'`: extract every recipient from `message['bounce']['bouncedRecipients']` (`emailAddress`) and call `unsubscribe_email(email, reason=REASON_PERMANENT_BOUNCE, subtype=bounce_subtype, ...)`.
      - If `bounce_type != 'Permanent'` (e.g. `Transient`, `Undetermined`): record a `SesFeedbackEvent` with `action_taken=False` (or log at `INFO`) and **do not** unsubscribe.
      - Emit `django_ses.signals.bounce_received`.
    - Any other notification (e.g. `AmazonSnsSubscriptionSucceeded` test message or `Delivery`): return `200 OK` without error.

### 3.3 Data Model Changes (`mass_mailer/models.py`)

1. **`Profile.status` choices extension:**
   Add `PROFILE_STATUS_COMPLAINED = 'complained'` alongside `PROFILE_STATUS_OK = 'ok'` and `PROFILE_STATUS_EMAIL_NOT_EXIST = 'not_exist'`:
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
2. **New audit model `SesFeedbackEvent`:**
   ```python
   class SesFeedbackEvent(models.Model):
       EVENT_COMPLAINT = 'complaint'
       EVENT_BOUNCE_PERMANENT = 'bounce_permanent'
       EVENT_BOUNCE_TRANSIENT = 'bounce_transient'
       SOURCE_SNS = 'sns'
       SOURCE_BACKFILL = 'backfill'

       email = models.EmailField(db_index=True)
       user = models.ForeignKey(
           settings.AUTH_USER_MODEL,
           on_delete=models.SET_NULL,
           null=True,
           blank=True,
           related_name='ses_feedback_events',
       )
       event_type = models.CharField(max_length=32, db_index=True)
       subtype = models.CharField(max_length=64, blank=True, default='')
       source = models.CharField(max_length=16, default=SOURCE_SNS)
       sns_message_id = models.CharField(max_length=128, blank=True, default='', db_index=True)
       ses_message_id = models.CharField(max_length=128, blank=True, default='')
       feedback_id = models.CharField(max_length=128, blank=True, default='')
       action_taken = models.BooleanField(default=True)
       details = JSONField(default=dict, blank=True)
       created_at = models.DateTimeField(auto_now_add=True, db_index=True)
   ```
   - Registered in `mass_mailer/admin.py` as read-only (`list_display = ('created_at', 'email', 'user', 'event_type', 'subtype', 'source', 'action_taken')`, `list_filter = ('event_type', 'source', 'action_taken')`, `search_fields = ('email', 'user__username', 'sns_message_id', 'ses_message_id')`).

### 3.4 Shared Unsubscribe Service (`mass_mailer/ses_unsubscribe.py`)

`unsubscribe_email(email, reason, subtype='', source='sns', sns_message_id='', ses_message_id='', feedback_id='', record_event=True)` normalizes `email = (email or '').strip().lower()` (returning early if empty) and executes inside `transaction.atomic()`:

1. **Deduplication:** If `sns_message_id` is non-empty and a `SesFeedbackEvent` already exists for `(sns_message_id, email)`, return the cached no-op result (SNS at-least-once delivery idempotency).
2. **Locate matching `User`(s):** `users = list(User.objects.filter(email__iexact=email))`.
3. **Newsletter (`mass_mailer.Profile`):**
   - Target status: `PROFILE_STATUS_COMPLAINED` when `reason == 'complaint'`, else `PROFILE_STATUS_EMAIL_NOT_EXIST` when `reason == 'bounce_permanent'`.
   - For each `user` in `users`: `Profile.objects.get_or_create(user=user)`, set `subscribed = False`, set `status = target_status` (preserving `complained` if already `complained`), append timestamped note to `comment` (truncated safely to 1024 chars).
   - Also update any standalone `Profile.objects.filter(user__isnull=True, _email__iexact=email)` rows to `subscribed = False, status = target_status`.
   - If no `User` and no standalone `Profile` exists yet, create a standalone `Profile(user=None, _email=email, subscribed=False, status=target_status, comment=...)` so future newsletter imports/queries know the address is suppressed.
4. **Forum topic & forum subscriptions (`pybb`):**
   - For matched `users`:
     - Delete `Topic.subscribers.through.objects.filter(user__in=users)` (stops `"Новый ответ в теме, на которую вы подписаны"`).
     - Delete `ForumSubscription.objects.filter(user__in=users)`.
     - On each user's `pybb` profile (`pybb.util.get_pybb_profile(user)`): set `receive_emails = False` and `autosubscribe = False` and save (`update_fields=['receive_emails', 'autosubscribe']`). Setting `receive_emails = False` ensures `forum.utils.send_forum_mail(..., preference_type='subscription')` and `pybb.subscription.send_notification` never email the user even if they later subscribe to or post in a topic, unless they manually re-enable email delivery in their forum profile.
5. **Forum reply/quote/mention notifications (`forum.ForumUserPreference`):**
   - For each `user` in `users`: `ForumUserPreference.objects.update_or_create(user=user, defaults={'email_on_reply': False})`.
6. **Comment follow-up notifications (`django_comments_xtd.XtdComment`):**
   - Update `XtdComment.objects.filter(Q(user_email__iexact=email) | Q(user__in=users), followup=True).update(followup=False)`.
7. **Audit record:**
   - When `record_event=True`, create `SesFeedbackEvent` storing counts of changed records in `details` (e.g. `{'mailer_profiles': 1, 'topic_subs_deleted': 4, 'forum_subs_deleted': 0, 'pybb_profiles_disabled': 1, 'forum_prefs_disabled': 1, 'comment_followups_disabled': 2}`).
   - Return the summary dict.

### 3.5 Backfill Management Command (`unsubscribe_ses_suppressed`)

`python manage.py unsubscribe_ses_suppressed [--from-ses] [--file PATH] [--reasons COMPLAINT,BOUNCE] [--dry-run]`

- **`--from-ses`:** Uses `boto3.client('sesv2', aws_access_key_id=settings.AWS_SES_ACCESS_KEY_ID, aws_secret_access_key=settings.AWS_SES_SECRET_ACCESS_KEY, region_name=settings.AWS_SES_REGION_NAME)` and paginates `list_suppressed_destinations(Reasons=[...], NextToken=...)` to collect `(email, reason)` pairs (`COMPLAINT` → `complaint`, `BOUNCE` → `bounce_permanent`).
- **`--file PATH`:** Reads UTF-8 lines of either `email` (defaults to `complaint` or `--default-reason`) or `email,reason` (`complaint` / `bounce`), ignoring blank lines and `#` comments. Can be combined with `--from-ses` (deduplicated, `complaint` taking precedence over `bounce_permanent`).
- **`--dry-run`:** Computes and prints how many `User` accounts, `mass_mailer.Profile` rows, `Topic` subscriptions, `ForumSubscription` rows, `pybb` profiles, `ForumUserPreference` rows, and `XtdComment` follow-ups match, without writing to the database.
- **Live run:** Calls `unsubscribe_email(..., source='backfill')` for each unique address (skipping creation of duplicate `SesFeedbackEvent` backfill entries if an identical `source='backfill'` event already exists for that email and reason) and prints an aggregate summary.

---

## 4. Detailed Design — Part B: Visible Captcha on Anonymous Comments

### 4.1 When Captcha Is Required

Per requirements, captcha is shown and validated **whenever the comment form requires an email address**:
```python
def comment_requires_captcha(user):
    return not (user is not None and user.is_authenticated and bool(getattr(user, 'email', '')))
```
- **Anonymous visitor:** `comment_requires_captcha(user)` is `True` → sees email field + image captcha, must pass captcha validation.
- **Logged-in user without an email on their `User` record:** `True` → sees email field + image captcha, must pass captcha validation.
- **Logged-in user with `user.email` present:** `False` → sees neither email field nor captcha, posts with zero extra DB queries or friction.

### 4.2 Form & Fail-Closed Request Context (`home/comment_forms.py`)

`django_comments.views.comments.post_comment` and `django_comments_xtd.api.serializers.WriteCommentSerializer` both instantiate `django_comments.get_form()(target, data=data)` without passing `request`.

To enforce captcha on **every** entry point (both HTML POST `/comments/post/` and REST API POST `/comments/api/comment/`) while still exempting authenticated users cleanly:
1. Maintain a `threading.local()` holder `_comment_ctx` with a context manager `comment_request_user(user)` that sets `_comment_ctx.user = user` and resets it in `finally`.
2. **Fail-closed default:** If `CaptchaXtdCommentForm` is instantiated when `_comment_ctx` has no `user` set (for example, any unexpected caller or direct API invocation), `comment_requires_captcha(None)` evaluates to `True`, so `captcha` remains required.
3. `CaptchaXtdCommentForm(XtdCommentForm)` declares:
   ```python
   captcha = CaptchaField(
       label=_('Проверочный код'),
       help_text=_('Введите символы с картинки'),
       error_messages={'invalid': _('Неверный код с картинки, попробуйте ещё раз.')},
   )
   ```
   In `__init__`:
   - If `not comment_requires_captcha(get_current_comment_user())`, remove `self.fields.pop('captcha', None)`.
   - Otherwise style `self.fields['captcha'].widget` text input with `'class': 'form-control'` to match the Bootstrap form inputs.
4. Configure in `le_francais/settings/base.py`:
   ```python
   COMMENTS_XTD_FORM_CLASS = 'home.comment_forms.CaptchaXtdCommentForm'
   ```

### 4.3 URL Routing & View Wrappers (`home/comment_views.py` & `le_francais/urls.py`)

In `le_francais/urls.py`:
1. Mount `django-simple-captcha` endpoints:
   ```python
   url(r'^captcha/', include('captcha.urls')),
   ```
2. Right **before** `url(r'^comments/', include('django_comments_xtd.urls'))`, mount thin view wrappers for the two comment creation endpoints:
   - `url(r'^comments/post/$', post_comment_with_captcha, name='comments-post-comment')` — wraps `django_comments.views.comments.post_comment(request)` inside `with comment_request_user(request.user):`.
   - `url(r'^comments/api/comment/$', CommentCreateWithCaptcha.as_view(), name='comments-xtd-api-create')` — subclasses `django_comments_xtd.api.CommentCreate` and wraps `post()` inside `with comment_request_user(request.user):`.

Because `django_comments` only sends `comment_was_posted` (which triggers `django_comments_xtd`'s `send_email_confirmation_request`) **after** `form.errors` is empty, an invalid or missing captcha short-circuits to `comments/preview.html` (HTTP 200 with form errors) on `/comments/post/` and HTTP `400` on `/comments/api/comment/`, sending **zero** emails.

### 4.4 Template Override (`home/templates/comments/form.html`)

Create `home/templates/comments/form.html` (based on `django_comments_xtd/templates/comments/form.html`) with two improvements:
1. Inside `{% if not request.user.is_authenticated or not request.user.email %}` (immediately below the `url` field and above `followup`), render `form.captcha` (when `form.captcha` is present) with:
   - Captcha image + a small inline refresh button (`↻`) that calls `GET /captcha/refresh/` with `X-Requested-With: XMLHttpRequest` (using vanilla JS `fetch`, no framework dependency) and updates `<img class="captcha">` `src` and `<input type="hidden" name="captcha_0">` `value` in place.
   - Text input with Bootstrap `form-control` styling.
2. Render inline field errors (`{% for error in field.errors %}<div class="text-danger small">{{ error }}</div>{% endfor %}`) for `comment`, `name`, `email`, `url`, and `captcha` (plus `form.non_field_errors`), because `django_comments_xtd`'s stock `comments/form.html` omitted error messages and left users without visible feedback on `comments/preview.html`.

*Performance note:* `django-simple-captcha` generates a `CaptchaStore` DB row inside `Widget.render()`, not inside `Form.__init__()`. Because `{{ form.captcha }}` is guarded by `{% if not request.user.is_authenticated or not request.user.email %}`, logged-in users with an email incur **zero** `CaptchaStore` DB writes when loading article pages.

---

## 5. AWS Setup Runbook (Post-Deploy)

Once deployed to `render`:
1. In **AWS SNS (`eu-west-1`)**, create topic `le-francais-ses-feedback` and add an **HTTPS** subscription pointing to `https://www.le-francais.online/ses/event-webhook/`. The webhook will automatically confirm the subscription.
2. Optionally set `AWS_SES_SNS_TOPIC_ARNS=arn:aws:sns:eu-west-1:<account-id>:le-francais-ses-feedback` in Render environment variables.
3. In **AWS SES (`eu-west-1`) → Verified Identities**, for each of `le-francais.ru`, `mail.le-francais.ru`, `le-francais.online`, and `mail.le-francais.online` (Feedback notifications), select `le-francais-ses-feedback` for **Bounce** and **Complaint** notifications (keeping email feedback forwarding enabled or disabling it later once confident).
4. Run the backfill command (first with `--dry-run`, then live) against `--from-ses` and the historical addresses extracted from the `Bounces` mailbox.

---

## 6. Testing Plan

All tests run under Python 3.7 / Django 1.11 via `tools\bin\micromamba.exe run -p tools\env python manage.py test`:

1. **Unsubscribe service unit tests (`mass_mailer`):**
   - Complaint unsubscribes user across all 6 targets (`mass_mailer.Profile`, `Topic.subscribers`, `ForumSubscription`, `pybb_profile.receive_emails` & `autosubscribe`, `ForumUserPreference.email_on_reply`, `XtdComment.followup`), records `SesFeedbackEvent`, and is idempotent on repeat calls / duplicate `sns_message_id`.
   - Case-insensitive email matching (`User@Example.com` vs `user@example.com`).
   - Permanent bounce sets `Profile.status = 'not_exist'`; complaint sets `Profile.status = 'complained'` and is not downgraded to `not_exist` by a subsequent bounce.
   - Address with no `User` still creates/updates standalone `mass_mailer.Profile`, clears anonymous `XtdComment.followup`, and logs `SesFeedbackEvent`.
2. **SNS webhook view tests (`mass_mailer`):**
   - Uses an ephemeral RSA keypair + self-signed X.509 cert generated in test memory with `cryptography`, mocking `requests.get` for `https://sns.eu-west-1.amazonaws.com/SimpleNotificationService-test.pem`.
   - Valid `SubscriptionConfirmation` hits `SubscribeURL` and returns `200`.
   - Valid `Notification` with SES Identity `notificationType: "Complaint"` unsubscribes recipients.
   - Valid `Notification` with SES Configuration Set `eventType: "Complaint"` also unsubscribes recipients.
   - Valid `Bounce` with `bounceType: "Permanent"` unsubscribes recipients; `bounceType: "Transient"` does **not** unsubscribe any target.
   - Tampered signature, untrusted `SigningCertURL` host (e.g. `https://evil.example.com/cert.pem`), or disallowed `TopicArn` (when `AWS_SES_SNS_TOPIC_ARNS` is set) is rejected (`400`/`403`) with zero DB unsubscribes.
3. **Backfill command tests (`mass_mailer`):**
   - `--from-ses` with mocked paginated `boto3` `sesv2.list_suppressed_destinations` (`NextToken` pagination) and `--file` input; `--dry-run` mutates nothing; live run unsubscribes all targets and is idempotent on re-run.
4. **Comment captcha tests (`home`):**
   - Anonymous GET on an article page with `allow_comments=True` renders `captcha_0` / `captcha_1` and `/captcha/image/...` in the comment form.
   - Authenticated GET (user with email) does **not** render `captcha_0` / `captcha_1` and creates **zero** `CaptchaStore` rows.
   - Anonymous POST to `/comments/post/` without captcha or with wrong captcha renders errors, creates **no** comment, and sends **0** confirmation emails (`len(mail.outbox) == 0`).
   - Anonymous POST to `/comments/post/` with valid `CaptchaStore` challenge/response succeeds (`302` to `comments-xtd-sent`) and sends **1** confirmation email.
   - Anonymous POST to `/comments/api/comment/` without captcha returns `400` and sends **0** emails.
   - Authenticated POST (user with email) to `/comments/post/` and `/comments/api/comment/` without captcha succeeds and posts the comment.
