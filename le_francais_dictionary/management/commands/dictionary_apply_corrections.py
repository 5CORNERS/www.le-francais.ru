import os
from contextlib import ExitStack

from django.core.management import BaseCommand, CommandError

from le_francais_dictionary.corrections import (
    REQUIRED_COLUMNS, CorrectionFileError, apply_corrections, plan_corrections, read_table, read_voices,
    use_utf8_output)


class Command(BaseCommand):
    help = (
        'Correct dictionary cards from a reviewed CSV file. Cards are found by their old text and grammar, not by ID. '
        'Without --apply nothing is saved.'
    )

    def add_arguments(self, parser):
        parser.add_argument('csv')
        parser.add_argument('--apply', action='store_true', help='Save the corrections')
        parser.add_argument(
            '--backup', help='New JSON file for the cards as they were; "manage.py loaddata" restores them')
        parser.add_argument('--queue', help='New CSV file for dictionary_revoice_queue')

    def handle(self, *args, **options):
        use_utf8_output()
        try:
            rows = read_table(options['csv'], REQUIRED_COLUMNS)
        except CorrectionFileError as error:
            raise CommandError(str(error))
        if not options['apply']:
            self.report(plan_corrections(rows))
            self.stdout.write('Dry run: nothing was saved')
            return
        if not (options['backup'] and options['queue']):
            raise CommandError('--apply needs --backup and --queue')
        # Before the transaction, as it takes a while
        voices = read_voices(plan_corrections(rows).queue)
        created = []
        try:
            with ExitStack() as stack:
                backup = stack.enter_context(open(options['backup'], 'x', encoding='utf-8'))
                created.append(options['backup'])
                queue = stack.enter_context(open(options['queue'], 'x', encoding='utf-8-sig', newline=''))
                created.append(options['queue'])
                plan = apply_corrections(rows, backup, queue, voices)
        except Exception as error:
            # The files describe changes that were rolled back.
            for path in created:
                os.remove(path)
            if isinstance(error, (OSError, CorrectionFileError)):
                raise CommandError('Nothing was saved: {}'.format(error))
            raise
        self.report(plan)
        self.stdout.write('Done')

    def report(self, plan):
        self.stdout.write(
            'rows matched {}, cards {}, already corrected {}, not found {}, problems {}'.format(
                plan.matched, len(plan.cards), plan.already_corrected, len(plan.not_found), len(plan.problems)))
        self.stdout.write('to change: words {}, translations {}, groups {}'.format(
            len(plan.words), len(plan.translations), len(plan.groups)))
        languages = [row['language'] for row in plan.queue]
        self.stdout.write('to voice: French {}, Russian {}'.format(languages.count('fr'), languages.count('ru')))
        for line in plan.not_found:
            self.stdout.write('not found: ' + line)
        for line in plan.problems:
            self.stdout.write('problem: ' + line)
