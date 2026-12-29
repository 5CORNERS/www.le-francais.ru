# -*- coding: utf-8 -*-
import json

from django.core.management import call_command
from django.db import connection
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from wagtail.core.models import Page, Site

from home.models import (
    ArticlePage,
    IndexPage,
    LessonPage,
    PageWithSidebar,
    PodcastPage,
    WagtailPageNavTree,
    is_nav_root,
)


def _collect_texts(nodes):
    result = []
    for item in nodes:
        result.append(item['text'])
        if 'nodes' in item:
            result.extend(_collect_texts(item['nodes']))
    return result


class NavTreeBuilderTests(TestCase):
    def setUp(self):
        Page.objects.all().delete()
        Site.objects.all().delete()
        self.wagtail_root = Page.add_root(title='Root', slug='root')
        self.site_home = self.wagtail_root.add_child(
            instance=IndexPage(
                title='Home',
                slug='home',
                show_in_menus=True,
                is_selectable=False,
                live=True,
            )
        )
        Site.objects.create(
            hostname='www.le-francais.online',
            root_page=self.site_home,
            is_default_site=True,
        )

    def test_article_page_is_nav_root_recognized_in_models_and_builder(self):
        article_section = self.site_home.add_child(
            instance=ArticlePage(
                title='Article Section',
                slug='article-section',
                menu_title='Article Section Menu',
                show_in_menus=True,
                is_nav_root=True,
                is_selectable=True,
                live=True,
            )
        )
        child_article = article_section.add_child(
            instance=ArticlePage(
                title='Child Article',
                slug='child-article',
                menu_title='Child Article Menu',
                show_in_menus=True,
                is_nav_root=False,
                is_selectable=True,
                live=True,
            )
        )

        self.assertTrue(is_nav_root(article_section))
        self.assertEqual(child_article.get_nav_root().id, article_section.id)

    def test_bulk_builder_matches_legacy_tree_structure_for_all_page_types(self):
        section_a = self.site_home.add_child(
            instance=PageWithSidebar(
                title='Section A Title',
                slug='section-a',
                menu_title='Sec A',
                show_in_menus=True,
                is_nav_root=True,
                is_selectable=False,
                live=True,
            )
        )
        lesson_1 = section_a.add_child(
            instance=LessonPage(
                title='Lesson 1 Title',
                slug='lesson-1',
                menu_title='L1',
                show_in_menus=True,
                is_nav_root=False,
                is_selectable=True,
                live=True,
            )
        )
        podcast = lesson_1.add_child(
            instance=PodcastPage(
                title='Nested Podcast Title',
                slug='nested-podcast',
                menu_title='',
                show_in_menus=True,
                live=True,
            )
        )
        section_a.add_child(
            instance=LessonPage(
                title='Hidden Lesson',
                slug='hidden-lesson',
                menu_title='Hidden',
                show_in_menus=False,
                is_nav_root=False,
                live=True,
            )
        )
        section_a.add_child(
            instance=LessonPage(
                title='Draft Lesson',
                slug='draft-lesson',
                menu_title='Draft',
                show_in_menus=True,
                is_nav_root=False,
                live=False,
            )
        )
        section_b = self.site_home.add_child(
            instance=ArticlePage(
                title='Section B Hidden Root',
                slug='section-b',
                menu_title='Sec B',
                show_in_menus=False,
                is_nav_root=True,
                is_selectable=True,
                live=True,
            )
        )
        article_1 = section_b.add_child(
            instance=ArticlePage(
                title='Article 1 Title',
                slug='article-1',
                menu_title='Art 1',
                show_in_menus=True,
                is_nav_root=False,
                is_selectable=True,
                live=True,
            )
        )
        orphan_top = self.site_home.add_child(
            instance=PageWithSidebar(
                title='Orphan Top Page',
                slug='orphan-top',
                menu_title='Orphan Top',
                show_in_menus=True,
                is_nav_root=False,
                is_selectable=True,
                live=True,
            )
        )

        call_command('build_nav_trees', verbosity=0)

        trees = {
            nt.page_id: nt.tree
            for nt in WagtailPageNavTree.objects.all()
        }
        self.assertEqual(len(trees), Page.objects.count())

        # Section A (is_selectable=False, selected) excludes hidden & draft children
        self.assertEqual(
            trees[section_a.id],
            [{
                'text': 'Sec A',
                'href': '/section-a/',
                'state': {'selected': True},
                'selectable': False,
                'nodes': [{
                    'text': 'L1',
                    'href': '/section-a/lesson-1/',
                    'state': {},
                    'nodes': [{
                        'text': 'Nested Podcast Title',
                        'href': '/section-a/lesson-1/nested-podcast/',
                        'state': {},
                    }],
                }],
            }],
        )

        # Lesson 1 selected inside Section A
        self.assertEqual(
            trees[lesson_1.id],
            [{
                'text': 'Sec A',
                'href': '/section-a/',
                'state': {},
                'selectable': False,
                'nodes': [{
                    'text': 'L1',
                    'href': '/section-a/lesson-1/',
                    'state': {'selected': True},
                    'selectable': False,
                    'nodes': [{
                        'text': 'Nested Podcast Title',
                        'href': '/section-a/lesson-1/nested-podcast/',
                        'state': {},
                    }],
                }],
            }],
        )

        # Nested podcast falls back to title when menu_title == ''
        self.assertEqual(
            trees[podcast.id][0]['nodes'][0]['nodes'][0],
            {
                'text': 'Nested Podcast Title',
                'href': '/section-a/lesson-1/nested-podcast/',
                'state': {'selected': True},
                'selectable': False,
            },
        )

        # Section B (ArticlePage, is_nav_root=True, show_in_menus=False) lifts children to top level
        self.assertEqual(
            trees[section_b.id],
            [{
                'text': 'Art 1',
                'href': '/section-b/article-1/',
                'state': {},
            }],
        )
        self.assertEqual(
            trees[article_1.id],
            [{
                'text': 'Art 1',
                'href': '/section-b/article-1/',
                'state': {'selected': True},
                'selectable': False,
            }],
        )

        # Orphan top page falls back to Root (show_in_menus=False -> Home at top level)
        self.assertEqual(trees[orphan_top.id][0]['text'], 'Home')
        orphan_nodes = trees[orphan_top.id][0]['nodes']
        self.assertEqual(
            orphan_nodes[-1],
            {
                'text': 'Orphan Top',
                'href': '/orphan-top/',
                'state': {'selected': True},
                'selectable': False,
            },
        )

    def test_build_nav_trees_uses_constant_bounded_queries_and_skips_unchanged_rows(self):
        for s_idx in range(2):
            section = self.site_home.add_child(
                instance=PageWithSidebar(
                    title='Section {}'.format(s_idx),
                    slug='section-{}'.format(s_idx),
                    menu_title='Sec {}'.format(s_idx),
                    show_in_menus=True,
                    is_nav_root=True,
                    is_selectable=True,
                    live=True,
                )
            )
            for l_idx in range(3):
                section.add_child(
                    instance=LessonPage(
                        title='Lesson {}-{}'.format(s_idx, l_idx),
                        slug='lesson-{}-{}'.format(s_idx, l_idx),
                        menu_title='L{}-{}'.format(s_idx, l_idx),
                        show_in_menus=True,
                        is_nav_root=False,
                        is_selectable=True,
                        live=True,
                    )
                )

        with CaptureQueriesContext(connection) as first_ctx:
            call_command('build_nav_trees', verbosity=0)
        self.assertLessEqual(
            len(first_ctx),
            15,
            msg='Expected <= 15 queries on initial rebuild, got {}'.format(len(first_ctx)),
        )

        with CaptureQueriesContext(connection) as second_ctx:
            call_command('build_nav_trees', verbosity=0)
        self.assertLessEqual(
            len(second_ctx),
            12,
            msg='Expected <= 12 queries on no-op rebuild, got {}'.format(len(second_ctx)),
        )
        write_queries = [
            q['sql']
            for q in second_ctx
            if q['sql'].lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE'))
        ]
        self.assertEqual(
            write_queries,
            [],
            msg='Expected 0 write queries when unchanged, got: {}'.format(write_queries),
        )

    def test_api_nav_ignores_mismatched_root_id_when_caching(self):
        section_a = self.site_home.add_child(
            instance=PageWithSidebar(
                title='Section A',
                slug='sec-a',
                menu_title='Section A Menu',
                show_in_menus=True,
                is_nav_root=True,
                is_selectable=True,
                live=True,
            )
        )
        child_a = section_a.add_child(
            instance=LessonPage(
                title='Child A',
                slug='child-a',
                menu_title='Child A Menu',
                show_in_menus=True,
                is_nav_root=False,
                is_selectable=True,
                live=True,
            )
        )
        section_b = self.site_home.add_child(
            instance=PageWithSidebar(
                title='Section B',
                slug='sec-b',
                menu_title='Section B Menu',
                show_in_menus=True,
                is_nav_root=True,
                is_selectable=True,
                live=True,
            )
        )

        with override_settings(
            STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage'
        ):
            client = Client()
            resp = client.get(
                '/api/nav/?rootId={}&pageId={}'.format(section_b.id, child_a.id),
                HTTP_HOST='www.le-francais.online',
            )
            self.assertEqual(resp.status_code, 200)
            data = json.loads(resp.content.decode('utf-8'))
            texts = _collect_texts(data)
            self.assertIn('Section A Menu', texts)
            self.assertIn('Child A Menu', texts)
            self.assertNotIn('Section B Menu', texts)

            cached = WagtailPageNavTree.objects.get(page=child_a).tree
            self.assertEqual(cached, data)


