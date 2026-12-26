# -*- coding: utf-8 -*-
"""Owner notifications and the ads admin filter take their addresses from settings."""

from unittest import mock

from django.core import mail
from django.test import RequestFactory, SimpleTestCase, override_settings

from ads.admin import ExcludeUserFilter
from ads.models import Log
from donations.models import Donation
from home.views import ActivateLesson, GiveMeACoffee

OWNERS = ['owner@example.com', 'second@example.com']


@override_settings(OWNER_NOTIFICATION_EMAILS=OWNERS)
class OwnerNotificationTests(SimpleTestCase):
    def _notified_by(self, view):
        request = RequestFactory().post('/', {'lesson_number': '5'})
        request.user = mock.MagicMock(email='student@example.com', cup_amount=2, cup_credit=0)
        request.user.payed_lessons.all.return_value = []
        lesson = mock.MagicMock(lesson_number=5)
        lesson.add_lesson_to_user.return_value = 1
        # send_mail may be django-mailer's, which queues messages in the database.
        with mock.patch('home.views.LessonPage.objects') as objects, \
                mock.patch('home.views.send_mail') as send_mail:
            objects.get.return_value = lesson
            self.assertContains(view.as_view()(request), 'SUCCESS')
        send_mail.assert_called_once()
        return send_mail.call_args[1]['recipient_list']

    def test_donation_notification_goes_to_configured_owners(self):
        Donation(amount=100, comment='Merci').send_email_notification()
        self.assertEqual([m.to for m in mail.outbox], [OWNERS])

    def test_coffee_notification_goes_to_configured_owners(self):
        self.assertEqual(self._notified_by(GiveMeACoffee), OWNERS)

    def test_activation_notification_goes_to_configured_owners(self):
        self.assertEqual(self._notified_by(ActivateLesson), OWNERS)


class AdsExcludedIpsTests(SimpleTestCase):
    def _sql(self, value='admins'):
        params = {'exclude_users': value} if value else {}
        log_filter = ExcludeUserFilter(None, params, Log, None)
        return str(log_filter.queryset(None, Log.objects.all()).query)

    @override_settings(ADS_EXCLUDED_IPS=['192.0.2.10', '192.0.2.11'])
    def test_admins_filter_excludes_configured_ips_and_superusers(self):
        sql = self._sql()
        self.assertIn('192.0.2.10', sql)
        self.assertIn('192.0.2.11', sql)
        self.assertIn('is_superuser', sql)

    @override_settings(ADS_EXCLUDED_IPS=[])
    def test_admins_filter_without_ips_still_excludes_superusers(self):
        self.assertIn('is_superuser', self._sql())

    @override_settings(ADS_EXCLUDED_IPS=['192.0.2.10'])
    def test_filter_is_inactive_by_default(self):
        self.assertNotIn('192.0.2.10', self._sql(value=None))
