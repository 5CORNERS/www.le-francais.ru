from django.test import TestCase, RequestFactory
from django.contrib.auth import get_user_model
from django.utils import timezone
from django.contrib.sessions.middleware import SessionMiddleware
from ads.models import LineItem, Creative, Log
from ads.views import AdCounterRedirectView, get_creative_dict

User = get_user_model()

class LiveIncrementDecoupleTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='testuser', email='test@test.com', password='password')
        self.line_item = LineItem.objects.create(name='Test Line Item', priority=10)
        self.creative = Creative.objects.create(
            name='Test Creative',
            line_item=self.line_item,
            image_click_through_url='https://example.com',
            _width=300,
            _height=250
        )
        self.factory = RequestFactory()

    def test_live_view_does_not_increment_fields(self):
        # Initial views count
        initial_li_views = self.line_item.views
        initial_cr_views = self.creative.views

        # Simulate AJAX creative request
        request = self.factory.get('/ads/get-html/', {'ad_unit_name': 'test_unit'})
        request.user = self.user
        # Setup sessions
        middleware = SessionMiddleware()
        middleware.process_request(request)
        request.session.ip = '127.0.0.1'
        request.session['geoip'] = {'country_code': 'FR', 'city': 'Paris', 'country_name': 'France'}
        request.session.save()

        # Call the view logic
        res = get_creative_dict(request)

        # Verify a Log was created
        self.assertEqual(Log.objects.filter(creative=self.creative).count(), 1)

        # Reload models
        self.line_item.refresh_from_db()
        self.creative.refresh_from_db()

        # Verify that model views fields DID NOT change
        self.assertEqual(self.line_item.views, initial_li_views)
        self.assertEqual(self.creative.views, initial_cr_views)


from datetime import timedelta
from django.core.management import call_command

class CullLogsCommandTestCase(TestCase):
    def setUp(self):
        self.line_item = LineItem.objects.create(name='Cull Test Line Item', priority=1, views=10, clicks=5)
        self.creative = Creative.objects.create(
            name='Cull Test Creative',
            line_item=self.line_item,
            views=8,
            clicks=4,
            _width=300,
            _height=250
        )
        
        # Create logs using manual datetime manipulation (bypass auto_now_add via update where necessary, or just creating them normally)
        now = timezone.now()
        
        # Log 1: older than 10 days, clicked = True
        log1 = Log.objects.create(
            line_item=self.line_item,
            creative=self.creative,
            ip='127.0.0.1',
            clicked=True
        )
        Log.objects.filter(pk=log1.pk).update(datetime=now - timedelta(days=15))

        # Log 2: older than 10 days, clicked = False
        log2 = Log.objects.create(
            line_item=self.line_item,
            creative=self.creative,
            ip='127.0.0.1',
            clicked=False
        )
        Log.objects.filter(pk=log2.pk).update(datetime=now - timedelta(days=12))

        # Log 3: newer than 10 days (should NOT be culled), clicked = False
        log3 = Log.objects.create(
            line_item=self.line_item,
            creative=self.creative,
            ip='127.0.0.1',
            clicked=False
        )
        Log.objects.filter(pk=log3.pk).update(datetime=now - timedelta(days=5))

    def test_cull_logs_command(self):
        # Cull logs older than 10 days
        call_command('cull_logs', 10)

        # Reload models
        self.line_item.refresh_from_db()
        self.creative.refresh_from_db()

        # Expecting 2 culled logs: 2 views, 1 click added to model fields
        self.assertEqual(self.line_item.views, 12)  # 10 + 2
        self.assertEqual(self.line_item.clicks, 6)  # 5 + 1
        self.assertEqual(self.creative.views, 10)  # 8 + 2
        self.assertEqual(self.creative.clicks, 5)  # 4 + 1

        # Only 1 log (the newer one) should remain in the database
        self.assertEqual(Log.objects.count(), 1)

    def test_cull_logs_command_with_line_item_filter(self):
        # Create an unrelated line item with some logs older than 10 days
        unrelated_line_item = LineItem.objects.create(name='Unrelated Line Item', priority=1, views=20, clicks=2)
        unrelated_creative = Creative.objects.create(
            name='Unrelated Creative',
            line_item=unrelated_line_item,
            views=20,
            clicks=2,
            _width=300,
            _height=250
        )
        
        now = timezone.now()
        log_unrelated = Log.objects.create(
            line_item=unrelated_line_item,
            creative=unrelated_creative,
            ip='127.0.0.1',
            clicked=False
        )
        Log.objects.filter(pk=log_unrelated.pk).update(datetime=now - timedelta(days=15))

        # Run command with --line-item filter for self.line_item only
        call_command('cull_logs', 10, line_item='Cull Test Line Item')

        # Reload models
        self.line_item.refresh_from_db()
        self.creative.refresh_from_db()
        unrelated_line_item.refresh_from_db()
        unrelated_creative.refresh_from_db()

        # self.line_item's old logs should be culled (adds 2 views and 1 click)
        self.assertEqual(self.line_item.views, 12)  # 10 + 2
        
        # unrelated_line_item's logs should NOT be culled (and its views/clicks should remain unchanged)
        self.assertEqual(unrelated_line_item.views, 20)
        
        # Log counts: only the unrelated log (older) and the newer log should remain (total 2)
        self.assertEqual(Log.objects.count(), 2)


from ads.admin import LineItemAdmin, CreativeAdmin
from django.contrib.admin.sites import AdminSite