class NavTreeAutoRefreshTransactionTests(TransactionTestCase):
    def setUp(self):
        Page.objects.all().delete()
        Site.objects.all().delete()
        self.wagtail_root = Page.add_root(title='Root', slug='root')
        self.site_home = self.wagtail_root.add_child(
            instance=IndexPage(
                title='Home',
                slug='home',
                show_in_menus=True,
                live=True,
            )
        )
        Site.objects.create(
            hostname='www.le-francais.online',
            root_page=self.site_home,
            is_default_site=True,
        )
        self.section = self.site_home.add_child(
            instance=PageWithSidebar(
                title='Lessons',
                slug='lessons',
                menu_title='Lessons Menu',
                show_in_menus=True,
                is_nav_root=True,
                live=True,
            )
        )
        self.lesson_1 = self.section.add_child(
            instance=LessonPage(
                title='Lesson 1',
                slug='lesson-1',
                menu_title='Lesson One',
                show_in_menus=True,
                live=True,
            )
        )
        call_command('build_nav_trees', verbosity=0)

    def test_wagtail_publish_unpublish_move_and_delete_auto_refresh_nav_trees(self):
        # 1. Publishing a new child adds it to sibling nav tree
        lesson_2 = self.section.add_child(
            instance=LessonPage(
                title='Lesson 2',
                slug='lesson-2',
                menu_title='Lesson Two',
                show_in_menus=True,
                live=False,
            )
        )
        lesson_2.save_revision().publish()
        sibling_tree = WagtailPageNavTree.objects.get(page=self.lesson_1).tree
        self.assertEqual(
            [n['text'] for n in sibling_tree[0]['nodes']],
            ['Lesson One', 'Lesson Two'],
        )

        # 2. Editing menu_title and publishing updates sibling nav tree
        lesson_2 = LessonPage.objects.get(id=lesson_2.id)
        lesson_2.menu_title = 'Lesson Two Renamed'
        lesson_2.save_revision().publish()
        sibling_tree = WagtailPageNavTree.objects.get(page=self.lesson_1).tree
        self.assertEqual(
            [n['text'] for n in sibling_tree[0]['nodes']],
            ['Lesson One', 'Lesson Two Renamed'],
        )

        # 3. Reordering via Page.move updates sibling order
        lesson_2 = LessonPage.objects.get(id=lesson_2.id)
        lesson_1 = LessonPage.objects.get(id=self.lesson_1.id)
        lesson_2.move(lesson_1, pos='left')
        sibling_tree = WagtailPageNavTree.objects.get(page=self.lesson_1).tree
        self.assertEqual(
            [n['text'] for n in sibling_tree[0]['nodes']],
            ['Lesson Two Renamed', 'Lesson One'],
        )

        # 4. Unpublishing removes page from sibling nav tree
        lesson_2 = LessonPage.objects.get(id=lesson_2.id)
        lesson_2.unpublish()
        sibling_tree = WagtailPageNavTree.objects.get(page=self.lesson_1).tree
        self.assertEqual(
            [n['text'] for n in sibling_tree[0]['nodes']],
            ['Lesson One'],
        )

        # 5. Re-publish then delete removes page from sibling nav tree
        lesson_2 = LessonPage.objects.get(id=lesson_2.id)
        lesson_2.save_revision().publish()
        sibling_tree = WagtailPageNavTree.objects.get(page=self.lesson_1).tree
        self.assertEqual(len(sibling_tree[0]['nodes']), 2)

        lesson_2 = LessonPage.objects.get(id=lesson_2.id)
        lesson_2.delete()
        sibling_tree = WagtailPageNavTree.objects.get(page=self.lesson_1).tree
        self.assertEqual(
            [n['text'] for n in sibling_tree[0]['nodes']],
            ['Lesson One'],
        )
