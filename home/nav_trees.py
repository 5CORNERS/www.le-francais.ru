# -*- coding: utf-8 -*-
import functools
import json

from django.db import DEFAULT_DB_ALIAS, connection, connections, transaction
from wagtail.core.models import Page, Site
from wagtail.core.signals import page_published, page_unpublished


class _SiteCacheHolder(object):
    def __init__(self, site_root_paths):
        self._wagtail_site_root_paths = site_root_paths


def _decode_menu_title(menu_title):
    if menu_title is None:
        return ''
    if not isinstance(menu_title, str):
        return menu_title.decode()
    return menu_title


def is_nav_root(page):
    from home.models import ArticlePage, LessonPage, PageWithSidebar

    if type(page) is Page:
        page = page.specific
    return bool(
        isinstance(page, (PageWithSidebar, LessonPage, ArticlePage))
        and page.is_nav_root
    )


def get_nav_root(page):
    from home.models import ArticlePage, LessonPage, PageWithSidebar

    if type(page) is not Page and is_nav_root(page):
        return page

    page_pk = getattr(page, 'pk', None)
    page_path = getattr(page, 'path', None)
    if page_pk and page_path:
        steplen = Page.steplen
        ancestor_paths = [
            page_path[:i]
            for i in range(steplen, len(page_path) + 1, steplen)
        ]
        ancestors = list(
            Page.objects.filter(path__in=ancestor_paths)
            .only(
                'id',
                'path',
                'depth',
                'title',
                'url_path',
                'show_in_menus',
                'live',
                'content_type_id',
            )
            .order_by('-depth')
        )
        if ancestors:
            ancestor_ids = [ancestor.id for ancestor in ancestors]
            nav_root_ids = set()
            for model_cls in (PageWithSidebar, LessonPage, ArticlePage):
                nav_root_ids.update(
                    model_cls.objects.filter(
                        page_ptr_id__in=ancestor_ids,
                        is_nav_root=True,
                    ).values_list('page_ptr_id', flat=True)
                )
            for ancestor in ancestors:
                if ancestor.id in nav_root_ids:
                    return ancestor
            return ancestors[-1]

    current_page = page
    while not is_nav_root(current_page):
        parent = current_page.get_parent()
        if parent is None:
            break
        current_page = parent.specific
    return current_page


class _NavSnapshot(object):
    def __init__(self):
        from home.models import ArticlePage, LessonPage, PageWithSidebar, PodcastPage

        self.pages = list(
            Page.objects.only(
                'id',
                'path',
                'depth',
                'title',
                'url_path',
                'show_in_menus',
                'live',
                'content_type_id',
            ).order_by('path')
        )
        self.page_by_id = {}
        self.children_by_id = {}
        self.display_text_by_id = {}
        self.is_selectable_by_id = {}
        self.is_nav_root_by_id = {}
        self.nav_root_id_by_page_id = {}
        self._skeleton_cache = {}
        self._url_cache = {}

        if not self.pages:
            self._site_cache = None
            return

        self._site_cache = _SiteCacheHolder(Site.get_site_root_paths())

        menu_title_by_id = {}
        is_nav_root_by_id = {}
        is_selectable_by_id = {}

        for model_cls in (PageWithSidebar, LessonPage, ArticlePage):
            for page_id, menu_title, nav_root, selectable in model_cls.objects.values_list(
                'page_ptr_id', 'menu_title', 'is_nav_root', 'is_selectable'
            ):
                menu_title_by_id[page_id] = menu_title
                is_nav_root_by_id[page_id] = bool(nav_root)
                is_selectable_by_id[page_id] = bool(selectable)

        for page_id, menu_title in PodcastPage.objects.values_list(
            'page_ptr_id', 'menu_title'
        ):
            menu_title_by_id[page_id] = menu_title
            is_nav_root_by_id[page_id] = False
            is_selectable_by_id[page_id] = True

        steplen = Page.steplen
        page_by_path = {}
        for page in self.pages:
            page_id = page.id
            self.page_by_id[page_id] = page
            self.children_by_id[page_id] = []
            page_by_path[page.path] = page

            if page_id in menu_title_by_id:
                decoded = _decode_menu_title(menu_title_by_id[page_id])
                self.display_text_by_id[page_id] = (
                    decoded if decoded != '' else str(page.title)
                )
                self.is_selectable_by_id[page_id] = is_selectable_by_id[page_id]
                self.is_nav_root_by_id[page_id] = is_nav_root_by_id[page_id]
            else:
                self.display_text_by_id[page_id] = str(page.title)
                self.is_selectable_by_id[page_id] = True
                self.is_nav_root_by_id[page_id] = False

            parent = None
            if page.depth > 1:
                parent = page_by_path.get(page.path[:-steplen])
            if parent is not None:
                self.children_by_id[parent.id].append(page)

            if self.is_nav_root_by_id[page_id]:
                self.nav_root_id_by_page_id[page_id] = page_id
            elif parent is not None:
                self.nav_root_id_by_page_id[page_id] = self.nav_root_id_by_page_id[parent.id]
            else:
                self.nav_root_id_by_page_id[page_id] = page_id

    def _get_url(self, page):
        page_id = page.id
        if page_id not in self._url_cache:
            self._url_cache[page_id] = page.get_url(request=self._site_cache)
        return self._url_cache[page_id]

    def _build_node_skeleton(self, page_id):
        if page_id in self._skeleton_cache:
            return self._skeleton_cache[page_id]
        page = self.page_by_id[page_id]
        children = tuple(
            self._build_node_skeleton(child.id)
            for child in self.children_by_id[page_id]
            if child.show_in_menus and child.live
        )
        node_tuple = (
            page_id,
            self.display_text_by_id[page_id],
            self._get_url(page),
            self.is_selectable_by_id[page_id],
            children,
        )
        self._skeleton_cache[page_id] = node_tuple
        return node_tuple

    def materialize_tree(self, root_id, current_page_id):
        root = self.page_by_id[root_id]
        root_tuple = self._build_node_skeleton(root_id)
        if root.show_in_menus:
            return [_materialize_node(root_tuple, current_page_id)]
        return [
            _materialize_node(child_tuple, current_page_id)
            for child_tuple in root_tuple[4]
        ]