class AdminCombinedFieldsTestCase(TestCase):
    def setUp(self):
        self.site = AdminSite()
        self.line_item = LineItem.objects.create(name='Admin Test Line Item', views=100, clicks=10)
        self.creative = Creative.objects.create(
            name='Admin Test Creative',
            line_item=self.line_item,
            views=50,
            clicks=5,
            _width=300,
            _height=250
        )
        
        # Create active logs
        Log.objects.create(line_item=self.line_item, creative=self.creative, ip='127.0.0.1', clicked=True)
        Log.objects.create(line_item=self.line_item, creative=self.creative, ip='127.0.0.1', clicked=False)

    def test_admin_combined_fields(self):
        li_admin = LineItemAdmin(LineItem, self.site)
        cr_admin = CreativeAdmin(Creative, self.site)

        # LineItem combined counts:
        # Stored: views=100, clicks=10
        # Active logs: 2 views, 1 click
        self.assertEqual(li_admin.combined_views(self.line_item), 102)
        self.assertEqual(li_admin.combined_clicks(self.line_item), 11)

        # Creative combined counts:
        # Stored: views=50, clicks=5
        # Active logs: 2 views, 1 click
        self.assertEqual(cr_admin.combined_views(self.creative), 52)
        self.assertEqual(cr_admin.combined_clicks(self.creative), 6)


import importlib
import json
import re
from django.apps import apps as django_apps
from django.db import connection
from ads.models import Placement
from ads.templatetags.ads import include_ad
from home.models import Mapping, PageLayoutAdvertisementSnippet


class AdfinityBlockSizingAndTargetingTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='adfinity_tester', email='adfinity@test.com', password='password'
        )
        self.factory = RequestFactory()
        self.placements = {}
        for code in [
            'ecoles-review',
            'prononciation',
            'fluid_first_tab',
            'sidebar',
            'in_house_sidebar',
            'conjugations',
            'conjugations_sidebar',
            'conjugations_sidebar_top',
            'conjugations_sidebar_bottom',
            'conjugations_mobile',
            'conjugations_mobile_top',
            'conjugations_mobile_bottom',
        ]:
            self.placements[code], _ = Placement.objects.get_or_create(
                code=code, defaults={'name': code}
            )

        self.content_li = LineItem.objects.create(
            name='Adfinity', priority=100, placements_inverted=True
        )
        self.content_li.placements.set([
            self.placements['ecoles-review'],
            self.placements['prononciation'],
            self.placements['fluid_first_tab'],
            self.placements['sidebar'],
            self.placements['in_house_sidebar'],
            self.placements['conjugations_sidebar_bottom'],
        ])
        self.content_creative = Creative.objects.create(
            name='Adfinity-Content',
            line_item=self.content_li,
            html="<div class='adfinity_block_7120'></div>",
            fluid=True,
            _width=None,
            _height=400,
        )

        self.sidebar_li = LineItem.objects.create(
            name='Adfinity Sidebar', priority=100, placements_inverted=False
        )
        self.sidebar_li.placements.set([
            self.placements['sidebar'],
            self.placements['in_house_sidebar'],
            self.placements['conjugations_sidebar_bottom'],
        ])
        self.sidebar_creative = Creative.objects.create(
            name='Adfinity-Sidebar',
            line_item=self.sidebar_li,
            html='<div class="adfinity_block_19614"></div>',
            fluid=False,
            _width=300,
            _height=600,
            priority=300,
        )
        self.sidebar_creative_250 = Creative.objects.create(
            name='Adfinity-Sidebar-250x250',
            line_item=self.sidebar_li,
            html='<div class="adfinity_block_19614"></div>',
            fluid=False,
            _width=250,
            _height=250,
            priority=250,
        )
        self.sidebar_creative_240 = Creative.objects.create(
            name='Adfinity-Sidebar-240x400',
            line_item=self.sidebar_li,
            html='<div class="adfinity_block_19614"></div>',
            fluid=False,
            _width=240,
            _height=400,
            priority=240,
        )
        self.sidebar_creative_160 = Creative.objects.create(
            name='Adfinity-Sidebar-160x600',
            line_item=self.sidebar_li,
            html='<div class="adfinity_block_19614"></div>',
            fluid=False,
            _width=160,
            _height=600,
            priority=160,
        )

    def _make_request(self, params):
        request = self.factory.get('/ads/get-html/', params)
        request.user = self.user
        middleware = SessionMiddleware()
        middleware.process_request(request)
        request.session.ip = '127.0.0.1'
        request.session['geoip'] = {'country_code': 'RU', 'city': 'Moscow', 'country_name': 'Russia'}
        request.session.save()
        return request

    def test_html_creative_dimensions_persist_and_height_does_not_write(self):
        self.sidebar_creative.refresh_from_db()
        self.assertEqual(self.sidebar_creative._width, 300)
        self.assertEqual(self.sidebar_creative._height, 600)
        self.assertEqual(self.sidebar_creative.width, 300)
        self.assertEqual(self.sidebar_creative.height, 600)

        self.content_creative.refresh_from_db()
        self.assertIsNone(self.content_creative._width)
        self.assertEqual(self.content_creative._height, 400)
        self.assertEqual(self.content_creative.height, 400)

        unsized_html = Creative.objects.create(
            name='Unsized HTML',
            line_item=self.content_li,
            html='<div>raw</div>',
            fluid=True,
            _width=None,
            _height=None,
        )
        with self.assertNumQueries(0):
            self.assertIsNone(unsized_html.height)

    def test_serve_head_css_output_for_fixed_unsized_and_fluid_creatives(self):
        request = self._make_request({})

        sidebar_head = self.sidebar_creative.serve_head(
            request, [{'width': 300, 'height': 600, 'fluid': False}]
        )
        self.assertIn('width: 300px;', sidebar_head)
        self.assertIn('max-width: 100%;', sidebar_head)
        self.assertIn('overflow-x: hidden;', sidebar_head)
        self.assertIn('min-height: 600px;', sidebar_head)
        self.assertIsNone(re.search(r'(?<!min-)height:\s*600px;', sidebar_head))
        self.assertNotIn('1px', sidebar_head)
        self.assertNotIn('Nonepx', sidebar_head)

        image_creative = Creative.objects.create(
            name='Fixed Image Banner',
            line_item=self.sidebar_li,
            image_click_through_url='https://example.com',
            fluid=False,
            _width=336,
            _height=280,
        )
        image_head = image_creative.serve_head(
            request, [{'width': 336, 'height': 280, 'fluid': False}]
        )
        self.assertIn('width: 336px;', image_head)
        self.assertRegex(image_head, r'(?<!min-)height:\s*280px;')
        self.assertNotIn('min-height: 280px;', image_head)

        unsized_non_fluid = Creative.objects.create(
            name='Unsized Non-Fluid HTML',
            line_item=self.sidebar_li,
            html='<div>unsized</div>',
            fluid=False,
            _width=None,
            _height=None,
        )
        unsized_head = unsized_non_fluid.serve_head(request, [])
        self.assertNotIn('width: 1px;', unsized_head)
        self.assertNotIn('Nonepx', unsized_head)

        content_head = self.content_creative.serve_head(
            request,
            [
                {'width': 336, 'height': 280, 'fluid': False},
                {'width': 336, 'height': 400, 'fluid': False},
            ],
        )
        self.assertIn('width: 100%;', content_head)
        self.assertIn('max-width: 336px;', content_head)
        self.assertIn('min-height: 400px;', content_head)
        self.assertNotIn('max-height: 280px;', content_head)

        fluid_only_head = self.content_creative.serve_head(
            request, [{'width': 100, 'height': None, 'fluid': True}]
        )
        self.assertIn('width: 100%;', fluid_only_head)
        self.assertIn('min-height: 400px;', fluid_only_head)

    def test_include_ad_serializes_list_placements_as_valid_json(self):
        ctx = include_ad(
            'conjugations_sidebar_top',
            ['conjugations', 'conjugations_sidebar', 'conjugations_sidebar_top'],
            sizes_str='[]',
        )
        self.assertEqual(
            ctx['ad_unit_placement_codes'],
            '["conjugations", "conjugations_sidebar", "conjugations_sidebar_top"]',
        )
        self.assertEqual(
            json.loads(ctx['ad_unit_placement_codes']),
            ['conjugations', 'conjugations_sidebar', 'conjugations_sidebar_top'],
        )

    def test_get_creative_dict_standard_sidebar_exact_300px(self):
        request = self._make_request({
            'ad_unit_name': 'lf_fr_article_rsb_01',
            'placement': ['sidebar'],
            'sizes': ['300x600:false', '300x250:false', '250x250:false', '240x400:false', '160x600:false'],
            'max_width': '300',
            'page_view_id': 'pv-sidebar-300',
        })
        res = get_creative_dict(request)
        self.assertFalse(res['empty'])
        self.assertIn('adfinity_block_19614', res['body_html'])
        self.assertIn('width: 300px;', res['head_html'])
        self.assertIn('min-height: 600px;', res['head_html'])

    def test_get_creative_dict_narrow_forum_260px_selects_250x250(self):
        request = self._make_request({
            'ad_unit_name': 'lf_fr_topic_rsb_01',
            'placement': ['sidebar'],
            'sizes': ['250x250:false', '240x400:false', '160x600:false'],
            'max_width': '260',
            'page_view_id': 'pv-forum-260',
        })
        res = get_creative_dict(request)
        self.assertFalse(res['empty'])
        self.assertIn('adfinity_block_19614', res['body_html'])
        self.assertIn('width: 250px;', res['head_html'])
        self.assertIn('min-height: 250px;', res['head_html'])

    def test_get_creative_dict_narrow_sidebar_240px_selects_240x400(self):
        request = self._make_request({
            'ad_unit_name': 'lf_fr_conjindex_rsb_01',
            'placement': ['sidebar'],
            'sizes': ['300x600:false', '300x250:false', '250x250:false', '240x400:false', '160x600:false'],
            'max_width': '240',
            'page_view_id': 'pv-sidebar-240',
        })
        res = get_creative_dict(request)
        self.assertFalse(res['empty'])
        self.assertIn('adfinity_block_19614', res['body_html'])
        self.assertIn('width: 240px;', res['head_html'])
        self.assertIn('min-height: 400px;', res['head_html'])

    def test_get_creative_dict_narrow_forum_205px_selects_160x600(self):
        request = self._make_request({
            'ad_unit_name': 'lf_fr_topic_rsb_01',
            'placement': ['sidebar'],
            'sizes': ['240x400:false', '160x600:false', '120x600:false'],
            'max_width': '205',
            'page_view_id': 'pv-forum-205',
        })
        res = get_creative_dict(request)
        self.assertFalse(res['empty'])
        self.assertIn('adfinity_block_19614', res['body_html'])
        self.assertIn('width: 160px;', res['head_html'])
        self.assertIn('min-height: 600px;', res['head_html'])

    def test_get_creative_dict_too_narrow_sidebar_140px_returns_empty(self):
        request = self._make_request({
            'ad_unit_name': 'lf_fr_topic_rsb_01',
            'placement': ['sidebar'],
            'sizes': ['240x400:false', '160x600:false', '120x600:false'],
            'max_width': '140',
            'page_view_id': 'pv-forum-140',
        })
        res = get_creative_dict(request)
        self.assertTrue(res['empty'])

    def test_get_creative_dict_wide_only_slot_at_240px_returns_empty(self):
        request = self._make_request({
            'ad_unit_name': 'lf_fr_conjindex_rsb_01',
            'placement': ['sidebar'],
            'sizes': ['300x600:false', '300x250:false'],
            'max_width': '240',
            'page_view_id': 'pv-wide-only-240',
        })
        res = get_creative_dict(request)
        self.assertTrue(res['empty'])

    def test_get_creative_dict_conjugations_sidebar_top_backfill_and_coffee(self):
        request = self._make_request({
            'ad_unit_name': 'conjugations_sidebar_top',
            'placement': ['conjugations', 'conjugations_sidebar', 'conjugations_sidebar_top'],
            'sizes': ['336x280:false', '336x400:false'],
            'max_width': '455',
            'page_view_id': 'pv-conj-top-1',
        })
        res = get_creative_dict(request)
        self.assertFalse(res['empty'])
        self.assertIn('adfinity_block_7120', res['body_html'])
        self.assertNotIn('adfinity_block_19614', res['body_html'])
        self.assertIn('min-height: 400px;', res['head_html'])
        self.assertNotIn('max-height: 280px;', res['head_html'])

        # With an uncapped high-priority 336x280 coffee banner, it matches; once capped, 7120 fills
        coffee_li = LineItem.objects.create(
            name='Coffee',
            priority=100000,
            placements_inverted=True,
            capping_day=1,
            capping_week=10,
            capping_month=20,
        )
        Creative.objects.create(
            name='banner cafe 336x280',
            line_item=coffee_li,
            image_click_through_url='https://example.com',
            _width=336,
            _height=280,
            fluid=False,
        )
        self.content_li.disable = True
        self.content_li.save()
        req_coffee = self._make_request({
            'ad_unit_name': 'conjugations_sidebar_top',
            'placement': ['conjugations', 'conjugations_sidebar', 'conjugations_sidebar_top'],
            'sizes': ['336x280:false', '336x400:false'],
            'max_width': '455',
            'page_view_id': 'pv-conj-top-2',
        })
        res_coffee = get_creative_dict(req_coffee)
        self.assertFalse(res_coffee['empty'])
        self.assertIn('width: 336px;', res_coffee['head_html'])
        self.assertIn('height: 280px;', res_coffee['head_html'])

        # Re-enable 7120 and reuse same session (coffee now capped for the day)
        self.content_li.disable = False
        self.content_li.save()
        req_after_cap = self.factory.get('/ads/get-html/', {
            'ad_unit_name': 'conjugations_sidebar_top',
            'placement': ['conjugations', 'conjugations_sidebar', 'conjugations_sidebar_top'],
            'sizes': ['336x280:false', '336x400:false'],
            'max_width': '455',
            'page_view_id': 'pv-conj-top-3',
        })
        req_after_cap.user = self.user
        req_after_cap.session = req_coffee.session
        res_after_cap = get_creative_dict(req_after_cap)
        self.assertFalse(res_after_cap['empty'])
        self.assertIn('adfinity_block_7120', res_after_cap['body_html'])

    def test_get_creative_dict_conjugations_sidebar_bottom_selects_19614(self):
        request = self._make_request({
            'ad_unit_name': 'conjugations_table_sidebar_bot',
            'placement': ['conjugations', 'conjugations_sidebar', 'conjugations_sidebar_bottom'],
            'sizes': ['300x600:false'],
            'max_width': '455',
            'page_view_id': 'pv-conj-bot',
        })
        res = get_creative_dict(request)
        self.assertFalse(res['empty'])
        self.assertIn('adfinity_block_19614', res['body_html'])

    def test_get_creative_dict_conjugations_mobile_top_rejects_adfinity(self):
        request = self._make_request({
            'ad_unit_name': 'conjugations_mobile_top',
            'placement': ['conjugations', 'conjugations_mobile', 'conjugations_mobile_top'],
            'sizes': ['320x100:false'],
            'max_width': '345',
            'page_view_id': 'pv-mob-top',
        })
        res = get_creative_dict(request)
        self.assertTrue(res['empty'])

    def test_get_creative_dict_conjugations_mobile_bottom_selects_7120(self):
        request = self._make_request({
            'ad_unit_name': 'conjugations_mobile_bottom',
            'placement': ['conjugations', 'conjugations_mobile', 'conjugations_mobile_bottom'],
            'max_width': '330',
            'page_view_id': 'pv-mob-bot',
        })
        res = get_creative_dict(request)
        self.assertFalse(res['empty'])
        self.assertIn('adfinity_block_7120', res['body_html'])
        self.assertNotIn('adfinity_block_19614', res['body_html'])

    def test_get_creative_dict_unplaced_slot_excludes_placement_restricted_sidebar(self):
        self.content_li.disable = True
        self.content_li.save()
        request = self._make_request({
            'ad_unit_name': 'unplaced_slot',
            'max_width': '360',
            'page_view_id': 'pv-unplaced',
        })
        res = get_creative_dict(request)
        self.assertTrue(res['empty'])

        self.content_li.disable = False
        self.content_li.save()
        res_with_content = get_creative_dict(request)
        self.assertFalse(res_with_content['empty'])
        self.assertIn('adfinity_block_7120', res_with_content['body_html'])


