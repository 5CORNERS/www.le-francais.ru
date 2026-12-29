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
        with self.assertRaises(CommandError) as ctx:
            call_command('unsubscribe_ses_suppressed')
        self.assertIn('--from-ses', str(ctx.exception))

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

    def test_file_default_reason_and_skips_invalid_lines(self):
        fd, tmp_path = tempfile.mkstemp(suffix='.txt')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                f.write('\n')
                f.write('# comment line\n')
                f.write('not-an-email\n')
                f.write('  CMD2@EXAMPLE.COM  \n')

            out = StringIO()
            call_command(
                'unsubscribe_ses_suppressed',
                '--file',
                tmp_path,
                '--default-reason',
                'bounce',
                stdout=out,
            )
            self.assertIn('APPLIED: addresses=1', out.getvalue())
            self.assertEqual(Profile.objects.get(user=self.u2).status, PROFILE_STATUS_EMAIL_NOT_EXIST)
            event = SesFeedbackEvent.objects.get(
                email='cmd2@example.com',
                source=SesFeedbackEvent.SOURCE_BACKFILL,
            )
            self.assertEqual(event.event_type, SesFeedbackEvent.EVENT_BOUNCE_PERMANENT)
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
