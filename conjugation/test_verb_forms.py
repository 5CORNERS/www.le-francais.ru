import html
import json
import re

from django.test import SimpleTestCase, TestCase, override_settings
from wagtail.core.models import Page, Site

from conjugation.form_text import form_suffix
from conjugation.models import ReflexiveVerb, Template, Verb, VerbSEO
from conjugation.test_coverbe import read_testdata


def create_site():
    root = Page.objects.filter(depth=1).first() or Page.add_root(title='Root', slug='root')
    Site.objects.create(hostname='testserver', root_page=root, is_default_site=True)


def make_verb(infinitive, no_accents=None, with_reflexive=False, **flags):
    no_accents = no_accents or infinitive
    template = Template.objects.filter(name='aim:er').first() or Template.objects.create(
        name='aim:er', new_data=read_testdata('template_aimer.json'))
    verb = Verb.objects.create(
        infinitive=infinitive, infinitive_no_accents=no_accents, template=template,
        main_part=infinitive[:-2], main_part_no_accents=no_accents[:-2], **flags)
    if with_reflexive:
        reflexive = ("s'" if verb.infnitive_first_letter_is_vowel() else 'se ') + infinitive
        ReflexiveVerb.objects.create(verb=verb, infinitive=reflexive, infinitive_no_accents=reflexive)
    return verb