class AdfinityMigration0031TestCase(TestCase):
    def test_migration_0031_forward_and_reverse(self):
        mig = importlib.import_module('ads.migrations.0031_fix_adfinity_sidebar_and_content_blocks')

        p_ecoles, _ = Placement.objects.get_or_create(
            code='ecoles-review', defaults={'name': 'Ecoles'}
        )
        Placement.objects.get_or_create(code='sidebar', defaults={'name': 'Sidebars'})
        Placement.objects.get_or_create(
            code='conjugations_sidebar_bottom',
            defaults={'name': 'Conjugations Sidebar/Table Bottom'},
        )
        adfinity_li = LineItem.objects.create(
            name='Adfinity',
            priority=100,
            placements_inverted=True,
            do_not_display_to_donating_users_days_ago=30,
        )
        adfinity_li.placements.set([p_ecoles])

        c_content = Creative.objects.create(
            name='Adfinity-Content',
            line_item=adfinity_li,
            html="<div class='adfinity_block_7120'></div>",
            fluid=True,
        )
        c_sb_1 = Creative.objects.create(
            name='Adfinity-Sidebar',
            line_item=adfinity_li,
            html='<div class="adfinity_block_19614"></div>',
            fluid=False,
        )
        c_sb_2 = Creative.objects.create(
            name='Adfinity-Sidebar',
            line_item=adfinity_li,
            html='<div class="adfinity_block_19614"></div>',
            fluid=False,
        )

        snip_conj_idx = PageLayoutAdvertisementSnippet.objects.create(
            name='Conjugation Index Sightbar',
            code='lf_fr_conjindex_rsb_01',
            page_type='none',
            placement='none',
        )
        snip_conj_top = PageLayoutAdvertisementSnippet.objects.create(
            name='Conjugations Sidebar Top Update',
            code='conjugations_sidebar_top',
            page_type='conjugation_verb',
            placement='sidebar',
        )
        snip_conj_bot = PageLayoutAdvertisementSnippet.objects.create(
            name='Conjugations Table/Sidebar Bottom',
            code='conjugations_table_sidebar_bot',
            page_type='conjugation_verb',
            placement='none',
        )

        with connection.schema_editor() as schema_editor:
            mig.forwards_func(django_apps, schema_editor)

        adfinity_li.refresh_from_db()
        content_placement_codes = set(adfinity_li.placements.values_list('code', flat=True))
        self.assertTrue({'ecoles-review', 'sidebar', 'in_house_sidebar', 'conjugations_sidebar_bottom'}.issubset(content_placement_codes))

        c_content.refresh_from_db()
        self.assertTrue(c_content.fluid)
        self.assertIsNone(c_content._width)
        self.assertEqual(c_content._height, 400)

        sidebar_li = LineItem.objects.get(name='Adfinity Sidebar')
        self.assertFalse(sidebar_li.placements_inverted)
        self.assertEqual(sidebar_li.priority, 100)
        self.assertEqual(
            set(sidebar_li.placements.values_list('code', flat=True)),
            {'sidebar', 'in_house_sidebar', 'conjugations_sidebar_bottom'},
        )

        c_sb_1.refresh_from_db()
        c_sb_2.refresh_from_db()
        self.assertEqual(c_sb_1.line_item_id, sidebar_li.id)
        self.assertEqual(c_sb_1._width, 300)
        self.assertEqual(c_sb_1._height, 600)
        self.assertFalse(c_sb_1.fluid)
        self.assertFalse(c_sb_1.disable)
        self.assertEqual(c_sb_2.line_item_id, sidebar_li.id)
        self.assertTrue(c_sb_2.disable)

        self.assertIn('sidebar', list(snip_conj_idx.placements.values_list('code', flat=True)))

        snip_conj_top.refresh_from_db()
        self.assertEqual(
            snip_conj_top.sizes_json,
            [
                [['c', ['336', '0']], [[336, 280, False], [336, 400, False]]],
                [['c', ['0', '0']], []],
            ],
        )

        snip_conj_bot.refresh_from_db()
        self.assertEqual(
            snip_conj_bot.sizes_json,
            [
                [['c', ['300', '0']], [[300, 600, False]]],
                [['c', ['0', '0']], []],
            ],
        )

        with connection.schema_editor() as schema_editor:
            mig.reverse_func(django_apps, schema_editor)

        self.assertFalse(LineItem.objects.filter(name='Adfinity Sidebar').exists())
        c_sb_1.refresh_from_db()
        c_sb_2.refresh_from_db()
        c_content.refresh_from_db()
        self.assertEqual(c_sb_1.line_item_id, adfinity_li.id)
        self.assertIsNone(c_sb_1._width)
        self.assertIsNone(c_sb_1._height)
        self.assertFalse(c_sb_1.disable)
        self.assertEqual(c_sb_2.line_item_id, adfinity_li.id)
        self.assertFalse(c_sb_2.disable)
        self.assertIsNone(c_content._height)
        self.assertEqual(
            set(adfinity_li.placements.values_list('code', flat=True)),
            {'ecoles-review'},
        )
        self.assertNotIn('sidebar', list(snip_conj_idx.placements.values_list('code', flat=True)))
        snip_conj_top.refresh_from_db()
        self.assertEqual(
            snip_conj_top.sizes_json,
            [[['c', ['336', '0']], [[336, 280, False]]]],
        )
        snip_conj_bot.refresh_from_db()
        self.assertEqual(
            snip_conj_bot.sizes_json,
            [[['c', ['300', '0']], [[300, 600, False]]]],
        )


