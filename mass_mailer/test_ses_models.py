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
