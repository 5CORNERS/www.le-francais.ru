# -*- coding: utf-8 -*-
from django.core.management import BaseCommand

from home.nav_trees import get_nav_root, is_nav_root, rebuild_nav_trees


class Command(BaseCommand):
    help = 'Rebuild cached WagtailPageNavTree navigation trees for all pages.'

    def handle(self, *args, **options):
        stats = rebuild_nav_trees()
        if options.get('verbosity', 1) >= 1:
            self.stdout.write(
                'Rebuilt nav trees for {total} pages '
                '({created} created, {updated} updated, {unchanged} unchanged).'.format(
                    **stats
                )
            )
