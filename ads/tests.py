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
from django.apps import apps as django_apps
from django.db import connection
from ads.models import Placement
from ads.templatetags.ads import include_ad
from home.models import PageLayoutAdvertisementSnippet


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
        self.assertIn('height: 600px;', sidebar_head)
        self.assertNotIn('1px', sidebar_head)
        self.assertNotIn('Nonepx', sidebar_head)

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
            'sizes': ['300x600:false', '300x250:false'],
            'max_width': '300',
            'page_view_id': 'pv-sidebar-300',
        })
        res = get_creative_dict(request)
        self.assertFalse(res['empty'])
        self.assertIn('adfinity_block_19614', res['body_html'])
        self.assertIn('width: 300px;', res['head_html'])
        self.assertIn('height: 600px;', res['head_html'])

    def test_get_creative_dict_narrow_sidebar_240px_returns_empty(self):
        request = self._make_request({
            'ad_unit_name': 'lf_fr_conjindex_rsb_01',
            'placement': ['sidebar'],
            'sizes': ['300x600:false', '300x250:false'],
            'max_width': '240',
            'page_view_id': 'pv-sidebar-240',
        })
        res = get_creative_dict(request)
        self.assertTrue(res['empty'])

    def test_get_creative_dict_narrow_forum_260px_returns_empty(self):
        request = self._make_request({
            'ad_unit_name': 'lf_fr_topic_rsb_01',
            'placement': ['sidebar'],
            'sizes': ['250x250:false', '160x600:false'],
            'max_width': '260',
            'page_view_id': 'pv-forum-260',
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



