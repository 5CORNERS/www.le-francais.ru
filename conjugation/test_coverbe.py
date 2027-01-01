import json
import os
from datetime import datetime, timedelta
from io import StringIO
from unittest import mock

import requests
from django.core.management import CommandError, call_command
from django.db.models.query import QuerySet
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from django.utils.html import conditional_escape
from wagtail.core.models import Page, Site

from conjugation.coverbe import article_for_page, json_for_script, parse_as_of, store_article
from conjugation.models import CoverbeArticle, Template, Verb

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

    def test_payload_carries_the_normalized_verb(self):
        store_article('parler ', {'verb': 'parler '}, T1)
        self.assertEqual(json.loads(CoverbeArticle.objects.get().payload), {'verb': 'parler'})

    def test_accent_forms_share_one_row(self):
        store_article('e\u0301tudier', {'verb': 'x'}, T1)
        store_article('\u00e9tudier', {'verb': 'x'}, T2)
        self.assertEqual(CoverbeArticle.objects.get().verb, '\u00e9tudier')

    def assert_times(self, as_of, changed_at, verb='parler'):
        row = CoverbeArticle.objects.get(verb=verb)
        self.assertEqual((row.as_of, row.changed_at), (as_of, changed_at))

    def test_changed_at_moves_only_with_the_content(self):
        store_article('parler', {'verb': 'parler', 'n': 1, 'm': 2}, T1)
        self.assert_times(T1, T1)
        store_article('parler', {'m': 2, 'n': 1, 'verb': 'parler'}, T2)
        self.assert_times(T2, T1)
        store_article('parler', {'verb': 'parler', 'n': 3}, T3)
        self.assert_times(T3, T3)

    def test_unknown_change_date_stays_unknown(self):
        store_article('parler', {'verb': 'parler'}, T1)
        CoverbeArticle.objects.update(changed_at=None)
        store_article('parler', {'verb': 'parler'}, T2)
        self.assert_times(T2, None)

    def test_deletion_is_a_change_once(self):
        store_article('parler', {'verb': 'parler'}, T1)
        store_article('parler', None, T2)
        self.assert_times(T2, T2)
        store_article('parler', None, T3)
        self.assert_times(T3, T2)

    def test_deletion_of_an_unknown_article_is_no_change(self):
        store_article('parler', None, T1)
        self.assert_times(T1, None)

    def test_older_push_does_not_touch_the_dates(self):
        store_article('parler', {'verb': 'parler', 'n': 1}, T2)
        store_article('parler', {'verb': 'parler', 'n': 2}, T1)
        self.assert_times(T2, T2)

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


@override_settings(COVERBE_SYNC_SECRET='s3cret', COVERBE_EXPORT_URL='https://coverbe.test/export')
class SyncTests(TestCase):
    def sync(self, data, status=200):
        response = mock.Mock(status_code=status)
        response.json.side_effect = data if isinstance(data, Exception) else None
        response.json.return_value = data
        response.raise_for_status.side_effect = requests.HTTPError('500') if status >= 400 else None
        with mock.patch('conjugation.coverbe.requests.get', return_value=response) as get:
            call_command('sync_coverbe_articles', stdout=StringIO())
        return get

    def export(self, *articles, **changes):
        data = {'asOf': '2026-12-25T10:01:00.000Z', 'count': len(articles), 'articles': list(articles)}
        data.update(changes)
        return data

    def test_stores_and_marks_missing_deleted(self):
        store_article('parler', {'verb': 'parler', 'n': 1}, T1)
        store_article('finir', {'verb': 'finir'}, T1)
        self.sync(self.export({'verb': 'parler', 'n': 2}, {'verb': 'aller'}))
        rows = {row.verb: row.payload for row in CoverbeArticle.objects.all()}
        self.assertEqual(json.loads(rows['parler'])['n'], 2)
        self.assertEqual(json.loads(rows['aller']), {'verb': 'aller'})
        self.assertIsNone(rows['finir'])

    def test_sync_dates_only_real_changes(self):
        for verb in ('parler', 'finir', 'aller'):
            store_article(verb, {'verb': verb, 'n': 1}, T1)
        self.sync(self.export({'n': 1, 'verb': 'parler'}, {'verb': 'aller', 'n': 2}))
        rows = {row.verb: (row.as_of, row.changed_at) for row in CoverbeArticle.objects.all()}
        self.assertEqual(rows, {'parler': (T2, T1), 'aller': (T2, T2), 'finir': (T2, T2)})

    def test_keeps_article_pushed_after_export(self):
        store_article('finir', {'verb': 'finir'}, T3)
        self.sync(self.export({'verb': 'parler'}))
        self.assertIsNotNone(CoverbeArticle.objects.get(verb='finir').payload)

    def test_bad_export_changes_nothing(self):
        store_article('finir', {'verb': 'finir'}, T1)
        parler = {'verb': 'parler'}
        no_time = self.export(parler)
        del no_time['asOf']
        cases = [(self.export(), 200), (self.export(parler, count=2), 200), (self.export(parler, {'n': 1}), 200),
                 (self.export(parler, {'verb': 5}), 200), (no_time, 200), ([], 200), (self.export(parler), 500),
                 (ValueError('not JSON'), 200)]
        for data, status in cases:
            with self.subTest(data=data, status=status):
                with self.assertRaises(CommandError):
                    self.sync(data, status)
        row = CoverbeArticle.objects.get()
        self.assertEqual((row.verb, json.loads(row.payload), row.as_of), ('finir', {'verb': 'finir'}, T1))

    def test_odd_verb_ids_do_not_stop_the_sync(self):
        store_article('finir', {'verb': 'finir'}, T1)
        for articles in (
                [{'verb': 'e\u0301tudier', 'n': 1}, {'verb': '\u00e9tudier', 'n': 2}, {'verb': ' '}, {'verb': 'a' * 129}],
                [{'verb': '\u00e9tudier', 'n': 2}, {'verb': '\u00e9tudier ', 'n': 3}]):
            with self.subTest(articles=articles):
                CoverbeArticle.objects.exclude(verb='finir').delete()
                self.sync(self.export(*articles))
                row = CoverbeArticle.objects.exclude(verb='finir').get()
                self.assertEqual(json.loads(row.payload), {'verb': '\u00e9tudier', 'n': 2})

    def test_only_odd_ids_is_a_bad_export(self):
        with self.assertRaises(CommandError):
            self.sync(self.export({'verb': ' '}))

    def test_connection_failure_is_reported(self):
        with mock.patch('conjugation.coverbe.requests.get', side_effect=requests.ConnectionError('down')):
            with self.assertRaises(CommandError):
                call_command('sync_coverbe_articles', stdout=StringIO())

    def test_sends_secret(self):
        get = self.sync(self.export({'verb': 'parler'}))
        get.assert_called_once_with(
            'https://coverbe.test/export', headers={'Authorization': 'Bearer s3cret'}, timeout=60)


