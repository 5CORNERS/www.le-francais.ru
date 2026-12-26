import json
import re

from django.template.loader import render_to_string
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from wagtail.core.models import Page, Site

from home.models import LessonPage
from le_francais_dictionary.models import Verb, VerbForm, VerbPacket, VerbPacketRelation

TRAINER = 'class="verbs-trainer"'
OLD_TRAINER = 'id="flashcard-app"'


@override_settings(
    STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage',
    VERBS_TRAINER_LEGACY=False,
)
class VerbsTrainerTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.root = Page.objects.filter(depth=1).first() or Page.add_root(title='Root', slug='root')
        if not Site.objects.filter(is_default_site=True).exists():
            Site.objects.create(hostname='localhost', root_page=cls.root, is_default_site=True)

    def make_relation(self, name, packet=None, order=1, translation='быть'):
        verb = Verb.objects.create(verb=name, translation=translation)
        VerbForm.objects.create(verb=verb, tense=0, order=1, form='je suis', form_to_show='je suis', translation='я есть')
        return VerbPacketRelation.objects.create(
            verb=verb, packet=packet or VerbPacket.objects.create(name=name), order=order, tense=0)

    def make_packet(self, lesson_number):
        name = 'lesson-{}'.format(lesson_number)
        lesson = Page.objects.get(pk=self.root.pk).add_child(
            instance=LessonPage(title=name, slug=name, lesson_number=lesson_number))
        return VerbPacket.objects.create(name=name, lesson=lesson)

    def open_app(self, *relations, **params):
        params['v'] = [relation.pk for relation in relations]
        response = self.client.get(reverse('dictionary:app_verbs'), params)
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def verbs_in(self, html):
        data = re.search(r'<script type="application/json" class="verbs-trainer-data">(.*?)</script>', html, re.S)
        return json.loads(data.group(1))['verbs']

    def lesson_tab(self):
        request = RequestFactory().get('/')
        request.session = {}
        return render_to_string('dictionary/verbs_tab.html', {
            'packet_id': 7, 'lesson_number': 12, 'default_show_negative': 'true',
            'default_translate_infinitives': 'true', 'participe': False,
        }, request=request)

    def test_selected_verbs_page_mounts_trainer(self):
        html = self.open_app(self.make_relation('ÊTRE'))
        self.assertIn(TRAINER, html)
        self.assertIn('verbs_trainer/verbs-trainer.js', html)
        self.assertIn('verbs_trainer/verbs-trainer.css', html)
        self.assertNotIn(OLD_TRAINER, html)
        self.assertNotIn('verbs.min.js', html)
        self.assertEqual([verb['verb'] for verb in self.verbs_in(html)], ['ÊTRE'])

    def test_inline_data_survives_special_characters(self):
        text = '`"</script>\\ & \u2028'
        html = self.open_app(self.make_relation('ÊTRE', translation=text))
        self.assertEqual(self.verbs_in(html)[0]['translation'], text)

    def test_iframe_page_mounts_trainer(self):
        html = self.open_app(self.make_relation('ÊTRE'), iframe='True')
        self.assertIn(TRAINER, html)
        self.assertIn('size_sender.js', html)

    def test_no_verbs_selected_still_renders(self):
        self.assertEqual(self.verbs_in(self.open_app()), [])

    def test_selected_verbs_follow_lesson_order(self):
        later, earlier = self.make_packet(9), self.make_packet(3)
        relations = [
            self.make_relation('QUATRE', later, order=2),
            self.make_relation('TROIS', later, order=1),
            self.make_relation('UN', earlier, order=1),
            self.make_relation('DEUX', earlier, order=1),
        ]
        verbs = self.verbs_in(self.open_app(*relations))
        self.assertEqual([verb['verb'] for verb in verbs], ['UN', 'DEUX', 'TROIS', 'QUATRE'])

    def test_lesson_tab_has_packet_and_lesson(self):
        html = self.lesson_tab()
        for text in (TRAINER, 'data-packet-id="7"', 'data-lesson-number="12"', 'data-allow-more="true"',
                     'data-my-verbs-url="{}"'.format(reverse('dictionary:my_verbs')), 'verbs_trainer/verbs-trainer.js'):
            self.assertIn(text, html)
        self.assertNotIn('verbs-trainer-data', html)
        self.assertNotIn(OLD_TRAINER, html)

    def test_announcements_are_found(self):
        sounds = json.loads(re.search(r"data-tense-sounds='([^']+)'", self.lesson_tab()).group(1))
        self.assertEqual(sorted(sounds), ['0', '1', '2', '3', '4'])

    @override_settings(VERBS_TRAINER_LEGACY=True)
    def test_legacy_switch(self):
        for html in (self.open_app(self.make_relation('ÊTRE')), self.lesson_tab()):
            self.assertIn(OLD_TRAINER, html)
            self.assertIn('verbs.min.js', html)
            self.assertNotIn(TRAINER, html)
