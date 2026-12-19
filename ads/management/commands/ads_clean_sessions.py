# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import copy
from datetime import timedelta
import time

from django.core.management.base import BaseCommand
from django.db import connection, reset_queries, transaction
from django.utils import timezone
from psycopg2.extras import execute_values

from ads.utils import clear_session_data
from le_francais.middleware import decode_session_data_compat
from user_sessions.backends.db import SessionStore
from user_sessions.models import Session


class Command(BaseCommand):
    help = (
        'Deletes expired sessions and stale anonymous sessions without active '
        'ads_cappings in bounded batches without bumping last_activity.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--batch-size',
            type=int,
            default=10000,
            help='Number of session rows processed per batch (default: 10000).',
        )
        parser.add_argument(
            '--anon-hours',
            type=int,
            default=48,
            help='Minimum age in hours before anonymous non-capped sessions are purged (default: 48).',
        )
        parser.add_argument(
            '--sleep-ms',
            type=int,
            default=0,
            help='Optional pause in milliseconds between batches to pace WAL generation (default: 0).',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            default=False,
            help='Report counts without deleting or updating any rows.',
        )

    def _pause(self, sleep_ms):
        if sleep_ms and sleep_ms > 0:
            time.sleep(sleep_ms / 1000.0)

    def _bulk_update_session_data(self, updates):
        if not updates:
            return
        with transaction.atomic():
            with connection.cursor() as cursor:
                execute_values(
                    cursor,
                    (
                        'UPDATE user_sessions_session AS s '
                        'SET session_data = v.session_data '
                        'FROM (VALUES %s) AS v(session_key, session_data) '
                        'WHERE s.session_key = v.session_key'
                    ),
                    updates,
                    page_size=1000,
                )

    def handle(self, *args, **options):
        batch_size = max(1, int(options['batch_size']))
        anon_hours = max(1, int(options['anon_hours']))
        sleep_ms = max(0, int(options['sleep_ms']))
        dry_run = bool(options['dry_run'])

        now = timezone.now()
        anon_cutoff = now - timedelta(hours=anon_hours)
        store = SessionStore()

        # Phase 1: Delete expired sessions in PK batches
        expired_deleted = 0
        if dry_run:
            expired_deleted = Session.objects.filter(expire_date__lt=now).count()
        else:
            while True:
                pks = list(
                    Session.objects.filter(expire_date__lt=now)
                    .values_list('session_key', flat=True)[:batch_size]
                )
                if not pks:
                    break
                with transaction.atomic():
                    deleted, _ = Session.objects.filter(session_key__in=pks).delete()
                expired_deleted += deleted
                reset_queries()
                self._pause(sleep_ms)

        # Phase 2: Keyset stream stale anonymous sessions
        anon_scanned = 0
        anon_deleted = 0
        anon_pruned = 0
        last_key = ''

        while True:
            rows = list(
                Session.objects.filter(
                    user_id__isnull=True,
                    last_activity__lt=anon_cutoff,
                    session_key__gt=last_key,
                )
                .order_by('session_key')
                .values_list('session_key', 'session_data')[:batch_size]
            )
            if not rows:
                break

            last_key = rows[-1][0]
            anon_scanned += len(rows)
            to_delete = []
            to_update = []

            for session_key, raw_data in rows:
                data, used_legacy = decode_session_data_compat(store, raw_data)
                if not isinstance(data, dict):
                    data = {}
                before = copy.deepcopy(data)
                clear_session_data(data)

                cappings = data.get('ads_cappings')
                if not isinstance(cappings, dict) or not cappings:
                    to_delete.append(session_key)
                elif data != before or used_legacy:
                    to_update.append((session_key, store.encode(data)))

            if dry_run:
                anon_deleted += len(to_delete)
                anon_pruned += len(to_update)
            else:
                if to_delete:
                    with transaction.atomic():
                        deleted, _ = Session.objects.filter(session_key__in=to_delete).delete()
                    anon_deleted += deleted
                if to_update:
                    self._bulk_update_session_data(to_update)
                    anon_pruned += len(to_update)
                reset_queries()
                self._pause(sleep_ms)

        mode = 'DRY-RUN' if dry_run else 'DONE'
        self.stdout.write(
            '[%s] expired_deleted=%d anon_scanned=%d anon_deleted=%d anon_pruned=%d'
            % (mode, expired_deleted, anon_scanned, anon_deleted, anon_pruned)
        )
