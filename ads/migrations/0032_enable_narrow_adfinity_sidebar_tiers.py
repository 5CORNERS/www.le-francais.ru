# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import json

from django.db import migrations


FORUM_SIDEBAR_MAPPING_NEW = [
    {
        'type': 'sizes',
        'value': {
            'type': 'v',
            'window_or_container_size': '1365x0',
            'sizes': [
                {'width': 300, 'width_percents': False, 'height': 600},
                {'width': 336, 'width_percents': False, 'height': 280},
                {'width': 300, 'width_percents': False, 'height': 250},
                {'width': 250, 'width_percents': False, 'height': 250},
                {'width': 240, 'width_percents': False, 'height': 400},
                {'width': 160, 'width_percents': False, 'height': 600},
                {'width': 120, 'width_percents': False, 'height': 600},
            ],
        },
        'id': '3362d4dc-8576-4f29-9de8-e09ca3aea4ac',
    },
    {
        'type': 'sizes',
        'value': {
            'type': 'v',
            'window_or_container_size': '1218x0',
            'sizes': [
                {'width': 300, 'width_percents': False, 'height': 600},
                {'width': 300, 'width_percents': False, 'height': 250},
                {'width': 250, 'width_percents': False, 'height': 250},
                {'width': 240, 'width_percents': False, 'height': 400},
                {'width': 160, 'width_percents': False, 'height': 600},
                {'width': 120, 'width_percents': False, 'height': 600},
            ],
        },
        'id': '9ab1854d-d1e8-4092-b80c-8a99441a0331',
    },
    {
        'type': 'sizes',
        'value': {
            'type': 'v',
            'window_or_container_size': '1024x0',
            'sizes': [
                {'width': 250, 'width_percents': False, 'height': 250},
                {'width': 240, 'width_percents': False, 'height': 400},
                {'width': 160, 'width_percents': False, 'height': 600},
                {'width': 120, 'width_percents': False, 'height': 600},
            ],
        },
        'id': '27cb2484-676e-4a1a-8244-b874ea943ee1',
    },
    {
        'type': 'sizes',
        'value': {
            'type': 'v',
            'window_or_container_size': '768x0',
            'sizes': [
                {'width': 240, 'width_percents': False, 'height': 400},
                {'width': 160, 'width_percents': False, 'height': 600},
                {'width': 120, 'width_percents': False, 'height': 600},
            ],
        },
        'id': 'b4d3e2f1-7680-4a1b-9c2d-3e4f5a6b7c8d',
    },
    {
        'type': 'sizes',
        'value': {
            'type': 'v',
            'window_or_container_size': '0x0',
            'sizes': [],
        },
        'id': 'e353f39f-d1b9-4402-a44b-0d591dce79ce',
    },
]

FORUM_SIDEBAR_MAPPING_OLD = [
    {
        'type': 'sizes',
        'value': {
            'type': 'v',
            'window_or_container_size': '1365x0',
            'sizes': [
                {'width': 300, 'width_percents': False, 'height': 600},
                {'width': 336, 'width_percents': False, 'height': 280},
                {'width': 300, 'width_percents': False, 'height': 250},
                {'width': 250, 'width_percents': False, 'height': 250},
                {'width': 160, 'width_percents': False, 'height': 600},
                {'width': 120, 'width_percents': False, 'height': 600},
            ],
        },
        'id': '3362d4dc-8576-4f29-9de8-e09ca3aea4ac',
    },
    {
        'type': 'sizes',
        'value': {
            'type': 'v',
            'window_or_container_size': '1218x0',
            'sizes': [
                {'width': 300, 'width_percents': False, 'height': 600},
                {'width': 300, 'width_percents': False, 'height': 250},
                {'width': 250, 'width_percents': False, 'height': 250},
                {'width': 160, 'width_percents': False, 'height': 600},
                {'width': 120, 'width_percents': False, 'height': 600},
            ],
        },
        'id': '9ab1854d-d1e8-4092-b80c-8a99441a0331',
    },
    {
        'type': 'sizes',
        'value': {
            'type': 'v',
            'window_or_container_size': '1024x0',
            'sizes': [
                {'width': 250, 'width_percents': False, 'height': 250},
                {'width': 160, 'width_percents': False, 'height': 600},
                {'width': 120, 'width_percents': False, 'height': 600},
            ],
        },
        'id': '27cb2484-676e-4a1a-8244-b874ea943ee1',
    },
    {
        'type': 'sizes',
        'value': {
            'type': 'v',
            'window_or_container_size': '0x0',
            'sizes': [],
        },
        'id': 'e353f39f-d1b9-4402-a44b-0d591dce79ce',
    },
]

