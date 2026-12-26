# -*- coding: utf-8 -*-
from __future__ import unicode_literals

from django.db import migrations, models


NETWORK_MARKERS = ('adfinity_block_', 'yandex_rtb', 'Ya.Context.AdvManager')


def is_network_creative(creative):
    html = creative.html or ''
    return any(marker in html for marker in NETWORK_MARKERS)


def mark_network_line_items(apps, schema_editor):
    """Mark campaigns that hold only AdFinity or Yandex blocks."""
    LineItem = apps.get_model('ads', 'LineItem')
    Creative = apps.get_model('ads', 'Creative')
    for line_item in LineItem.objects.all():
        creatives = list(Creative.objects.filter(line_item_id=line_item.pk))
        if creatives and all(is_network_creative(c) for c in creatives):
            LineItem.objects.filter(pk=line_item.pk).update(only_when_google_disabled=True)


class Migration(migrations.Migration):
    dependencies = [
        ('ads', '0032_enable_narrow_adfinity_sidebar_tiers'),
    ]

    operations = [
        migrations.AddField(
            model_name='lineitem',
            name='only_when_google_disabled',
            field=models.BooleanField(
                default=False,
                help_text='For ad networks such as AdFinity and Yandex. Visitors who get Google ads '
                          'will not see this campaign, so the place stays free for Google.',
                verbose_name='Show only where Google ads are off',
            ),
        ),
        migrations.RunPython(mark_network_line_items, migrations.RunPython.noop),
    ]
