import json
from datetime import datetime, timedelta
from unittest import mock

from django.db.models.query import QuerySet
from django.test import SimpleTestCase, TestCase, override_settings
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


@override_settings(COVERBE_SYNC_SECRET='s3cret')
class PushTests(TestCase):
    url = '/api/coverbe/articles/'

    def push(self, body, auth='Bearer s3cret'):
        headers = {} if auth is None else {'HTTP_AUTHORIZATION': auth}
        if not isinstance(body, str):
            body = json.dumps(body)
        return self.client.post(self.url, body, content_type='application/json', secure=True, **headers)

    def body(self, **changes):
        data = {'verb': 'parler', 'asOf': '2026-12-25T10:01:00.000Z', 'article': {'verb': 'parler', 'n': 1}}
        data.update(changes)
        return data

    def test_stores_article(self):
        self.assertEqual(self.push(self.body()).status_code, 204)
        row = CoverbeArticle.objects.get()
        self.assertEqual((row.verb, json.loads(row.payload)['n'], row.as_of), ('parler', 1, T2))

    def test_deletes_article(self):
        store_article('parler', {'verb': 'parler'}, T1)
        self.assertEqual(self.push(self.body(article=None)).status_code, 204)
        self.assertIsNone(CoverbeArticle.objects.get().payload)

    def test_older_push_is_accepted_but_ignored(self):
        store_article('parler', {'verb': 'parler', 'n': 9}, T3)
        self.assertEqual(self.push(self.body()).status_code, 204)
        self.assertEqual(json.loads(CoverbeArticle.objects.get().payload)['n'], 9)

    def test_rejects_bad_or_missing_secret(self):
        for auth in ('Bearer wrong', 's3cret', 'Bearer \u00e9', None):
            with self.subTest(auth=auth):
                self.assertEqual(self.push(self.body(), auth=auth).status_code, 401)
        self.assertFalse(CoverbeArticle.objects.exists())

    def test_rejects_everything_when_secret_unset(self):
        with override_settings(COVERBE_SYNC_SECRET=''):
            for auth in ('Bearer ', 'Bearer', None):
                with self.subTest(auth=auth):
                    self.assertEqual(self.push(self.body(), auth=auth).status_code, 401)

    def test_rejects_bad_data(self):
        missing_article = self.body()
        del missing_article['article']
        bad = ['{', '[]', '"x"', missing_article,
               self.body(verb=''), self.body(verb='  '), self.body(verb=5), self.body(verb='a' * 129),
               self.body(asOf='soon'), self.body(asOf=None),
               self.body(article='text'), self.body(article={'verb': 'finir'}), self.body(article={})]
        for body in bad:
            with self.subTest(body=body):
                self.assertEqual(self.push(body).status_code, 400)
        self.assertFalse(CoverbeArticle.objects.exists())

    def test_get_not_allowed(self):
        self.assertEqual(self.client.get(self.url, secure=True).status_code, 405)