def read_testdata(name):
    path = os.path.join(os.path.dirname(__file__), 'testdata', name)
    with open(path, encoding='utf-8') as f:
        return json.load(f)


class ArticleForPageTests(TestCase):
    def test_missing_or_deleted_article_payload(self):
        # The fixture is Coverbe's own answer for a verb without an article.
        expected = read_testdata('coverbe_no_article.json')
        self.assertEqual(article_for_page('zzzzzz'), expected)
        store_article('zzzzzz', None, T1)
        self.assertEqual(article_for_page('zzzzzz'), expected)

    def test_link_uses_base64url_without_padding(self):
        self.assertIn('"https://coverbe.web.app/w6p0cmU"', article_for_page('\u00eatre')['comment'])

    def test_json_is_safe_in_script(self):
        data = {'a': '</script><!--&\u2028\u2029', 'b': 'глагол'}
        text = json_for_script(data)
        for char in '<>&\u2028\u2029':
            self.assertNotIn(char, text)
        self.assertEqual(json.loads(text), data)
        self.assertEqual(conditional_escape(text), text)


@override_settings(STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class VerbPageTests(TestCase):
    marker = '<script type="application/json" id="coverbe-article">'

    def setUp(self):
        root = Page.objects.filter(depth=1).first() or Page.add_root(title='Root', slug='root')
        Site.objects.create(hostname='testserver', root_page=root, is_default_site=True)
        template = Template.objects.create(name='aim:er', new_data=read_testdata('template_aimer.json'))
        for homonym, no_accents in ((None, 'parler'), (1, 'ressortir'), (2, 'ressortir')):
            Verb.objects.create(
                infinitive=no_accents, infinitive_no_accents=no_accents, homonym=homonym, template=template,
                main_part=no_accents[:-2], main_part_no_accents=no_accents[:-2])

    def embedded(self, url):
        response = self.client.get(url, secure=True)
        self.assertEqual(response.status_code, 200)
        parts = response.content.decode('utf-8').split(self.marker)
        return [json.loads(part.split('</script>')[0]) for part in parts[1:]]

    @override_settings(COVERBE_LOCAL_ARTICLES=True)
    def test_page_embeds_article_once_when_on(self):
        store_article('parler', {'verb': 'parler', 'n': 1}, T1)
        self.assertEqual(self.embedded('/conjugaison/parler/'), [{'verb': 'parler', 'n': 1}])

    @override_settings(COVERBE_LOCAL_ARTICLES=True)
    def test_styles_load_before_the_embedded_article_is_shown(self):
        html = self.client.get('/conjugaison/parler/', secure=True).content.decode('utf-8')
        css = html.find('conjugation/css/dictionary.min.css" rel="stylesheet"')
        self.assertTrue(0 < css < html.find('class="dictionnaire"'))

    @override_settings(COVERBE_LOCAL_ARTICLES=False)
    def test_page_has_no_article_when_off(self):
        store_article('parler', {'verb': 'parler', 'n': 1}, T1)
        self.assertEqual(self.embedded('/conjugaison/parler/'), [])

    @override_settings(COVERBE_LOCAL_ARTICLES=True)
    def test_homonyms_share_article(self):
        store_article('ressortir', {'verb': 'ressortir', 'n': 1}, T1)
        for url in ('/conjugaison/ressortir/', '/conjugaison/ressortir_2/'):
            self.assertEqual(self.embedded(url), [{'verb': 'ressortir', 'n': 1}])
