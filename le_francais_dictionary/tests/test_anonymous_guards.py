import json

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import TestCase, override_settings
from django.urls import reverse

from le_francais_dictionary import consts
from le_francais_dictionary.forms import VerbsManagementFilterForm
from le_francais_dictionary.models import (
    DictionaryError,
    Packet,
    UserStandalonePacket,
    UserWordData,
    Word,
)

User = get_user_model()


class GetPacketProgressStandaloneTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='dict_progress_user',
            email='dict_progress@example.com',
            password='password123',
        )
        self.url = reverse('dictionary:get_packet_progress', kwargs={'pk': 99999999})

    def test_anonymous_progress_99999999_returns_unauthenticated_json(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            json.loads(response.content),
            {
                'pk': 99999999,
                'name': 'Пользовательский пакет',
                'lessonNumber': None,
                'demo': True,
                'activated': None,
                'added': None,
                'wordsCount': 0,
                'isAuthenticated': False,
            },
        )

    def test_authenticated_progress_99999999_without_packet(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.content)
        self.assertEqual(data['pk'], 99999999)
        self.assertEqual(data['wordsCount'], 0)
        self.assertTrue(data['activated'])
        self.assertTrue(data['added'])
        self.assertTrue(data['isAuthenticated'])

    def test_authenticated_progress_99999999_with_words(self):
        packet = Packet.objects.create(name='Test Packet')
        w1 = Word.objects.create(word='bonjour', packet=packet)
        w2 = Word.objects.create(word='merci', packet=packet)
        UserStandalonePacket.objects.create(user=self.user, words=[w1.pk, w2.pk])

        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.content)
        self.assertEqual(data['pk'], 99999999)
        self.assertEqual(data['wordsCount'], 2)
        self.assertTrue(data['activated'])
        self.assertTrue(data['added'])
        self.assertTrue(data['isAuthenticated'])

    def test_authenticated_progress_99999999_with_none_words_and_no_lesson_1(self):
        UserStandalonePacket.objects.create(user=self.user, words=None)

        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.content)
        self.assertEqual(data['wordsCount'], 0)
        self.assertTrue(data['isAuthenticated'])

    def test_user_standalone_packet_to_dict_handles_anonymous_and_none_words(self):
        standalone = UserStandalonePacket(user=self.user, words=None)
        data = standalone.to_dict(user=AnonymousUser())
        self.assertIsNone(data['activated'])
        self.assertIsNone(data['added'])
        self.assertEqual(data['wordsCount'], 0)


class GetWordsStandaloneTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='dict_words_user',
            email='dict_words@example.com',
            password='password123',
        )
        self.url = reverse('dictionary:get_words', args=[99999999])

    def test_anonymous_get_words_99999999_returns_auth_error(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.content)
        self.assertEqual(data['words'], [])
        self.assertEqual(len(data['errors']), 1)
        self.assertEqual(data['errors'][0]['code'], consts.USER_IS_NOT_AUTHENTICATED_CODE)

    def test_authenticated_get_words_99999999_without_packet_returns_empty(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content), {'words': [], 'errors': []})

    def test_authenticated_get_words_99999999_with_words(self):
        packet = Packet.objects.create(name='Standalone Words Packet')
        word = Word.objects.create(word='salut', packet=packet)
        UserStandalonePacket.objects.create(user=self.user, words=[word.pk])

        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.content)
        self.assertEqual(data['errors'], [])
        self.assertEqual([w['pk'] for w in data['words']], [word.pk])


class SiblingAnonymousGuardsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='dict_sibling_user',
            email='dict_sibling@example.com',
            password='password123',
        )

    def test_anonymous_get_filters_returns_404(self):
        response = self.client.post(
            reverse('dictionary:get_filters'),
            data=json.dumps({'filterKey': 'main'}),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 404)

    def test_anonymous_save_filters_returns_401(self):
        response = self.client.post(
            reverse('dictionary:save_filters'),
            data=json.dumps({'filterKey': 'main', 'filters': {'a': 1}}),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 401)

    def test_authenticated_save_and_get_filters_roundtrip(self):
        self.client.force_login(self.user)
        payload = {'beforeLoad': {'x': 1}}
        save_response = self.client.post(
            reverse('dictionary:save_filters'),
            data=json.dumps({'filterKey': 'main', 'filters': payload}),
            content_type='application/json',
        )
        self.assertEqual(save_response.status_code, 200)

        get_response = self.client.post(
            reverse('dictionary:get_filters'),
            data=json.dumps({'filterKey': 'main'}),
            content_type='application/json',
        )
        self.assertEqual(get_response.status_code, 200)
        self.assertEqual(json.loads(get_response.content), payload)

    def test_anonymous_update_words_returns_auth_error(self):
        response = self.client.post(
            reverse('dictionary:update_words'),
            data=json.dumps({
                'words': [{'pk': 1, 'grade': 1, 'mistakes': 0, 'delay': 100}],
            }),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.content)
        self.assertEqual(data['words'], [])
        self.assertEqual(len(data['errors']), 1)
        self.assertEqual(data['errors'][0]['code'], consts.USER_IS_NOT_AUTHENTICATED_CODE)
        self.assertEqual(UserWordData.objects.count(), 0)
        self.assertEqual(DictionaryError.objects.count(), 0)

    def test_get_update_words_returns_400(self):
        response = self.client.get(reverse('dictionary:update_words'))
        self.assertEqual(response.status_code, 400)

    def test_anonymous_clear_all_redirects_to_login(self):
        response = self.client.get(reverse('dictionary:clear_all'))
        self.assertEqual(response.status_code, 302)

    def test_anonymous_manage_verbs_post_redirects_to_login_and_form_is_safe(self):
        response = self.client.post(reverse('dictionary:my_verbs'))
        self.assertEqual(response.status_code, 302)
        form = VerbsManagementFilterForm(AnonymousUser())
        self.assertIsNotNone(form)

    @override_settings(STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
    def test_anonymous_app_reviews_page_renders_200(self):
        from wagtail.core.models import Page, Site

        root_page = Page.objects.first() or Page.add_root(title='Root', slug='root')
        Site.objects.update_or_create(
            is_default_site=True,
            defaults={
                'hostname': 'testserver',
                'port': 80,
                'root_page': root_page,
            },
        )
        response = self.client.get(reverse('dictionary:app_repeat'))
        self.assertEqual(response.status_code, 200)
