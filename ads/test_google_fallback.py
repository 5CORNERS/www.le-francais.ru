import importlib
import os
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.middleware import SessionMiddleware
from django.contrib.staticfiles import finders
from django.template import Context, Template
from django.template.loader import get_template
from django.test import RequestFactory, TestCase

from ads.models import Creative, LineItem
from ads.views import get_creative_dict
from home.models import PageLayoutAdvertisementSnippet
from le_francais.context_processors import gpt_disabled

User = get_user_model()

ADFINITY_HTML = "<div class='adfinity_block_7120'></div>"
YANDEX_HTML = '<div id="yandex_rtb_R-A-1-1"></div>'

GOOGLE_ON = {'BLOCKED_COUNTRY_CODES': 'RU,BY', 'GPT_DISABLED': '0'}
GOOGLE_OFF = {'BLOCKED_COUNTRY_CODES': 'RU,BY', 'GPT_DISABLED': '1'}


def make_request(country_code, path='/', params=None, user=None):
    request = RequestFactory().get(path, params or {})
    request.user = user or AnonymousUser()
    SessionMiddleware().process_request(request)
    request.session.ip = '127.0.0.1'
    request.session['geoip'] = {
        'country_code': country_code, 'city': None, 'country_name': country_code,
    }
    request.session.save()
    return request


class NetworkCampaignSelectionTestCase(TestCase):
    def _add_network_campaign(self):
        line_item = LineItem.objects.create(
            name='Adfinity', priority=100, only_when_google_disabled=True,
        )
        Creative.objects.create(
            name='Adfinity-Content', line_item=line_item, html=ADFINITY_HTML, fluid=True, _height=400,
        )

    def _get(self, country_code, **extra):
        params = {
            'ad_unit_name': 'conjugations_sidebar_top',
            'sizes': ['336x280:false', '336x400:false'],
            'max_width': '455',
        }
        params.update(extra)
        return get_creative_dict(make_request(country_code, params=params))

    def test_network_campaign_is_left_out_when_google_ads_are_on(self):
        self._add_network_campaign()
        with patch.dict(os.environ, GOOGLE_ON):
            self.assertTrue(self._get('FR')['empty'])

    def test_network_campaign_is_served_in_blocked_country(self):
        self._add_network_campaign()
        with patch.dict(os.environ, GOOGLE_ON):
            self.assertIn('adfinity_block_7120', self._get('RU')['body_html'])

    def test_network_campaign_is_served_when_google_is_disabled_globally(self):
        self._add_network_campaign()
        with patch.dict(os.environ, GOOGLE_OFF):
            self.assertIn('adfinity_block_7120', self._get('FR')['body_html'])

    def test_network_campaign_follows_the_test_parameter(self):
        self._add_network_campaign()
        with patch.dict(os.environ, GOOGLE_ON):
            result = self._get('FR', test_gpt_disabled='1')
        self.assertIn('adfinity_block_7120', result['body_html'])

    def test_in_house_campaign_is_served_when_google_ads_are_on(self):
        self._add_network_campaign()
        in_house = LineItem.objects.create(name='Coffee', priority=1000)
        Creative.objects.create(
            name='coffee 336x280', line_item=in_house, image_click_through_url='https://example.com',
            _width=336, _height=280,
        )
        with patch.dict(os.environ, GOOGLE_ON):
            result = self._get('FR')
        self.assertFalse(result['empty'])
        self.assertNotIn('adfinity_block', result['body_html'])


class MarkNetworkCampaignsMigrationTestCase(TestCase):
    def _campaign(self, name, *htmls):
        line_item = LineItem.objects.create(name=name)
        for i, html in enumerate(htmls):
            Creative.objects.create(
                name='%s-%s' % (name, i), line_item=line_item, html=html, _width=300, _height=250,
            )
        return line_item

    def test_only_pure_network_campaigns_are_marked(self):
        self._campaign('Adfinity', ADFINITY_HTML, ADFINITY_HTML)
        self._campaign('Yandex', YANDEX_HTML)
        self._campaign('Coffee', None)
        self._campaign('Help', '<p>help</p>')
        self._campaign('Mixed', ADFINITY_HTML, None)
        self._campaign('Empty')

        migration = importlib.import_module('ads.migrations.0033_lineitem_only_when_google_disabled')
        migration.mark_network_line_items(apps, None)

        marked = LineItem.objects.filter(only_when_google_disabled=True).values_list('name', flat=True)
        self.assertEqual(set(marked), {'Adfinity', 'Yandex'})


