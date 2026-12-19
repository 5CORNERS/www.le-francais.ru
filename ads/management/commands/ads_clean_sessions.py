# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import base64
import copy
from datetime import timedelta
import time

from django.core.management.base import BaseCommand
from django.db import connection, reset_queries, transaction
from django.utils import timezone
from django.utils.encoding import force_bytes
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
            help='Target number of session rows processed per batch (default: 10000).',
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

    def _log(self, message):
        self.stdout.write(message)
        if hasattr(self.stdout, 'flush'):
            self.stdout.flush()

    def _pause(self, sleep_ms):
        if sleep_ms and sleep_ms > 0:
            time.sleep(sleep_ms / 1000.0)

    def _get_total_heap_blocks(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT COALESCE(pg_relation_size('user_sessions_session') / "
                "current_setting('block_size')::bigint, 0)"
            )
            row = cursor.fetchone()
            return int(row[0]) if row and row[0] else 0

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
        self._log('[Phase 1] Checking expired sessions...')
        expired_deleted = 0
        if dry_run:
            expired_deleted = Session.objects.filter(expire_date__lt=now).count()
            self._log('[Phase 1] DRY-RUN expired_to_delete=%d' % expired_deleted)
            reset_queries()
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
                self._log('[Phase 1] expired_deleted=%d' % expired_deleted)
                reset_queries()
                self._pause(sleep_ms)

        # Phase 2: Sequential Tid Range Scan over heap blocks + C base64 fast-path
        total_blocks = self._get_total_heap_blocks()
        pages_per_batch = max(1, batch_size // 8)
        self._log(
            '[Phase 2] Scanning %d heap blocks (%d blocks/batch)...'
            % (total_blocks, pages_per_batch)
        )

        anon_scanned = 0
        anon_deleted = 0
        anon_pruned = 0

        for batch_idx, start_block in enumerate(range(0, total_blocks, pages_per_batch), start=1):
            end_block = min(total_blocks, start_block + pages_per_batch)
            start_tid = '(%d,0)' % start_block
            end_tid = '(%d,0)' % end_block

            with connection.cursor() as cursor:
                cursor.execute(
                    (
                        'SELECT session_key, session_data '
                        'FROM user_sessions_session '
                        'WHERE ctid >= %s::tid '
                        '  AND ctid < %s::tid '
                        '  AND user_id IS NULL '
                        '  AND last_activity < %s '
                        '  AND expire_date >= %s'
                    ),
                    [start_tid, end_tid, anon_cutoff, now],
                )
                rows = cursor.fetchall()

            anon_scanned += len(rows)
            to_delete = []
            to_keep = []
            to_update = []

            for session_key, raw_data in rows:
                try:
                    raw_bytes = base64.b64decode(force_bytes(raw_data))
                except Exception:
                    raw_bytes = b''
                if b'ads_cappings' not in raw_bytes:
                    to_delete.append(session_key)
                    continue

                data, used_legacy = decode_session_data_compat(store, raw_data)
                if not isinstance(data, dict):
                    data = {}
                before = copy.deepcopy(data)
                clear_session_data(data)

                cappings = data.get('ads_cappings')
                if not isinstance(cappings, dict) or not cappings:
                    to_delete.append(session_key)
                else:
                    to_keep.append(session_key)
                    if data != before or used_legacy:
                        to_update.append((session_key, store.encode(data)))

            if dry_run:
                anon_deleted += len(to_delete)
                anon_pruned += len(to_update)
            else:
                if to_delete:
                    if len(to_delete) <= batch_size:
                        with transaction.atomic():
                            with connection.cursor() as cursor:
                                cursor.execute(
                                    (
                                        'DELETE FROM user_sessions_session '
                                        'WHERE ctid >= %s::tid '
                                        '  AND ctid < %s::tid '
                                        '  AND user_id IS NULL '
                                        '  AND last_activity < %s '
                                        '  AND expire_date >= %s '
                                        '  AND NOT (session_key = ANY(%s::text[]))'
                                    ),
                                    [start_tid, end_tid, anon_cutoff, now, to_keep],
                                )
                                anon_deleted += cursor.rowcount
                    else:
                        for idx in range(0, len(to_delete), batch_size):
                            chunk = to_delete[idx:idx + batch_size]
                            with transaction.atomic():
                                deleted, _ = Session.objects.filter(session_key__in=chunk).delete()
                            anon_deleted += deleted
                            if idx + batch_size < len(to_delete):
                                self._pause(sleep_ms)

                if to_update:
                    for idx in range(0, len(to_update), batch_size):
                        chunk = to_update[idx:idx + batch_size]
                        self._bulk_update_session_data(chunk)
                        anon_pruned += len(chunk)

                self._pause(sleep_ms)

            reset_queries()

            if batch_idx == 1 or batch_idx % 10 == 0 or end_block == total_blocks:
                pct = (100.0 * end_block / total_blocks) if total_blocks else 100.0
                self._log(
                    '[Phase 2] blocks=%d/%d (%.1f%%) scanned=%d to_delete=%d to_prune=%d'
                    % (end_block, total_blocks, pct, anon_scanned, anon_deleted, anon_pruned)
                )

        mode = 'DRY-RUN' if dry_run else 'DONE'
        self._log(
            '[%s] expired_deleted=%d anon_scanned=%d anon_deleted=%d anon_pruned=%d'
            % (mode, expired_deleted, anon_scanned, anon_deleted, anon_pruned)
        )
