import requests
from django.core.management import BaseCommand, CommandError

from conjugation import coverbe


class Command(BaseCommand):
    help = 'Copies all dictionary articles from Coverbe, correcting any missed pushes'

    def handle(self, *args, **options):
        try:
            result = coverbe.apply_export(coverbe.fetch_export())
        except (requests.RequestException, ValueError) as e:
            raise CommandError('Coverbe sync failed, nothing was changed: {}'.format(e))
        self.stdout.write('Coverbe sync: {stored} stored, {deleted} deleted, {unchanged} unchanged, skipped: {skipped}'.format(**result))