class GoogleFallbackMarkupTestCase(TestCase):
    CONJUGATION_TAG = (
        "{% load conjugation_tags %}"
        "{% conjugation_advertisement_body 'conjugations_sidebar_top' "
        "google_unit='/1/conj_top' google_sizes='[336, 280]' %}"
    )
    PAGE_TAG = (
        "{% load site_tags %}"
        "{% page_advert_body 'sidebar' 'index_page' "
        "google_unit='/1/main_rsb' google_sizes='[[300, 250]]' %}"
    )

    def setUp(self):
        for code, page_type in (('conjugations_sidebar_top', 'conjugation_verb'), ('', 'index_page')):
            PageLayoutAdvertisementSnippet.objects.create(
                name='snippet %s' % page_type, code=code, page_type=page_type, placement='sidebar', live=True,
                body=[('html', '<div id="google-body"></div>')],
            )

    def _render(self, source, country_code, user=None):
        request = make_request(country_code, user=user)
        with patch.dict(os.environ, GOOGLE_ON):
            context = {'request': request, 'user': request.user}
            context.update(gpt_disabled(request))
            return Template(source).render(Context(context))

    def test_places_ask_our_ad_server_and_carry_the_google_unit(self):
        for source, unit in ((self.CONJUGATION_TAG, '/1/conj_top'), (self.PAGE_TAG, '/1/main_rsb')):
            html = self._render(source, 'FR')
            self.assertIn('includeAd(', html)
            self.assertIn('data-google-unit="%s"' % unit, html)
            self.assertIn('data-google-sizes="[', html)
            self.assertNotIn('google-body', html)

    def test_no_google_unit_in_blocked_country(self):
        for source in (self.CONJUGATION_TAG, self.PAGE_TAG):
            html = self._render(source, 'RU')
            self.assertIn('includeAd(', html)
            self.assertNotIn('data-google-unit', html)

    def test_paying_user_gets_no_google_unit_on_verb_page(self):
        user = User.objects.create_user(username='payer', email='payer@test.com', password='password')
        with patch.object(User, 'has_payed', return_value=True):
            html = self._render(self.CONJUGATION_TAG, 'FR', user=user)
        self.assertIn('includeAd(', html)
        self.assertNotIn('data-google-unit', html)

    def test_logged_in_user_who_has_not_paid_gets_google_unit(self):
        user = User.objects.create_user(username='reader', email='reader@test.com', password='password')
        with patch.object(User, 'has_payed', return_value=False):
            html = self._render(self.CONJUGATION_TAG, 'FR', user=user)
        self.assertIn('data-google-unit="/1/conj_top"', html)

    def test_places_without_google_unit_keep_the_google_body(self):
        html = self._render("{% load site_tags %}{% page_advert_body 'sidebar' 'index_page' %}", 'FR')
        self.assertIn('google-body', html)
        self.assertNotIn('includeAd(', html)

    def _render_middle_place(self, has_payed, country_code='FR'):
        PageLayoutAdvertisementSnippet.objects.create(
            name='snippet middle', code='conjugations_sidebar_middle', page_type='conjugation_verb',
            placement='sidebar', live=True, body=[('html', '<div id="google-body"></div>')],
        )
        user = User.objects.create_user(username='member', email='member@test.com', password='password')
        source = "{% load conjugation_tags %}{% conjugation_advertisement_body 'conjugations_sidebar_middle' %}"
        with patch.object(User, 'has_payed', return_value=has_payed):
            return self._render(source, country_code, user=user)

    def test_logged_in_user_who_has_not_paid_sees_ads_in_other_verb_places(self):
        self.assertIn('google-body', self._render_middle_place(has_payed=False))

    def test_logged_in_user_who_has_not_paid_gets_our_ads_in_blocked_country(self):
        self.assertIn('includeAd(', self._render_middle_place(has_payed=False, country_code='RU'))

    def test_paying_user_sees_no_ads_in_other_verb_places(self):
        html = self._render_middle_place(has_payed=True)
        self.assertNotIn('google-body', html)
        self.assertNotIn('includeAd(', html)


class PageSourcesTestCase(TestCase):
    def _source(self, template_name):
        with open(get_template(template_name).origin.name, encoding='utf-8') as f:
            return f.read()

    def test_home_page_does_not_request_the_sidebar_slots_early(self):
        source = self._source('home/index_page.html')
        self.assertNotIn("defineSlot('/22823653324/lf_fr_main_rsb_01'", source)
        self.assertNotIn('lf_fr_main_rsb_02', source)
        self.assertIn("google_unit='/22823653324/lf_fr_main_rsb_01'", source)

    def test_verb_page_does_not_request_the_top_slot_early(self):
        source = self._source('conjugation/table.html')
        self.assertNotIn('conjugation_advertisement_head "conjugations_sidebar_top"', source)
        self.assertIn("google_unit='/22823653324/conjugations_sidebar_top'", source)

    def test_minified_script_has_the_fallback(self):
        with open(finders.find('random.min.js'), encoding='utf-8') as f:
            self.assertIn('function showGoogleFallback(', f.read())