@override_settings(STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class SingleFormsTests(TestCase):
    def setUp(self):
        create_site()

    def keys(self, verb):
        return [form.key for form in verb.single_forms()]

    def urls(self, verb):
        return {form.key: form.url for form in verb.single_forms()}

    def test_keys(self):
        cases = [
            (make_verb('progresser'), ['active', 'negation', 'question']),
            (make_verb('donner', can_passive=True), ['active', 'passive', 'negation', 'question']),
            (make_verb('laver', can_reflexive=True, with_reflexive=True),
             ['active', 'reflexive', 'negation', 'question']),
            (make_verb('aller', can_be_pronoun=True), ['active', 'pronoun', 'negation', 'question']),
            (make_verb('porter', can_passive=True, can_reflexive=True, can_be_pronoun=True, with_reflexive=True),
             ['active', 'reflexive', 'pronoun', 'passive', 'negation', 'question']),
            (make_verb('évanouer', 'evanouer', reflexive_only=True, can_passive=True, with_reflexive=True),
             ['reflexive', 'negation', 'question']),
        ]
        for verb, expected in cases:
            with self.subTest(verb=verb.infinitive):
                self.assertEqual(self.keys(verb), expected)

    def test_urls(self):
        self.assertEqual(self.urls(make_verb('progresser'))['question'], '/conjugaison/progresser_question/')
        habiller = make_verb('habiller', can_reflexive=True, with_reflexive=True)
        self.assertEqual(self.urls(habiller)['reflexive'], '/conjugaison/s_habiller/')
        laver = make_verb('laver', can_reflexive=True, with_reflexive=True)
        self.assertEqual(self.urls(laver)['reflexive'], '/conjugaison/se_laver/')
        evanouer = make_verb('évanouer', 'evanouer', reflexive_only=True, with_reflexive=True)
        self.assertEqual(self.urls(evanouer)['negation'], '/conjugaison/s_evanouer_negation/')
        ressorter = make_verb('ressorter', homonym=2)
        self.assertEqual(self.urls(ressorter)['negation'], '/conjugaison/ressorter_negation_2/')

    def test_missing_reflexive_row(self):
        verb = make_verb('laver', can_reflexive=True)
        self.assertEqual(self.keys(verb), ['active', 'negation', 'question'])

    def test_every_form_opens(self):
        make_verb('progresser')
        make_verb('donner', can_passive=True)
        make_verb('aller', can_be_pronoun=True)
        make_verb('habiller', can_reflexive=True, can_passive=True, with_reflexive=True)
        make_verb('évanouer', 'evanouer', reflexive_only=True, can_passive=True, with_reflexive=True)
        make_verb('ressorter', homonym=1)
        make_verb('ressorter', homonym=2)
        for verb in Verb.objects.all():
            for form in verb.single_forms():
                with self.subTest(url=form.url):
                    self.assertEqual(self.client.get(form.url, secure=True).status_code, 200)


class FormSuffixTests(SimpleTestCase):
    def test_suffix(self):
        cases = [
            ({}, ''),
            ({'passive': True}, 'в пассивном залоге (voix passive)'),
            ({'reflexive': True}, 'в возвратном залоге (voix pronominale)'),
            ({'pronoun': True}, 'в возвратном залоге (voix pronominale)'),
            ({'reflexive_only': True, 'reflexive': True}, ''),
            ({'reflexive_only': True, 'reflexive': True, 'negative': True}, 'в отрицательной форме (négation)'),
            ({'negative': True, 'question': True},
             'в отрицательной форме (négation), в вопросительной форме (question)'),
            ({'feminine': True}, 'в женском роде (féminin)'),
        ]
        for flags, expected in cases:
            with self.subTest(flags=flags):
                self.assertEqual(form_suffix(**flags), expected)


@override_settings(STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class FormPageTests(TestCase):
    passive = 'в пассивном залоге (voix passive)'

    def setUp(self):
        create_site()
        self.verb = make_verb('parler', can_passive=True)

    def page(self, name):
        response = self.client.get('/conjugaison/%s/' % name, secure=True)
        self.assertEqual(response.status_code, 200)
        return response.content.decode('utf-8')

    def part(self, pattern, page):
        return html.unescape(re.search(pattern, page, re.DOTALL).group(1)).strip()

    def title(self, page):
        return self.part('<title>(.*?)</title>', page)

    def description(self, page):
        return self.part('<meta name="description" content="(.*?)"', page)

    def test_title_description_heading(self):
        page = self.page('parler_voix-passive')
        self.assertEqual(self.title(page), 'Спряжение глагола parler ' + self.passive)
        self.assertIn('Спряжение глагола parler %s — ' % self.passive, self.description(page))
        self.assertIn(self.passive, self.part('<h1>(.*?)</h1>', page))

    def test_base_page_keeps_its_text(self):
        page = self.page('parler')
        self.assertEqual(self.title(page), 'Спряжение глагола parler во французском языке.')
        self.assertIn('Спряжение глагола parler — ', self.description(page))

    def test_seo_text_only_on_base_page(self):
        VerbSEO.objects.create(verb=self.verb, title='Свой title', description='Своё описание')
        page = self.page('parler')
        self.assertEqual((self.title(page), self.description(page)), ('Свой title', 'Своё описание'))
        page = self.page('parler_voix-passive')
        self.assertIn(self.passive, self.title(page))
        self.assertIn(self.passive, self.description(page))

    def test_s_en_description(self):
        make_verb('aller', can_be_pronoun=True)
        self.assertIn("глагола s'en aller в возвратном", self.description(self.page('s-en_aller')))

    def test_share_tags_match_the_page(self):
        VerbSEO.objects.create(verb=self.verb, title='Свой "title"', description='Своё описание')
        make_verb('habiller', can_reflexive=True, with_reflexive=True)
        for path in ('', 'parler/', 'parler_voix-passive/', 's_habiller/'):
            with self.subTest(path=path):
                response = self.client.get('/conjugaison/' + path, secure=True)
                page = response.content.decode('utf-8')
                shared = [' '.join(self.part('<meta property="og:%s" content="(.*?)"' % name, page).split())
                          for name in ('title', 'description')]
                self.assertEqual(shared, [' '.join(text.split()) for text in
                                          (self.title(page), self.description(page))])
                self.assertTrue(all(shared))

    def schema(self, page):
        graphs = [json.loads(text)['@graph'] for text in
                  re.findall('<script type="application/ld\\+json">(.*?)</script>', page, re.DOTALL)]
        nodes = [node for graph in graphs for node in graph]
        found = [node for node in nodes if 'LearningResource' in node['@type']]
        self.assertEqual(len(found), 1)
        self.assertIn(found[0]['isPartOf']['@id'], [node.get('@id') for node in nodes])
        return found[0]

    def crumbs(self, schema):
        items = schema['breadcrumb']['itemListElement']
        self.assertEqual([item['position'] for item in items], list(range(1, len(items) + 1)))
        return [(item['name'], item['item']) for item in items]

    def test_schema_of_a_form(self):
        page = self.page('parler_voix-passive')
        schema = self.schema(page)
        canonical = self.part('<link rel="canonical" href="(.*?)"', page)
        self.assertEqual((schema['url'], schema['name'], schema['description']),
                         (canonical, self.title(page), self.description(page)))
        self.assertEqual(schema['teaches'], 'Спряжение глагола parler ' + self.passive)
        self.assertEqual((schema['about']['name'], schema['about']['inLanguage']), ('parler', 'fr'))
        self.assertEqual(self.crumbs(schema), [
            ('Главная', 'https://testserver/'),
            ('Спряжение французских глаголов', 'https://testserver/conjugaison/'),
            ('parler', 'https://testserver/conjugaison/parler/'),
            (self.passive, canonical)])

    def test_schema_of_a_base_page(self):
        crumbs = self.crumbs(self.schema(self.page('parler')))
        self.assertEqual(crumbs[2:], [('parler', 'https://testserver/conjugaison/parler/')])

    def test_schema_names_reflexive_verbs(self):
        make_verb('habiller', can_reflexive=True, with_reflexive=True)
        make_verb('évanouer', 'evanouer', reflexive_only=True, with_reflexive=True)
        make_verb('aller', can_be_pronoun=True)
        for name, about, crumbs in (
                ('s_habiller', "s'habiller", ['habiller', 'в возвратном залоге (voix pronominale)']),
                ('s_evanouer', "s'évanouer", ["s'évanouer"]),
                ('s-en_aller', "s'en aller", ['aller', 'в возвратном залоге (voix pronominale)'])):
            with self.subTest(name=name):
                schema = self.schema(self.page(name))
                self.assertEqual(schema['about']['name'], about)
                self.assertEqual([crumb[0] for crumb in self.crumbs(schema)[2:]], crumbs)

    def test_schema_text_cannot_close_the_script(self):
        title = 'A & B </script><b>'
        VerbSEO.objects.create(verb=self.verb, title=title, description='"Своё" описание')
        schema = self.schema(self.page('parler'))
        self.assertEqual((schema['name'], schema['description']), (title, '"Своё" описание'))

    def test_block_position(self):
        phone, sidebar = self.page('parler').split('class="conj-sidebar"')
        for page, before, after in ((phone, 'class="table mt-2"', 'class="feedback_mobile"'),
                                    (sidebar, 'class="dictionnaire"', 'class="novichkam"')):
            with self.subTest(after=after):
                self.assertEqual(page.count('class="other-forms"'), 1)
                self.assertTrue(0 < page.find(before) < page.find('class="other-forms"') < page.find(after))
        self.assertIn('other-forms-mobile', phone)

    def test_block_links(self):
        blocks = re.findall('<div class="other-forms">(.*?)</div>', self.page('parler_negation'), re.DOTALL)
        self.assertEqual(len(blocks), 2)
        for block in blocks:
            self.assertEqual(re.findall('href="(.*?)"', block), [
                '/conjugaison/parler/', '/conjugaison/parler_voix-passive/', '/conjugaison/parler_question/'])
            self.assertIn('>parler — пассивный залог</a>', block)

    def test_combination_links_to_all_single_forms(self):
        block = self.page('parler_question_negation').split('<div class="other-forms">')[1].split('</div>')[0]
        self.assertEqual(block.count('href='), 4)
