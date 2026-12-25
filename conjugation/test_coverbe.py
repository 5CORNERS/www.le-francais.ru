import json
from datetime import datetime, timedelta
from unittest import mock

from django.db.models.query import QuerySet
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from conjugation.coverbe import parse_as_of, store_article
from conjugation.models import CoverbeArticle

T1 = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)
T2 = T1 + timedelta(minutes=1)
T3 = T1 + timedelta(minutes=2)


class ParseAsOfTests(SimpleTestCase):
    def test_reads_javascript_iso_string(self):
        self.assertEqual(parse_as_of('2026-12-25T10:00:00.000Z'), T1)

    def test_rejects_invalid_or_naive_values(self):
        for value in ('', 'soon', '2026-12-25T10:00:00', '2026-13-45T10:00:00Z', None, 5):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    parse_as_of(value)


class StoreArticleTests(TestCase):
    def test_newer_wins_and_older_or_equal_is_ignored(self):
        self.assertTrue(store_article('parler', {'verb': 'parler', 'n': 1}, T1))
        self.assertTrue(store_article('parler', {'verb': 'parler', 'n': 2}, T2))
        self.assertFalse(store_article('parler', {'verb': 'parler', 'n': 3}, T1))
        self.assertFalse(store_article('parler', {'verb': 'parler', 'n': 4}, T2))
        self.assertEqual(json.loads(CoverbeArticle.objects.get().payload)['n'], 2)

    def test_late_push_cannot_restore_deleted_article(self):
        store_article('parler', None, T2)
        self.assertFalse(store_article('parler', {'verb': 'parler'}, T1))
        self.assertIsNone(CoverbeArticle.objects.get().payload)

    def test_accent_forms_share_one_row(self):
        store_article('e\u0301tudier', {'verb': 'x'}, T1)
        store_article('\u00e9tudier', {'verb': 'x'}, T2)
        self.assertEqual(CoverbeArticle.objects.get().verb, '\u00e9tudier')

    def test_insert_race_falls_back_to_update(self):
        # Another push inserts the row between our update and our insert.
        store_article('parler', {'verb': 'parler', 'n': 1}, T1)
        real_update = QuerySet.update
        calls = []

        def update(queryset, **kwargs):
            calls.append(1)
            return 0 if len(calls) == 1 else real_update(queryset, **kwargs)

        with mock.patch.object(QuerySet, 'update', update):
            self.assertTrue(store_article('parler', {'verb': 'parler', 'n': 2}, T2))
        self.assertEqual(json.loads(CoverbeArticle.objects.get().payload)['n'], 2)