PAGE_SIDEBAR_MAPPING_NEW = [
    {
        'type': 'sizes',
        'value': {
            'type': 'v',
            'window_or_container_size': '1344x0',
            'sizes': [
                {'width': 300, 'width_percents': False, 'height': 600},
                {'width': 336, 'width_percents': False, 'height': 280},
                {'width': 300, 'width_percents': False, 'height': 250},
                {'width': 250, 'width_percents': False, 'height': 250},
                {'width': 240, 'width_percents': False, 'height': 400},
                {'width': 160, 'width_percents': False, 'height': 600},
                {'width': 120, 'width_percents': False, 'height': 600},
            ],
        },
        'id': '27303a7d-5f63-48c8-8f9c-7e66f58da037',
    },
    {
        'type': 'sizes',
        'value': {
            'type': 'v',
            'window_or_container_size': '1200x0',
            'sizes': [
                {'width': 300, 'width_percents': False, 'height': 600},
                {'width': 300, 'width_percents': False, 'height': 250},
                {'width': 250, 'width_percents': False, 'height': 250},
                {'width': 240, 'width_percents': False, 'height': 400},
                {'width': 160, 'width_percents': False, 'height': 600},
                {'width': 120, 'width_percents': False, 'height': 600},
            ],
        },
        'id': 'f78ae10c-6f6a-4c55-8c46-ea20003af0f3',
    },
    {
        'type': 'sizes',
        'value': {
            'type': 'v',
            'window_or_container_size': '0x0',
            'sizes': [],
        },
        'id': '5b90d711-e69c-4562-a926-0531aa017431',
    },
]

PAGE_SIDEBAR_MAPPING_OLD = [
    {
        'type': 'sizes',
        'value': {
            'type': 'v',
            'window_or_container_size': '1344x0',
            'sizes': [
                {'width': 300, 'width_percents': False, 'height': 600},
                {'width': 336, 'width_percents': False, 'height': 280},
                {'width': 300, 'width_percents': False, 'height': 250},
                {'width': 250, 'width_percents': False, 'height': 250},
                {'width': 160, 'width_percents': False, 'height': 600},
                {'width': 120, 'width_percents': False, 'height': 600},
            ],
        },
        'id': '27303a7d-5f63-48c8-8f9c-7e66f58da037',
    },
    {
        'type': 'sizes',
        'value': {
            'type': 'v',
            'window_or_container_size': '1200x0',
            'sizes': [
                {'width': 300, 'width_percents': False, 'height': 600},
                {'width': 300, 'width_percents': False, 'height': 250},
                {'width': 250, 'width_percents': False, 'height': 250},
                {'width': 160, 'width_percents': False, 'height': 600},
                {'width': 120, 'width_percents': False, 'height': 600},
            ],
        },
        'id': 'f78ae10c-6f6a-4c55-8c46-ea20003af0f3',
    },
    {
        'type': 'sizes',
        'value': {
            'type': 'v',
            'window_or_container_size': '0x0',
            'sizes': [],
        },
        'id': '5b90d711-e69c-4562-a926-0531aa017431',
    },
]

CONJ_INDEX_SIDEBAR_MAPPING_NEW = [
    {
        'type': 'mapping_sizes',
        'value': {
            'type': 'v',
            'window_or_container_size': '768x0',
            'sizes': [
                {'width': 300, 'width_percents': False, 'height': 600},
                {'width': 300, 'width_percents': False, 'height': 250},
                {'width': 250, 'width_percents': False, 'height': 250},
                {'width': 240, 'width_percents': False, 'height': 400},
                {'width': 160, 'width_percents': False, 'height': 600},
            ],
        },
        'id': '2dfae338-cb04-4e02-8811-f938565ae8d6',
    },
    {
        'type': 'mapping_sizes',
        'value': {
            'type': 'v',
            'window_or_container_size': '0x0',
            'sizes': [],
        },
        'id': 'c5e4d3b2-0768-4f1e-8a9b-0c1d2e3f4a5b',
    },
]

