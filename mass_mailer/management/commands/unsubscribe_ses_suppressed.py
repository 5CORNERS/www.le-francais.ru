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