class AdfinityMigration0032TestCase(TestCase):
    def test_migration_0032_forward_and_reverse(self):
        mig = importlib.import_module('ads.migrations.0032_enable_narrow_adfinity_sidebar_tiers')

        sidebar_li, _ = LineItem.objects.get_or_create(
            name='Adfinity Sidebar',
            defaults={'priority': 100, 'placements_inverted': False},
        )
        c_sb_1 = Creative.objects.create(
            name='Adfinity-Sidebar',
            line_item=sidebar_li,
            html='<div class="adfinity_block_19614"></div>',
            fluid=False,
            _width=300,
            _height=600,
            disable=False,
            priority=0,
        )
        c_sb_2 = Creative.objects.create(
            name='Adfinity-Sidebar',
            line_item=sidebar_li,
            html='<div class="adfinity_block_19614"></div>',
            fluid=False,
            _width=300,
            _height=600,
            disable=True,
            priority=0,
        )

        forum_mapping, _ = Mapping.objects.get_or_create(
            name='forumSidebar',
            defaults={'script': ''},
        )
        page_mapping, _ = Mapping.objects.get_or_create(
            name='pageSidebar',
            defaults={'script': ''},
        )
        conj_idx_snippet, _ = PageLayoutAdvertisementSnippet.objects.get_or_create(
            code='lf_fr_conjindex_rsb_01',
            defaults={
                'name': 'Conjugation Index Sightbar',
                'page_type': 'none',
                'placement': 'none',
            },
        )

        with connection.schema_editor() as schema_editor:
            mig.forwards_func(django_apps, schema_editor)

        creatives = list(
            Creative.objects.filter(line_item=sidebar_li, html__icontains='adfinity_block_19614').order_by('id')
        )
        self.assertEqual(len(creatives), 4)
        self.assertTrue(all(not c.disable and not c.fluid for c in creatives))
        self.assertEqual(
            {(c._width, c._height, c.priority) for c in creatives},
            {
                (300, 600, 300),
                (250, 250, 250),
                (240, 400, 240),
                (160, 600, 160),
            },
        )
        c_sb_1.refresh_from_db()
        c_sb_2.refresh_from_db()
        self.assertEqual((c_sb_1._width, c_sb_1._height, c_sb_1.priority, c_sb_1.disable), (300, 600, 300, False))
        self.assertEqual((c_sb_2._width, c_sb_2._height, c_sb_2.priority, c_sb_2.disable), (250, 250, 250, False))

        forum_mapping.refresh_from_db()
        self.assertEqual(
            forum_mapping.sizes_json,
            [
                [['v', ['1365', '0']], [[300, 600, False], [336, 280, False], [300, 250, False], [250, 250, False], [240, 400, False], [160, 600, False], [120, 600, False]]],
                [['v', ['1218', '0']], [[300, 600, False], [300, 250, False], [250, 250, False], [240, 400, False], [160, 600, False], [120, 600, False]]],
                [['v', ['1024', '0']], [[250, 250, False], [240, 400, False], [160, 600, False], [120, 600, False]]],
                [['v', ['768', '0']], [[240, 400, False], [160, 600, False], [120, 600, False]]],
                [['v', ['0', '0']], []],
            ],
        )

        page_mapping.refresh_from_db()
        self.assertEqual(
            page_mapping.sizes_json,
            [
                [['v', ['1344', '0']], [[300, 600, False], [336, 280, False], [300, 250, False], [250, 250, False], [240, 400, False], [160, 600, False], [120, 600, False]]],
                [['v', ['1200', '0']], [[300, 600, False], [300, 250, False], [250, 250, False], [240, 400, False], [160, 600, False], [120, 600, False]]],
                [['v', ['0', '0']], []],
            ],
        )

        conj_idx_snippet.refresh_from_db()
        self.assertEqual(
            conj_idx_snippet.sizes_json,
            [
                [['v', ['768', '0']], [[300, 600, False], [300, 250, False], [250, 250, False], [240, 400, False], [160, 600, False]]],
                [['v', ['0', '0']], []],
            ],
        )

        with connection.schema_editor() as schema_editor:
            mig.reverse_func(django_apps, schema_editor)

        creatives_after_reverse = list(
            Creative.objects.filter(line_item=sidebar_li, html__icontains='adfinity_block_19614').order_by('id')
        )
        self.assertEqual([c.id for c in creatives_after_reverse], [c_sb_1.id, c_sb_2.id])
        c_sb_1.refresh_from_db()
        c_sb_2.refresh_from_db()
        self.assertEqual((c_sb_1._width, c_sb_1._height, c_sb_1.priority, c_sb_1.disable), (300, 600, 0, False))
        self.assertEqual((c_sb_2._width, c_sb_2._height, c_sb_2.priority, c_sb_2.disable), (300, 600, 0, True))

        forum_mapping.refresh_from_db()
        self.assertEqual(
            forum_mapping.sizes_json,
            [
                [['v', ['1365', '0']], [[300, 600, False], [336, 280, False], [300, 250, False], [250, 250, False], [160, 600, False], [120, 600, False]]],
                [['v', ['1218', '0']], [[300, 600, False], [300, 250, False], [250, 250, False], [160, 600, False], [120, 600, False]]],
                [['v', ['1024', '0']], [[250, 250, False], [160, 600, False], [120, 600, False]]],
                [['v', ['0', '0']], []],
            ],
        )

        page_mapping.refresh_from_db()
        self.assertEqual(
            page_mapping.sizes_json,
            [
                [['v', ['1344', '0']], [[300, 600, False], [336, 280, False], [300, 250, False], [250, 250, False], [160, 600, False], [120, 600, False]]],
                [['v', ['1200', '0']], [[300, 600, False], [300, 250, False], [250, 250, False], [160, 600, False], [120, 600, False]]],
                [['v', ['0', '0']], []],
            ],
        )

        conj_idx_snippet.refresh_from_db()
        self.assertEqual(
            conj_idx_snippet.sizes_json,
            [
                [['v', ['0', '0']], [[300, 250, False], [300, 600, False]]],
            ],
        )


