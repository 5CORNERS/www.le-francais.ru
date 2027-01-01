# -*- coding: utf-8 -*-
from __future__ import unicode_literals

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('conjugation', '0077_coverbearticle'),
    ]

    operations = [
        migrations.AddField(
            model_name='coverbearticle',
            name='changed_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
