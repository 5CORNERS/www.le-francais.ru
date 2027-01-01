from django.test import TestCase, override_settings
from wagtail.core.models import Page, Site

from conjugation.models import ReflexiveVerb, Template, Verb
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
