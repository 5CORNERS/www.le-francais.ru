# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import json

from django.db import migrations


CONJ_SIDEBAR_TOP_MAPPING_NEW = [
    {
        'type': 'mapping_sizes',
        'value': {
            'type': 'c',
            'window_or_container_size': '336x0',
            'sizes': [
                {'width': 336, 'width_percents': False, 'height': 280},
                {'width': 336, 'width_percents': False, 'height': 400},
            ],
        },
        'id': '4520fc80-b866-4b6f-bdf6-f4313f1a39d9',
    },
    {
        'type': 'mapping_sizes',
        'value': {
            'type': 'c',
            'window_or_container_size': '0x0',
            'sizes': [],
        },
        'id': '9f8e7d6c-5b4a-4321-8765-1029384756ab',
    },
]

CONJ_SIDEBAR_TOP_MAPPING_OLD = [
    {
        'type': 'mapping_sizes',
        'value': {
            'type': 'c',
            'window_or_container_size': '336x0',
            'sizes': [
                {'width': 336, 'width_percents': False, 'height': 280},
            ],
        },
        'id': '4520fc80-b866-4b6f-bdf6-f4313f1a39d9',
    },
]

CONJ_SIDEBAR_BOT_MAPPING_NEW = [
    {
        'type': 'mapping_sizes',
        'value': {
            'type': 'c',
            'window_or_container_size': '300x0',
            'sizes': [
                {'width': 300, 'width_percents': False, 'height': 600},
            ],
        },
        'id': 'c44a5c79-2a71-4896-98ed-e954f5213293',
    },
    {
        'type': 'mapping_sizes',
        'value': {
            'type': 'c',
            'window_or_container_size': '0x0',
            'sizes': [],
        },
        'id': '1a2b3c4d-5e6f-4789-abcd-ef0123456789',
    },
]

CONJ_SIDEBAR_BOT_MAPPING_OLD = [
    {
        'type': 'mapping_sizes',
        'value': {
            'type': 'c',
            'window_or_container_size': '300x0',
            'sizes': [
                {'width': 300, 'width_percents': False, 'height': 600},
            ],
        },
        'id': 'c44a5c79-2a71-4896-98ed-e954f5213293',
    },
]


def forwards_func(apps, schema_editor):
    Placement = apps.get_model('ads', 'Placement')
    LineItem = apps.get_model('ads', 'LineItem')
    Creative = apps.get_model('ads', 'Creative')
    PageLayoutAdvertisementSnippet = apps.get_model('home', 'PageLayoutAdvertisementSnippet')

    p_sidebar, _ = Placement.objects.get_or_create(
        code='sidebar', defaults={'name': 'Sidebars'}
    )
    p_in_house_sidebar, _ = Placement.objects.get_or_create(
        code='in_house_sidebar', defaults={'name': 'In-House Sidebar'}
    )
    p_conj_bot, _ = Placement.objects.get_or_create(
        code='conjugations_sidebar_bottom',
        defaults={'name': 'Conjugations Sidebar/Table Bottom'},
    )
    sidebar_placements = [p_sidebar, p_in_house_sidebar, p_conj_bot]

    adfinity_li = LineItem.objects.filter(name='Adfinity').first()
    if adfinity_li is not None:
        adfinity_li.placements.add(*sidebar_placements)

    Creative.objects.filter(html__icontains='adfinity_block_7120').update(
        fluid=True,
        _width=None,
        _height=400,
    )

    sidebar_creatives = list(
        Creative.objects.filter(html__icontains='adfinity_block_19614').order_by('id')
    )
    if adfinity_li is not None or sidebar_creatives:
        defaults = {
            'priority': adfinity_li.priority if adfinity_li is not None else 100,
            'placements_inverted': False,
            'disable': False,
            'do_not_display_to_donating_users': (
                adfinity_li.do_not_display_to_donating_users if adfinity_li is not None else False
            ),
            'do_not_display_to_donating_users_days_ago': (
                adfinity_li.do_not_display_to_donating_users_days_ago
                if adfinity_li is not None
                else None
            ),
            'do_not_display_to_paying_users': (
                adfinity_li.do_not_display_to_paying_users if adfinity_li is not None else False
            ),
            'display_to_paying_users': (
                adfinity_li.display_to_paying_users if adfinity_li is not None else False
            ),
            'do_not_display_to_registered_users': (
                adfinity_li.do_not_display_to_registered_users if adfinity_li is not None else False
            ),
            'do_not_display_to_anonymous_users': (
                adfinity_li.do_not_display_to_anonymous_users if adfinity_li is not None else False
            ),
        }
        sidebar_li, _ = LineItem.objects.get_or_create(
            name='Adfinity Sidebar', defaults=defaults
        )
        sidebar_li.placements_inverted = False
        sidebar_li.disable = False
        sidebar_li.save(update_fields=['placements_inverted', 'disable'])
        sidebar_li.placements.set(sidebar_placements)

        for idx, creative in enumerate(sidebar_creatives):
            Creative.objects.filter(pk=creative.pk).update(
                line_item=sidebar_li,
                _width=300,
                _height=600,
                fluid=False,
                disable=(idx > 0),
            )

    conj_idx_snippet = PageLayoutAdvertisementSnippet.objects.filter(
        code='lf_fr_conjindex_rsb_01'
    ).first()
    if conj_idx_snippet is not None:
        conj_idx_snippet.placements.add(p_sidebar)

    cursor = schema_editor.connection.cursor()
    cursor.execute(
        'UPDATE home_pagelayoutadvertisementsnippet SET mapping_sizes = %s WHERE code = %s',
        [json.dumps(CONJ_SIDEBAR_TOP_MAPPING_NEW), 'conjugations_sidebar_top'],
    )
    cursor.execute(
        'UPDATE home_pagelayoutadvertisementsnippet SET mapping_sizes = %s WHERE code = %s',
        [json.dumps(CONJ_SIDEBAR_BOT_MAPPING_NEW), 'conjugations_table_sidebar_bot'],
    )