from django.conf import settings
from django.http import HttpResponse
from le_francais.middleware import CustomSessionMiddleware


class CappingAndLabelRuleTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='cap_label_tester', email='caplabel@test.com', password='password'
        )
        self.factory = RequestFactory()
        self.middleware = CustomSessionMiddleware()
        self.cookies_li = LineItem.objects.create(
            name='CookiesTest',
            priority=1000,
            capping_day=4,
            capping_week=7,
            capping_month=15,
            labels=['cookies'],
            placements_inverted=True,
        )
        self.cookies_creative = Creative.objects.create(
            name='cookie-336x280',
            line_item=self.cookies_li,
            image_click_through_url='https://example.com',
            _width=336,
            _height=280,
            fluid=False,
        )

    def test_check_cappings_weekly_uses_in_week_not_in_month(self):
        now = timezone.now()
        # 7 views from 10-20 days ago: in_day=0, in_week=0, in_month=7 (< 15) -> should be allowed
        old_month_times = [now - timedelta(days=10 + i) for i in range(7)]
        self.assertTrue(self.cookies_li.check_cappings(old_month_times))

        # 7 views within the last 5 days (3 today, 4 earlier in week): in_day=3 (<4), in_week=7 (>=7) -> capped
        recent_week_times = (
            [now - timedelta(hours=i + 1) for i in range(3)]
            + [now - timedelta(days=2 + (i % 4), hours=i) for i in range(4)]
        )
        self.assertFalse(self.cookies_li.check_cappings(recent_week_times))

        # 15 views spread across 30 days (<4 today, <7 this week, 15 in month) -> capped
        month_times = (
            [now - timedelta(days=2 + i) for i in range(3)]
            + [now - timedelta(days=10 + i) for i in range(12)]
        )
        self.assertFalse(self.cookies_li.check_cappings(month_times))

    def test_check_cappings_partial_fields_enforced(self):
        now = timezone.now()
        day_only_li = LineItem.objects.create(
            name='DayOnlyCap',
            capping_day=4,
            capping_week=None,
            capping_month=None,
        )
        today_times = [now - timedelta(minutes=10 * (i + 1)) for i in range(4)]
        self.assertFalse(day_only_li.check_cappings(today_times))

        no_caps_li = LineItem.objects.create(
            name='NoCaps',
            capping_day=None,
            capping_week=None,
            capping_month=None,
        )
        many_times = [now - timedelta(minutes=i + 1) for i in range(20)]
        self.assertTrue(no_caps_li.check_cappings(many_times))

    def _make_custom_session_request(self, params, session_key=None):
        request = self.factory.get('/YWR2ZXJ0aXNlbWVudA/get-html/', params)
        request.user = self.user
        request.META['REMOTE_ADDR'] = '127.0.0.1'
        if session_key:
            request.COOKIES[settings.SESSION_COOKIE_NAME] = session_key
        self.middleware.process_request(request)
        if 'geoip' not in request.session:
            request.session['geoip'] = {'country_code': 'RU', 'city': 'Moscow', 'country_name': 'Russia'}
        return request

    def test_stale_concurrent_session_save_does_not_erase_ads_labels_or_cappings(self):
        # Step 1: initial page load creates a persisted session
        init_req = self._make_custom_session_request({})
        self.middleware.process_response(init_req, HttpResponse('ok'))
        session_key = init_req.session.session_key
        self.assertTrue(session_key)

        # Step 2: two concurrent requests load the SAME session before either finishes
        req_ad = self._make_custom_session_request(
            {
                'ad_unit_name': 'lf_fr_lsa2_rsb_01',
                'sizes': ['336x280:false'],
                'max_width': '360',
                'page_view_id': 'pv-race-1',
            },
            session_key=session_key,
        )
        req_slow_nav = self._make_custom_session_request({}, session_key=session_key)

        # Step 3: ad slot 1 finishes and saves 'cookies' label + capping timestamp
        res1 = get_creative_dict(req_ad)
        self.assertFalse(res1['empty'])
        self.assertEqual(res1.get('labels'), ['cookies'])
        self.middleware.process_response(req_ad, HttpResponse('ad1'))

        # Step 4: slow concurrent /api/nav/ request finishes later with stale session snapshot
        self.middleware.process_response(req_slow_nav, HttpResponse('nav'))

        # Step 5: ad slot 2 on the SAME page_view_id must NOT receive Cookies again,
        # and Cookies capping count must still be persisted in session
        req_ad_slot2 = self._make_custom_session_request(
            {
                'ad_unit_name': 'lf_fr_lsa2_rsb_inh',
                'sizes': ['336x280:false'],
                'max_width': '360',
                'page_view_id': 'pv-race-1',
            },
            session_key=session_key,
        )
        res2 = get_creative_dict(req_ad_slot2)
        self.assertTrue(res2['empty'])
        self.assertIn('CookiesTest', req_ad_slot2.session.get('ads_cappings', {}))
        self.assertEqual(len(req_ad_slot2.session['ads_cappings']['CookiesTest']['times']), 1)

    def test_exclude_labels_query_param_and_response_labels(self):
        req1 = self._make_custom_session_request(
            {
                'ad_unit_name': 'lf_fr_lsa2_rsb_01',
                'sizes': ['336x280:false'],
                'max_width': '360',
                'page_view_id': 'pv-excl-1',
            }
        )
        res1 = get_creative_dict(req1)
        self.assertFalse(res1['empty'])
        self.assertEqual(res1.get('labels'), ['cookies'])

        # Fresh session (e.g., cookies blocked) passing exclude_labels=['cookies'] must exclude Cookies
        req2 = self._make_custom_session_request(
            {
                'ad_unit_name': 'lf_fr_lsa2_rsb_inh',
                'sizes': ['336x280:false'],
                'max_width': '360',
                'page_view_id': 'pv-excl-2',
                'exclude_labels': ['cookies'],
            }
        )
        res2 = get_creative_dict(req2)
        self.assertTrue(res2['empty'])

    def test_bounded_fit_for_image_creatives(self):
        self.cookies_li.disable = True
        self.cookies_li.save()

        # 1. 283x600 image creative fills a 300x600-only slot (94.3% x 100% >= 80%)
        img_li = LineItem.objects.create(
            name='BoundedFitImage',
            priority=100,
            placements_inverted=True,
        )
        Creative.objects.create(
            name='cookie-300x600',
            line_item=img_li,
            image_click_through_url='https://example.com',
            _width=283,
            _height=600,
            fluid=False,
        )
        req_283 = self._make_custom_session_request(
            {
                'ad_unit_name': 'lf_fr_lsa2_rsb_01',
                'sizes': ['300x600:false'],
                'max_width': '300',
                'page_view_id': 'pv-fit-283',
            }
        )
        res_283 = get_creative_dict(req_283)
        self.assertFalse(res_283['empty'])
        self.assertIn('width: 283px;', res_283['head_html'])
        self.assertIn('height: 600px;', res_283['head_html'])

        img_li.disable = True
        img_li.save()

        # 2. 320x50 strip image creative is rejected from 336x280, 728x90, 468x60, 320x100
        strip_li = LineItem.objects.create(
            name='StripImage',
            priority=100,
            placements_inverted=True,
        )
        Creative.objects.create(
            name='strip-320x50',
            line_item=strip_li,
            image_click_through_url='https://example.com',
            _width=320,
            _height=50,
            fluid=False,
        )
        req_strip_reject = self._make_custom_session_request(
            {
                'ad_unit_name': 'lf_fr_content_01',
                'sizes': ['336x280:false', '728x90:false', '468x60:false', '320x100:false'],
                'max_width': '750',
                'page_view_id': 'pv-fit-strip-reject',
            }
        )
        res_strip_reject = get_creative_dict(req_strip_reject)
        self.assertTrue(res_strip_reject['empty'])

        req_strip_match = self._make_custom_session_request(
            {
                'ad_unit_name': 'lf_fr_mobile_01',
                'sizes': ['320x50:false'],
                'max_width': '360',
                'page_view_id': 'pv-fit-strip-match',
            }
        )
        res_strip_match = get_creative_dict(req_strip_match)
        self.assertFalse(res_strip_match['empty'])

        strip_li.disable = True
        strip_li.save()

        # 3. 300x250 image creative is rejected from a 300x600-only slot (height 41.7% < 80%)
        rect_li = LineItem.objects.create(
            name='RectImage',
            priority=100,
            placements_inverted=True,
        )
        Creative.objects.create(
            name='rect-300x250',
            line_item=rect_li,
            image_click_through_url='https://example.com',
            _width=300,
            _height=250,
            fluid=False,
        )
        req_rect = self._make_custom_session_request(
            {
                'ad_unit_name': 'lf_fr_lsa2_rsb_01',
                'sizes': ['300x600:false'],
                'max_width': '360',
                'page_view_id': 'pv-fit-rect',
            }
        )
        res_rect = get_creative_dict(req_rect)
        self.assertTrue(res_rect['empty'])

        rect_li.disable = True
        rect_li.save()

        # 4. Non-image HTML creative (283x600, fluid=False) does NOT use bounded fit
        html_li = LineItem.objects.create(
            name='HtmlNonFluid',
            priority=100,
            placements_inverted=True,
        )
        Creative.objects.create(
            name='html-283x600',
            line_item=html_li,
            html='<div>non-image</div>',
            _width=283,
            _height=600,
            fluid=False,
        )
        req_html = self._make_custom_session_request(
            {
                'ad_unit_name': 'lf_fr_lsa2_rsb_01',
                'sizes': ['300x600:false'],
                'max_width': '360',
                'page_view_id': 'pv-fit-html',
            }
        )
        res_html = get_creative_dict(req_html)
        self.assertTrue(res_html['empty'])