CONJ_INDEX_SIDEBAR_MAPPING_OLD = [
    {
        'type': 'mapping_sizes',
        'value': {
            'type': 'v',
            'window_or_container_size': '0x0',
            'sizes': [
                {'width': 300, 'width_percents': False, 'height': 250},
                {'width': 300, 'width_percents': False, 'height': 600},
            ],
        },
        'id': '2dfae338-cb04-4e02-8811-f938565ae8d6',
    },
]

ADFINITY_SIDEBAR_HTML = '<div class="adfinity_block_19614"></div>'

SIDEBAR_CREATIVE_TIERS = [
    ('Adfinity-Sidebar', 300, 600, 300),
    ('Adfinity-Sidebar-250x250', 250, 250, 250),
    ('Adfinity-Sidebar-240x400', 240, 400, 240),
    ('Adfinity-Sidebar-160x600', 160, 600, 160),
]


def forwards_func(apps, schema_editor):
    LineItem = apps.get_model('ads', 'LineItem')
    Creative = apps.get_model('ads', 'Creative')

    sidebar_li = LineItem.objects.filter(name='Adfinity Sidebar').first()
    if sidebar_li is not None:
        existing = list(
            Creative.objects.filter(
                line_item=sidebar_li,
                html__icontains='adfinity_block_19614',
            ).order_by('id')
        )
        for idx, (name, width, height, priority) in enumerate(SIDEBAR_CREATIVE_TIERS):
            if idx < len(existing):
                Creative.objects.filter(pk=existing[idx].pk).update(
                    name=name,
                    html=ADFINITY_SIDEBAR_HTML,
                    _width=width,
                    _height=height,
                    fluid=False,
                    disable=False,
                    priority=priority,
                )
            else:
                Creative.objects.create(
                    name=name,
                    line_item=sidebar_li,
                    html=ADFINITY_SIDEBAR_HTML,
                    _width=width,
                    _height=height,
                    fluid=False,
                    disable=False,
                    priority=priority,
                )

    cursor = schema_editor.connection.cursor()
    cursor.execute(
        'UPDATE home_mapping SET sizes = %s WHERE name = %s',
        [json.dumps(FORUM_SIDEBAR_MAPPING_NEW), 'forumSidebar'],
    )
    cursor.execute(
        'UPDATE home_mapping SET sizes = %s WHERE name = %s',
        [json.dumps(PAGE_SIDEBAR_MAPPING_NEW), 'pageSidebar'],
    )
    cursor.execute(
        'UPDATE home_pagelayoutadvertisementsnippet SET mapping_sizes = %s WHERE code = %s',
        [json.dumps(CONJ_INDEX_SIDEBAR_MAPPING_NEW), 'lf_fr_conjindex_rsb_01'],
    )


def reverse_func(apps, schema_editor):
    LineItem = apps.get_model('ads', 'LineItem')
    Creative = apps.get_model('ads', 'Creative')

    sidebar_li = LineItem.objects.filter(name='Adfinity Sidebar').first()
    if sidebar_li is not None:
        existing = list(
            Creative.objects.filter(
                line_item=sidebar_li,
                html__icontains='adfinity_block_19614',
            ).order_by('id')
        )
        for idx, creative in enumerate(existing):
            if idx < 2:
                Creative.objects.filter(pk=creative.pk).update(
                    name='Adfinity-Sidebar',
                    html=ADFINITY_SIDEBAR_HTML,
                    _width=300,
                    _height=600,
                    fluid=False,
                    disable=(idx > 0),
                    priority=0,
                )
            else:
                creative.delete()

    cursor = schema_editor.connection.cursor()
    cursor.execute(
        'UPDATE home_mapping SET sizes = %s WHERE name = %s',
        [json.dumps(FORUM_SIDEBAR_MAPPING_OLD), 'forumSidebar'],
    )
    cursor.execute(
        'UPDATE home_mapping SET sizes = %s WHERE name = %s',
        [json.dumps(PAGE_SIDEBAR_MAPPING_OLD), 'pageSidebar'],
    )
    cursor.execute(
        'UPDATE home_pagelayoutadvertisementsnippet SET mapping_sizes = %s WHERE code = %s',
        [json.dumps(CONJ_INDEX_SIDEBAR_MAPPING_OLD), 'lf_fr_conjindex_rsb_01'],
    )


class Migration(migrations.Migration):
    dependencies = [
        ('ads', '0031_fix_adfinity_sidebar_and_content_blocks'),
        ('home', '0113_auto_20250209_1748'),
    ]

    operations = [
        migrations.RunPython(forwards_func, reverse_func),
    ]
