import re
from unittest import mock

from django.contrib.sites.models import Site as DjangoSite
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext

from conjugation.coverbe import store_article
from conjugation.models import Verb
from conjugation.sitemap import ConjugationSitemap
from conjugation.test_coverbe import T1, T2
from conjugation.test_verb_forms import create_site, make_verb

SITEMAP = '/sitemap-conjugation.xml'


@override_settings(STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class ConjugationSitemapTests(TestCase):
    def setUp(self):
        create_site()
        DjangoSite.objects.get_or_create(pk=1, defaults={'domain': 'testserver', 'name': 'testserver'})

    def entries(self, url=SITEMAP):
        response = self.client.get(url, secure=True)
        self.assertEqual(response.status_code, 200)
        entries = []
        for entry in re.findall('<url>(.*?)</url>', response.content.decode('utf-8'), re.DOTALL):
            tags = dict(re.findall(r'<(\w+)>(.*?)</\1>', entry))
            tags['path'] = re.sub('^https?://[^/]+', '', tags['loc'])
            entries.append(tags)
        return entries

    def paths(self, url=SITEMAP):
        return [entry['path'] for entry in self.entries(url)]

    def make_verbs(self):
        make_verb('progresser')
        make_verb('donner', can_passive=True)
        make_verb('habiller', can_reflexive=True, can_passive=True, with_reflexive=True)
        make_verb('évanouer', 'evanouer', reflexive_only=True, can_passive=True, with_reflexive=True)
        make_verb('aller', can_be_pronoun=True)
        make_verb('ressorter', homonym=1)
        make_verb('ressorter', homonym=2)

    def test_lists_single_forms_once(self):
        self.make_verbs()
        expected = [form.url for verb in Verb.objects.order_by('pk') for form in verb.single_forms()]
        # Shares its address with the next verb, and its page shows the first one
        first = make_verb('pecher')
        make_verb('pêcher', 'pecher', can_passive=True)
        expected += [form.url for form in first.single_forms()]
        self.assertEqual(self.paths(), expected)
        self.assertEqual(len(set(expected)), len(expected))
        self.assertIn('/conjugaison/ressorter_2/', expected)

    def test_listed_pages_do_not_redirect(self):
        self.make_verbs()
        for path in self.paths():
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path, secure=True).status_code, 200)

    def test_shared_address_follows_the_verb_its_page_shows(self):
        make_verb('pêcher', 'pecher', can_passive=True)
        make_verb('pécher', 'pecher', homonym=1)
        paths = self.paths()
        self.assertEqual(paths, [
            '/conjugaison/pecher/', '/conjugaison/pecher_negation/', '/conjugaison/pecher_question/'])
        for path in paths:
            self.assertEqual(self.client.get(path, secure=True).status_code, 200)

    def test_priority_follows_visits_and_puts_main_forms_first(self):
        for infinitive, count in (('donner', 5), ('parler', 900), ('aimer', 0), ('laver', 70), ('porter', 30),
                                  ('chanter', 1)):
            make_verb(infinitive, count=count)
        with mock.patch('conjugation.sitemap.PRIORITY_RANKS', ((1, 1.0), (2, 0.9), (3, 0.8), (4, 0.7))):
            priorities = {entry['path'].split('/')[2]: entry['priority'] for entry in self.entries()}
        main = {name: value for name, value in priorities.items() if '_' not in name}
        self.assertEqual(main, {
            'parler': '1.0', 'laver': '0.9', 'porter': '0.8', 'donner': '0.7', 'chanter': '0.6', 'aimer': '0.6'})
        for name, value in main.items():
            for form in ('negation', 'question'):
                self.assertEqual(float(priorities[name + '_' + form]), round(float(value) - 0.5, 1))
        others = [value for name, value in priorities.items() if '_' in name]
        self.assertLess(max(others), min(main.values()))

    def test_lastmod(self):
        make_verb('évaluer', 'evaluer')
        make_verb('donner')
        store_article('évaluer', {'verb': 'évaluer'}, T1)
        store_article('évaluer', {'verb': 'évaluer'}, T2)
        dates = {entry['path']: entry.get('lastmod') for entry in self.entries()}
        self.assertEqual(dates, {
            '/conjugaison/evaluer/': '2026-12-25', '/conjugaison/evaluer_negation/': '2026-12-25',
            '/conjugaison/evaluer_question/': '2026-12-25', '/conjugaison/donner/': None,
            '/conjugaison/donner_negation/': None, '/conjugaison/donner_question/': None})

    def test_last_modified_header_needs_every_date(self):
        make_verb('donner')
        store_article('donner', {'verb': 'donner'}, T1)
        self.assertEqual(self.client.get(SITEMAP, secure=True)['Last-Modified'], 'Fri, 25 Dec 2026 10:00:00 GMT')
        make_verb('parler')
        self.assertFalse(self.client.get(SITEMAP, secure=True).has_header('Last-Modified'))

    def test_pages(self):
        make_verb('donner')
        make_verb('parler')
        with mock.patch.object(ConjugationSitemap, 'limit', 1):
            index = self.client.get('/sitemap.xml', secure=True).content.decode('utf-8')
            self.assertIn('/sitemap-conjugation.xml?p=2<', index)
            self.assertNotIn('/sitemap-conjugation.xml?p=3<', index)
            pages = self.paths(), self.paths(SITEMAP + '?p=2')
        self.assertEqual([page[0] for page in pages], ['/conjugaison/donner/', '/conjugaison/parler/'])

    def test_queries(self):
        def count():
            with CaptureQueriesContext(connection, ) as queries:
                self.paths()
            return len(queries)

        make_verb('donner', can_reflexive=True, with_reflexive=True)
        make_verb('parler', can_reflexive=True)
        count()
        before = count()
        for infinitive in ('laver', 'porter', 'aimer'):
            make_verb(infinitive, can_reflexive=True, with_reflexive=True)
        self.assertEqual(count(), before)