def reverse_func(apps, schema_editor):
    Placement = apps.get_model('ads', 'Placement')
    LineItem = apps.get_model('ads', 'LineItem')
    Creative = apps.get_model('ads', 'Creative')
    PageLayoutAdvertisementSnippet = apps.get_model('home', 'PageLayoutAdvertisementSnippet')

    adfinity_li = LineItem.objects.filter(name='Adfinity').first()
    sidebar_li = LineItem.objects.filter(name='Adfinity Sidebar').first()

    if adfinity_li is not None:
        Creative.objects.filter(html__icontains='adfinity_block_19614').update(
            line_item=adfinity_li,
            _width=None,
            _height=None,
            fluid=False,
            disable=False,
        )
        sidebar_placements = list(
            Placement.objects.filter(
                code__in=['sidebar', 'in_house_sidebar', 'conjugations_sidebar_bottom']
            )
        )
        if sidebar_placements:
            adfinity_li.placements.remove(*sidebar_placements)

    if sidebar_li is not None:
        sidebar_li.delete()

    Creative.objects.filter(html__icontains='adfinity_block_7120').update(
        _height=None,
    )

    conj_idx_snippet = PageLayoutAdvertisementSnippet.objects.filter(
        code='lf_fr_conjindex_rsb_01'
    ).first()
    p_sidebar = Placement.objects.filter(code='sidebar').first()
    if conj_idx_snippet is not None and p_sidebar is not None:
        conj_idx_snippet.placements.remove(p_sidebar)

    cursor = schema_editor.connection.cursor()
    cursor.execute(
        'UPDATE home_pagelayoutadvertisementsnippet SET mapping_sizes = %s WHERE code = %s',
        [json.dumps(CONJ_SIDEBAR_TOP_MAPPING_OLD), 'conjugations_sidebar_top'],
    )
    cursor.execute(
        'UPDATE home_pagelayoutadvertisementsnippet SET mapping_sizes = %s WHERE code = %s',
        [json.dumps(CONJ_SIDEBAR_BOT_MAPPING_OLD), 'conjugations_table_sidebar_bot'],
    )


class Migration(migrations.Migration):
    dependencies = [
        ('ads', '0030_adjust_views_clicks'),
        ('home', '0113_auto_20250209_1748'),
    ]

    operations = [
        migrations.RunPython(forwards_func, reverse_func),
    ]
