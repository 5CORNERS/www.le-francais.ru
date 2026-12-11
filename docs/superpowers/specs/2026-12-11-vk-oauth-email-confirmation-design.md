# VK & Social OAuth Missing-Email Confirmation Design

**Date:** 2026-12-11  
**Project:** Le-Francais.ru / Le-Francais.online (`le-francais`, production branch `render`)  
**Status:** Approved in chat

---

## 1. Problem Statement

Social login on `www.le-francais.online` uses `python-social-auth` (`social-auth-app-django==4.0.0`, `social-auth-core==3.3.3`) with `VKOAuth2` (`SOCIAL_AUTH_VK_OAUTH2_SCOPE = ['email']` in `le_francais/settings/base.py:498`).

When a VKontakte user has a phone-only VK account (no email bound to VK) or unchecks email permission on VK's OAuth consent screen, VK omits `email` from the token response and `VKOAuth2.get_user_details()` sets `details['email'] = ''`. Two defects in `SOCIAL_AUTH_PIPELINE` (`le_francais/settings/base.py:450-496`) then cause an unhandled HTTP 500:

1. **`social_user` is commented out (`le_francais/settings/base.py:467`):** Because `'social_core.pipeline.social_auth.social_user'` is disabled, the pipeline never checks `social_auth_usersocialauth` by `(provider, uid)` upfront. Even if a VK account were already linked to a `User`, it would not be recognized without an email from VK (and every repeat social login across all 16,800+ linked social accounts currently hits a PostgreSQL `IntegrityError` fallback inside `associate_user`).
2. **Unhandled `ValueError('Email is required')`:** With `details['email'] == ''`, `associate_by_email` skips (`user` stays `None`) and `create_user` calls `CustomUserManager._create_user(username=..., email='')` (`custom_user/models.py:21-22`), which raises `ValueError('Email is required')`. Because `ValueError` is not a `SocialAuthBaseException`, `SocialAuthExceptionMiddleware` does not catch it and `/complete/vk-oauth2/` crashes with HTTP 500.

---

## 2. Approved Product Behavior

1. **One-click login for linked accounts (`social_user` re-enabled):**
   - Re-enable `'social_core.pipeline.social_auth.social_user'` in `SOCIAL_AUTH_PIPELINE`.
   - Once a VK (or other OAuth) `uid` is associated with a `User` in `social_auth_usersocialauth`, every subsequent login via that provider resolves `social.user` immediately — even when VK still sends no email.
2. **Missing-email prompt & confirmation link:**
   - Whenever `user is None` and `not details.get('email')` (covers VK and any other provider that omits email, such as phone-only Facebook accounts), pause the pipeline via `@partial_step(save_to_session=False)` (`custom_user.pipeline.require_verified_email`) and redirect to `/accounts/social/email/?partial_token=<token>`.
   - The user enters their email address; the server sends a Russian confirmation email (`DEFAULT_FROM_EMAIL` via SES) with a clickable link to `/accounts/social/confirm-email/?partial_token=<token>&code=<code>`.
   - The prompt page uses Post/Redirect/Get (`?partial_token=<token>&sent=1`) and lets the user resend the email or change the email address (`?partial_token=<token>&change=1`).
3. **Existing account linking (Option A):**
   - Clicking the confirmation link proves inbox ownership.
   - When the pipeline resumes with the verified email, `associate_by_email` matches any existing `User` with `email__iexact=verified_email`, links `(provider, uid)` to that existing `User` (preserving paid lessons, cups, forum history, and `?next=` redirects such as `courses.le-francais.online`), and logs them in.
4. **New account creation:**
   - If no `User` exists with that email, `create_user` creates a new `User`, `associate_user` saves `UserSocialAuth(provider, uid, user)`, `create_allauth_email` creates/verifies `EmailAddress(verified=True, primary=True)`, and `do_complete` logs the user in and redirects to `NEW_USER_REDIRECT_URL` (`/accounts/username/change_new`).

---

## 3. Architecture & Data Flow

