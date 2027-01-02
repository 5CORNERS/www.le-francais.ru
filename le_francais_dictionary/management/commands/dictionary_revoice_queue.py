from django.core.management import BaseCommand, CommandError

from le_francais_dictionary.corrections import QUEUE_COLUMNS, CorrectionFileError, read_table, use_utf8_output
from le_francais_dictionary.models import UnifiedWord, Word, WordTranslation
from le_francais_dictionary.recordings import build_index, find_recording, upload_recording


class Command(BaseCommand):
    help = (
        'Voice the cards listed by dictionary_apply_corrections: French with a recording of a person or Amazon Polly, '
        'Russian with Yandex SpeechKit. Without --apply it only lists them. It can be run again: '
        'cards that are done are skipped.'
    )

    def add_arguments(self, parser):
        parser.add_argument('queue')
        parser.add_argument('--apply', action='store_true', help='Voice the cards')
        parser.add_argument('--language', choices=['fr', 'ru'])
        parser.add_argument('--limit', type=int, help='Stop after this many cards')
        parser.add_argument('--recordings', help='Folder with Shtooka recordings, for French')

    def handle(self, *args, **options):
        use_utf8_output()
        try:
            rows = read_table(options['queue'], QUEUE_COLUMNS)
            index = build_index(options['recordings']) if options['recordings'] else {}
        except (CorrectionFileError, OSError) as error:
            raise CommandError(str(error))
        if options['language']:
            rows = [row for row in rows if row['language'] == options['language']]
        if not index and any(row['language'] == 'fr' for row in rows):
            self.stdout.write('No recordings: all French cards go to Amazon Polly')

        voiced = done = changed = failed = 0
        for row in rows:
            if options['limit'] is not None and voiced + failed >= options['limit']:
                break
            card = self.find_card(row)
            if card is None or self.text(card) != row['new_text']:
                changed += 1
                self.stdout.write('text changed: card {}, "{}"'.format(row['word_id'], row['new_text']))
                continue
            if (card.polly_url or '') != row['old_url']:
                done += 1
                continue
            recording = None
            if row['language'] == 'fr':
                recording = find_recording(index, card.word, card.genre)
            method = 'recording {}'.format(recording) if recording else (
                'Amazon Polly' if row['language'] == 'fr' else 'Yandex SpeechKit')
            line = 'card {}, {}: {}'.format(row['word_id'], row['new_text'], method)
            if options['apply']:
                try:
                    self.voice(card, recording)
                except Exception as error:  # one card must not stop the rest
                    failed += 1
                    self.stdout.write('FAILED {}: {!r}'.format(line, error))
                    continue
                line += ' -> {}'.format(card.polly_url)
            voiced += 1
            self.stdout.write(line)

        summary = '{} {}, already done {}, text changed {}, failed {}'.format(
            'voiced' if options['apply'] else 'to voice', voiced, done, changed, failed)
        if failed:
            raise CommandError(summary)
        self.stdout.write(summary)
        if not options['apply']:
            self.stdout.write('Dry run: nothing was voiced')

    @staticmethod
    def find_card(row):
        if row['language'] == 'fr':
            return Word.objects.filter(pk=row['word_id']).first()
        return WordTranslation.objects.filter(pk=row['translation_id']).select_related('word').first()

    @staticmethod
    def text(card):
        return card.word if isinstance(card, Word) else card.translation

    @staticmethod
    def voice(card, recording):
        is_word = isinstance(card, Word)
        if recording:
            card._polly_url = upload_recording(recording, card)
            card.save(update_fields=['_polly_url'])
        elif is_word:
            card.create_polly_task_v2()
        else:
            card.create_yandex_task()

        word = card if is_word else card.word
        if word.group_id:
            name = 'word' if is_word else 'translation'
            UnifiedWord.objects.filter(
                group_id=word.group_id, definition_num=word.definition_num, **{name: getattr(card, name)}
            ).update(**{name + '_polly_url': card.polly_url})
