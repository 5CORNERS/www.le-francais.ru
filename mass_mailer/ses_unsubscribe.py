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
    pybb_profile_model = pybb_util.get_pybb_profile_model()
    for user in users:
        pybb_prof = pybb_profile_model.objects.filter(user=user).first()
        if (
            pybb_prof is None
            or getattr(pybb_prof, 'receive_emails', True)
            or getattr(pybb_prof, 'autosubscribe', False)
        ):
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