def _materialize_node(node_tuple, current_page_id):
    node_id, text, href, is_selectable, children = node_tuple
    obj = {
        'text': text,
        'href': href,
        'state': {},
    }
    if not is_selectable:
        obj['selectable'] = False
    if node_id == current_page_id:
        obj['state'] = {'selected': True}
        obj['selectable'] = False
    if children:
        obj['nodes'] = [
            _materialize_node(child, current_page_id)
            for child in children
        ]
    return obj


def _load_nav_snapshot():
    return _NavSnapshot()


def get_nav_tree(root, current_page):
    snapshot = _load_nav_snapshot()
    if root.id in snapshot.page_by_id:
        return snapshot.materialize_tree(root.id, current_page.id)
    from home.utils import get_navigation_object_from_page

    if root.show_in_menus:
        return [get_navigation_object_from_page(root, current_page)]
    navigation_object = get_navigation_object_from_page(root, current_page)
    return navigation_object.get('nodes', [])


def build_nav_tree_for_page(page):
    snapshot = _load_nav_snapshot()
    if page.id not in snapshot.page_by_id:
        root = get_nav_root(page)
        return get_nav_tree(root, page)
    root_id = snapshot.nav_root_id_by_page_id[page.id]
    return snapshot.materialize_tree(root_id, page.id)


def _bulk_update_nav_trees(to_update, batch_size=200):
    if not to_update:
        return
    if connection.vendor == 'postgresql':
        with connection.cursor() as cursor:
            for start in range(0, len(to_update), batch_size):
                batch = to_update[start:start + batch_size]
                values_sql = ', '.join(['(%s, %s)'] * len(batch))
                params = []
                for obj in batch:
                    params.append(obj.id)
                    params.append(json.dumps(obj.tree))
                cursor.execute(
                    'UPDATE "home_wagtailpagenavtree" AS t '
                    'SET "tree" = v.tree::jsonb '
                    'FROM (VALUES ' + values_sql + ') AS v(id, tree) '
                    'WHERE t."id" = v.id',
                    params,
                )
    else:
        for obj in to_update:
            obj.save(update_fields=['tree'])


def rebuild_nav_trees():
    from home.models import WagtailPageNavTree

    snapshot = _load_nav_snapshot()
    if not snapshot.pages:
        return {'total': 0, 'created': 0, 'updated': 0, 'unchanged': 0}

    existing_by_page_id = {
        nav_tree.page_id: nav_tree
        for nav_tree in WagtailPageNavTree.objects.only('id', 'page_id', 'tree')
    }

    to_create = []
    to_update = []
    unchanged = 0

    for page in snapshot.pages:
        root_id = snapshot.nav_root_id_by_page_id[page.id]
        new_tree = snapshot.materialize_tree(root_id, page.id)
        existing = existing_by_page_id.get(page.id)
        if existing is None:
            to_create.append(WagtailPageNavTree(page_id=page.id, tree=new_tree))
        elif existing.tree != new_tree:
            existing.tree = new_tree
            to_update.append(existing)
        else:
            unchanged += 1

    if to_create or to_update:
        with transaction.atomic():
            if to_create:
                WagtailPageNavTree.objects.bulk_create(to_create, batch_size=200)
            if to_update:
                _bulk_update_nav_trees(to_update, batch_size=200)

    return {
        'total': len(snapshot.pages),
        'created': len(to_create),
        'updated': len(to_update),
        'unchanged': unchanged,
    }


def schedule_nav_trees_rebuild(using=DEFAULT_DB_ALIAS):
    conn = connections[using]
    if conn.in_atomic_block:
        for _, fn in conn.run_on_commit:
            if getattr(fn, '_is_nav_tree_rebuild', False):
                return

    def _run_rebuild():
        if not Page.objects.using(using).exists():
            return
        rebuild_nav_trees()

    _run_rebuild._is_nav_tree_rebuild = True
    transaction.on_commit(_run_rebuild, using=using)


def _on_page_changed(sender, **kwargs):
    schedule_nav_trees_rebuild()


def connect_nav_tree_signals():
    page_published.connect(
        _on_page_changed,
        dispatch_uid='home_nav_trees_page_published',
    )
    page_unpublished.connect(
        _on_page_changed,
        dispatch_uid='home_nav_trees_page_unpublished',
    )

    if not getattr(Page.move, '_nav_tree_wrapped', False):
        orig_move = Page.move

        @functools.wraps(orig_move)
        def _wrapped_move(self, target, pos=None):
            result = orig_move(self, target, pos=pos)
            schedule_nav_trees_rebuild()
            return result

        _wrapped_move._nav_tree_wrapped = True
        Page.move = _wrapped_move

    if not getattr(Page.delete, '_nav_tree_wrapped', False):
        orig_delete = Page.delete

        @functools.wraps(orig_delete)
        def _wrapped_delete(self, *args, **kwargs):
            result = orig_delete(self, *args, **kwargs)
            if type(self) is Page:
                schedule_nav_trees_rebuild()
            return result

        _wrapped_delete._nav_tree_wrapped = True
        Page.delete = _wrapped_delete