```text
User clicks "ВКонтакте" -> /login/vk-oauth2/?next=<next>
  -> VK OAuth consent -> /complete/vk-oauth2/?code=...&state=...
    -> social_details, social_uid, auth_allowed
    -> social_user:
         if (provider, uid) exists in social_auth_usersocialauth -> user = social.user -> login immediately
    -> get_username
    -> require_verified_email (@partial_step(save_to_session=False)):
         if user is None and not details.get('email'):
           - prune stale Partial/Code (>48h)
           - store next_url (str) & partial_created_at (int) in current_partial.kwargs
           - redirect -> /accounts/social/email/?partial_token=<token>
  -> User submits email at POST /accounts/social/email/
       - rate-limit: 60s cooldown, max 5 sends per partial token
       - create Code.make_code(email)
       - save pending_email, pending_code, last_email_sent_at, email_send_count (str/int only) on Partial
       - send Russian HTML+text confirmation email via EmailMultiAlternatives
       - redirect (PRG) -> /accounts/social/email/?partial_token=<token>&sent=1
  -> User clicks link in email -> GET /accounts/social/confirm-email/?partial_token=<token>&code=<code>
       - HEAD/GET never mutates Partial or Code (safe against email link-scanner prefetching)
       - renders auto-submitting POST form + visible "Подтвердить e-mail и войти" fallback button
  -> POST /accounts/social/confirm-email/
       - validates Partial & Code (non-expired <=24h, pending_code match)
       - redirects -> /complete/<backend>/?partial_token=<token>&verification_code=<code>[&next=<next_url>]
  -> /complete/<backend>/ resumes require_verified_email:
       - validates partial_created_at <= 24h, constant_time_compare(code, pending_code),
         Code.email == pending_email, Code.timestamp <= 24h, and atomic UPDATE verified=False -> True
       - injects details['email'] = pending_email
  -> associate_by_email (links existing User for Option A)
  -> create_user (if new) -> associate_user -> create_allauth_email (iexact-safe)
  -> load_extra_data -> user_details -> login -> redirect (next_url or NEW_USER_REDIRECT_URL)
```

---

## 4. Security, Storage & Edge-Case Invariants

1. **Zero DB Migrations:** Reuses `social_django.models.Partial` (`social_auth_partial`) and `social_django.models.Code` (`social_auth_code`), both already migrated in local and production PostgreSQL.
2. **No Session Hijacking (`save_to_session=False`):** Using `@partial_step(save_to_session=False)` prevents an abandoned partial token in the session from hijacking a subsequent fresh `/complete/<backend>/?code=...` OAuth callback in the same browser.
3. **`SERIALIZABLE_TYPES` Compliance:** `social_core.pipeline.utils.SERIALIZABLE_TYPES` accepts `str`, `int`, `bool`, `dict`, `list`, `None` — **not `float`**. All timestamps stored in `partial.data['kwargs']` (`partial_created_at`, `last_email_sent_at`) MUST be `int(time.time())`.
4. **24-Hour TTL & 48-Hour Cleanup:** Both `Partial` and `Code` expire after `86400` seconds (24 hours). Rows older than `172800` seconds (48 hours) are opportunistically pruned when pausing a new partial.
5. **Cross-Partial & Stale-Email Protection:** Each email send overwrites `pending_email` and `pending_code` on `Partial`. Changing the email address or resending automatically invalidates any earlier `Code` for that partial. Confirmation validates `constant_time_compare(verification_code, pending_code)` and consumes the code atomically with `Code.objects.filter(pk=code_obj.pk, verified=False).update(verified=True) == 1`.
6. **Email Scanner Prefetch Safety:** `HEAD` and `GET` on `/accounts/social/confirm-email/` never burn `Partial` or `Code`. Only `POST` advances to `/complete/<backend>/`.
7. **Double-Click / Re-Open UX:** If `Partial` has already been consumed and `Code.verified` is `True` (`<= 24h`), visiting `/accounts/social/confirm-email/` redirects to `/` if the user is already authenticated with that email, or displays a friendly *"E-mail уже подтверждён"* card with a link to `/accounts/login/`.
8. **Case-Insensitive `EmailAddress` Handling:** `SocialEmailForm.clean_email()` strips and lowercases user input. `create_allauth_email` looks up `EmailAddress.objects.filter(user=user, email__iexact=user.email).first()` before creating a new row so linking an existing mixed-case `User.email` never creates duplicate `EmailAddress` rows.
9. **Visible Social-Auth Errors on `/accounts/login/`:** `home/templates/account/login.html` renders Django `messages` alerts above the login form, translating `'This account is already in use.'` and `'Email verification failed.'` into clear Russian.

---

## 5. Technical Constraints

- **Python:** 3.7.16 strictly (no `:=`, no positional-only `/`, no `match/case`).
- **Django / Wagtail:** Django 1.11.29, Wagtail 2.1 (`django.conf.urls.url`, `django.urls.reverse`, `django.utils.http.urlquote`).
- **File Formatting:** UTF-8 without BOM, CRLF (`\r\n`) line endings for new files.
- **Git Mandate:** Target branch is `render`; never stage or commit without explicit user instruction.
