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

    def test_preview_unsubscribe_does_not_create_missing_pybb_profile(self):
        pybb_profile_model = pybb_util.get_pybb_profile_model()
        pybb_profile_model.objects.filter(user=self.user).delete()
        self.assertFalse(pybb_profile_model.objects.filter(user=self.user).exists())

        summary = preview_unsubscribe_email('subuser@example.com')

        self.assertEqual(summary['users_matched'], 1)
        self.assertEqual(summary['pybb_profiles_enabled'], 1)
        self.assertFalse(pybb_profile_model.objects.filter(user=self.user).exists())
