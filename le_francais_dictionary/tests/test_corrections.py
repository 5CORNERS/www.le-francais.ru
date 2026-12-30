import csv
import io
import json
import os
import tempfile
from io import StringIO
from unittest.mock import Mock, patch

from django.core.management import CommandError, call_command
from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from urllib3.exceptions import ProtocolError, ReadTimeoutError

from le_francais_dictionary import corrections
from le_francais_dictionary.corrections import QUEUE_COLUMNS, read_audio_tags
from le_francais_dictionary.models import UnifiedWord, Word, WordGroup, WordTranslation
from polly.models import PollyTask
from yandex_speechkit.models import YandexSpeechKitTask

TAGS = 'le_francais_dictionary.corrections.read_audio_tags'
COLUMNS = ['id', 'needs_revoice_word', 'needs_revoice_translation'] + [
    '{}_{}'.format(age, name) for name in ('word', 'translation', 'part_of_speech', 'genre') for age in ('old', 'new')]


def make_card(word, translation, part_of_speech='nom', genre='m', ru=None, **fields):
    card = Word.objects.create(word=word, part_of_speech=part_of_speech, genre=genre, **fields)
    WordTranslation.objects.create(word=card, translation=translation, **(ru or {}))
    return card


def make_row(*old, **new):
    """A CSV row: old values by position, new ones by name."""
    revoice = new.pop('revoice', '')
    old = dict(zip(('word', 'translation', 'part_of_speech', 'genre'), old + ('nom', 'm')[len(old) - 2:]))
    row = {'id': 1, 'needs_revoice_word': int('word' in revoice),
           'needs_revoice_translation': int('translation' in revoice)}
    for name, value in old.items():
        row['old_' + name] = value
        row['new_' + name] = new.get(name, value)
    return row


def snapshot():
    return [list(model.objects.order_by('pk').values()) for model in (Word, WordTranslation, UnifiedWord)]


class FolderTestCase(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def path(self, name):
        return os.path.join(self.folder, name)

    def write_csv(self, name, columns, rows):
        with open(self.path(name), 'w', encoding='utf-8-sig', newline='') as file:
            writer = csv.DictWriter(file, columns)
            writer.writeheader()
            writer.writerows(rows)
        return self.path(name)

    def read_csv(self, name):
        with open(self.path(name), encoding='utf-8-sig', newline='') as file:
            return list(csv.DictReader(file))


class ApplyCorrectionsTests(FolderTestCase):
    def run_command(self, *rows, **options):
        output = StringIO()
        tags = options.pop('tags', {'artist': 'fr-FR-Wavenet-D', 'album': 'Google Cloud'})
        with patch(TAGS, return_value=tags):
            call_command('dictionary_apply_corrections', self.write_csv('fixes.csv', COLUMNS, rows),
                         stdout=output, **options)
        return output.getvalue()

    def apply(self, *rows, **options):
        for name in ('queue.csv', 'backup.json'):
            if os.path.exists(self.path(name)):
                os.remove(self.path(name))
        return self.run_command(
            *rows, apply=True, backup=self.path('backup.json'), queue=self.path('queue.csv'), **options)

    def test_every_identical_card_changes_and_the_id_is_ignored(self):
        other = make_card('le bois', 'дерево')
        cards = [make_card('la série', 'сериал', genre='f') for _ in range(2)]
        row = make_row('la série', 'сериал', 'nom', 'f', word='une série')
        row['id'] = other.pk
        output = self.apply(row)
        self.assertEqual({Word.objects.get(pk=card.pk).word for card in cards}, {'une série'})
        self.assertEqual(Word.objects.get(pk=other.pk).word, 'le bois')
        self.assertIn('rows matched 1, cards 2, already corrected 0, not found 0, problems 0', output)

    def test_course_and_archived_cards_are_left_alone(self):
        make_card('la série', 'сериал', cross_site_id=5)
        make_card('la série', 'сериал', is_archived=True)
        before = snapshot()
        output = self.apply(make_row('la série', 'сериал', word='une série'))
        self.assertEqual(snapshot(), before)
        self.assertIn('not found 1', output)
        self.assertIn('la série', output)

    def test_missing_and_empty_grammar_are_equal(self):
        card = make_card('désolé', 'сожалею', part_of_speech=None, genre=None)
        self.apply(make_row('désolé', 'сожалею', '', '', part_of_speech='phrase'))
        card.refresh_from_db()
        self.assertEqual((card.part_of_speech, card.genre), ('phrase', None))

    def test_unknown_codes_count_as_missing(self):
        """The CSV was made from the course site, whose import drops codes such as "m(pl)"."""
        plural = make_card('les médias', 'СМИ', genre='m(pl)')
        spaced = make_card('rattaché', 'связанный c', part_of_speech=' adj')
        rows = (make_row('les médias', 'СМИ', 'nom', '', genre='m'),
                make_row('rattaché', 'связанный c', 'adj', 'm', translation='связанный с'))
        self.assertIn('rows matched 2', self.apply(*rows))
        plural.refresh_from_db()
        self.assertEqual(plural.genre, 'm')
        self.assertEqual(spaced.wordtranslation_set.get().translation, 'связанный с')
        self.assertIn('already corrected 2', self.apply(*rows))

    def test_only_what_the_file_changes_is_saved(self):
        card = make_card('les média', 'СМИ', genre='m(pl)')
        self.apply(make_row('les média', 'СМИ', 'nom', '', word='les médias'))
        card.refresh_from_db()
        self.assertEqual((card.word, card.genre), ('les médias', 'm(pl)'))

    def test_second_run_changes_nothing(self):
        make_card('la série', 'сериал')
        row = make_row('la série', 'сериал', word='une série', revoice='word')
        self.apply(row)
        before = snapshot()
        output = self.apply(row)
        self.assertEqual(snapshot(), before)
        self.assertIn('rows matched 0, cards 0, already corrected 1, not found 0, problems 0', output)

    def test_markup_is_cleared_only_for_changed_text(self):
        card = make_card('la série', 'сериал', word_ssml='<speak>la série</speak>', word_string='la série',
                         ru={'translations_ssml': '<speak>сериал</speak>', 'translation_string': 'сериал'})
        self.apply(make_row('la série', 'сериал', word='une série'))
        card.refresh_from_db()
        translation = card.wordtranslation_set.get()
        self.assertEqual((card.word_ssml, card.word_string), (None, None))
        self.assertEqual((translation.translations_ssml, translation.translation_string),
                         ('<speak>сериал</speak>', 'сериал'))

    def test_group_text_follows_when_it_equals_the_old_text(self):
        group = WordGroup.objects.create()
        unified = UnifiedWord.objects.create(group=group, definition_num=1, word='la série', translation='сериал (м)')
        make_card('la série', 'сериал', group=group, definition_num=1)
        self.apply(make_row('la série', 'сериал', word='une série', translation='сериал!'))
        unified.refresh_from_db()
        self.assertEqual((unified.word, unified.translation), ('une série', 'сериал (м)'))

    def test_group_with_different_corrections_is_reported(self):
        group = WordGroup.objects.create()
        unified = UnifiedWord.objects.create(group=group, definition_num=1, word='le tour', translation='тур')
        make_card('le tour', 'тур', group=group, definition_num=1)
        make_card('le tour', 'башня', group=group, definition_num=1)
        output = self.apply(
            make_row('le tour', 'тур', word='un tour'), make_row('le tour', 'башня', word='une tour'))
        unified.refresh_from_db()
        self.assertEqual(unified.word, 'le tour')
        self.assertIn('group {}'.format(group.pk), output)

    def test_group_with_a_card_that_stays_is_reported(self):
        group = WordGroup.objects.create()
        unified = UnifiedWord.objects.create(group=group, definition_num=1, word='la lanterne', translation='фонарь')
        make_card('la lanterne', 'фонарь', group=group, definition_num=1)
        make_card('la lanterne', 'светильник', group=group, definition_num=1)
        output = self.apply(make_row('la lanterne', 'фонарь', word='une lanterne'))
        unified.refresh_from_db()
        self.assertEqual(unified.word, 'la lanterne')
        self.assertIn('problems 1', output)
        self.assertIn('group {}'.format(group.pk), output)

    def test_cards_are_not_locked(self):
        """FOR UPDATE would block students' answers, which refer to the cards."""
        make_card('la série', 'сериал')
        with CaptureQueriesContext(connection) as queries:
            self.apply(make_row('la série', 'сериал', word='une série'))
        self.assertFalse([query['sql'] for query in queries if 'FOR UPDATE' in query['sql']])

    def test_card_edited_at_the_same_moment_stops_everything(self):
        first, second = make_card('la série', 'сериал'), make_card('le bois', 'дерево')
        original = corrections.write_queue

        def edit_meanwhile(*args):
            Word.objects.filter(pk=second.pk).update(word='le bois (édité)')
            original(*args)

        with patch.object(corrections, 'write_queue', edit_meanwhile), self.assertRaises(CommandError):
            self.apply(make_row('la série', 'сериал', word='une série'),
                       make_row('le bois', 'дерево', word='un bois'))
        first.refresh_from_db()
        self.assertEqual(first.word, 'la série')
        self.assertEqual(os.listdir(self.folder), ['fixes.csv'])

    def test_redirected_output_on_windows(self):
        make_card('la série', 'сериал')
        path = self.write_csv('fixes.csv', COLUMNS, [make_row('жук', 'сериал', word='x')])
        raw = io.BytesIO()
        with patch('sys.stdout', io.TextIOWrapper(raw, encoding='cp1252')) as stdout:
            call_command('dictionary_apply_corrections', path)
            stdout.flush()
            self.assertIn('жук', raw.getvalue().decode('utf-8'))

    def test_queue_has_only_cards_to_voice(self):
        card = make_card('la série', 'сериал', _polly_url='https://files.le-francais.ru/a.mp3')
        quiet = make_card('fier (ère)', 'гордый', 'adj', _polly_url='https://files.le-francais.ru/b.mp3')
        self.apply(make_row('la série', 'сериал', word='une série', revoice='word'),
                   make_row('fier (ère)', 'гордый', 'adj', word='fier (-ère)'))
        self.assertEqual([dict(row) for row in self.read_csv('queue.csv')], [{
            'word_id': str(card.pk), 'translation_id': '', 'language': 'fr', 'old_text': 'la série',
            'new_text': 'une série', 'part_of_speech': 'nom', 'genre': 'm',
            'old_url': 'https://files.le-francais.ru/a.mp3', 'old_voice': 'fr-FR-Wavenet-D',
            'old_engine': 'Google Cloud',
        }])
        quiet.refresh_from_db()
        self.assertEqual((quiet.word, quiet.polly_url), ('fier (-ère)', 'https://files.le-francais.ru/b.mp3'))

    def test_unreachable_audio_still_gets_a_queue_row(self):
        card = make_card('la série', 'увитанция', ru={'_polly_url': 'https://files.le-francais.ru/c.mp3'})
        self.apply(make_row('la série', 'увитанция', translation='квитанция', revoice='translation'), tags={})
        row, = self.read_csv('queue.csv')
        self.assertEqual((row['language'], row['translation_id'], row['old_voice']),
                         ('ru', str(card.wordtranslation_set.get().pk), ''))

    def test_dry_run_saves_nothing(self):
        make_card('la série', 'сериал')
        before = snapshot()
        output = self.run_command(make_row('la série', 'сериал', word='une série'))
        self.assertEqual(snapshot(), before)
        self.assertIn('Dry run', output)
        self.assertEqual(os.listdir(self.folder), ['fixes.csv'])

    def test_apply_needs_new_backup_and_queue_files(self):
        make_card('la série', 'сериал')
        before = snapshot()
        row = make_row('la série', 'сериал', word='une série')
        open(self.path('taken'), 'w').close()
        for options in ({}, {'backup': self.path('b')}, {'queue': self.path('q')},
                        {'backup': self.path('taken'), 'queue': self.path('q1')},
                        {'backup': self.path('b1'), 'queue': self.path('taken')}):
            with self.subTest(options=options), self.assertRaises(CommandError):
                self.run_command(row, apply=True, **options)
            self.assertEqual(snapshot(), before)

    def test_backup_restores_everything(self):
        group = WordGroup.objects.create()
        UnifiedWord.objects.create(group=group, definition_num=1, word='la série', translation='сериал')
        make_card('la série', 'сериал', genre='f', group=group, definition_num=1, word_ssml='<speak>x</speak>',
                  ru={'translations_ssml': '<speak>y</speak>'})
        before = snapshot()
        self.apply(make_row('la série', 'сериал', 'nom', 'f', word='un feuilleton', translation='фельетон'))
        self.assertNotEqual(snapshot(), before)
        with open(self.path('backup.json'), encoding='utf-8') as file:
            self.assertEqual(len(json.load(file)), 3)
        call_command('loaddata', self.path('backup.json'), stdout=StringIO())
        self.assertEqual(snapshot(), before)

    def test_values_that_do_not_fit_are_problems(self):
        make_card('la série', 'сериал')
        before = snapshot()
        for new in ({'word': 'x' * 121}, {'word': ' '}, {'translation': ''}, {'genre': 'x'},
                    {'part_of_speech': 'noun'}):
            with self.subTest(new=new):
                self.assertIn('problems 1', self.apply(make_row('la série', 'сериал', **new)))
                self.assertEqual(snapshot(), before)

    def test_file_without_the_columns(self):
        path = self.write_csv('other.csv', ['id'], [{'id': 1}])
        for name in (path, self.path('missing.csv')):
            with self.subTest(name=name), self.assertRaises(CommandError):
                call_command('dictionary_apply_corrections', name, stdout=StringIO())

    def test_queue_columns(self):
        self.assertEqual(QUEUE_COLUMNS, (
            'word_id', 'translation_id', 'language', 'old_text', 'new_text', 'part_of_speech', 'genre',
            'old_url', 'old_voice', 'old_engine'))


class ReadTagsTests(SimpleTestCase):
    def test_broken_downloads_give_no_tags(self):
        for error in (ReadTimeoutError(None, None, 'slow'), ProtocolError('cut'), OSError()):
            response = Mock()
            response.raw.read.side_effect = error
            with self.subTest(error=error), patch('requests.get', return_value=response):
                self.assertEqual(read_audio_tags('https://files.le-francais.ru/a.mp3'), {})


class NewRussianAudioTests(TestCase):
    def setUp(self):
        packet_partner = patch('le_francais_dictionary.models.Word.packet')
        packet = packet_partner.start()
        packet.partner = None
        self.addCleanup(packet_partner.stop)
        polly = PollyTask.objects.create(text='увитанция', url='https://files.le-francais.ru/polly.mp3')
        card = make_card('une facture', 'квитанция', ru={
            '_polly_url': 'https://files.le-francais.ru/old.mp3', 'polly': polly})
        self.translation = card.wordtranslation_set.get()

    def test_new_audio_replaces_the_old_link(self):
        def save(task, **kwargs):
            task.url = 'https://files.le-francais.ru/new.mp3'
            task.save()

        with patch.object(YandexSpeechKitTask, 'synthesize', lambda task: task), \
                patch.object(YandexSpeechKitTask, 'save_to_file', save):
            self.translation.create_yandex_task()
        self.assertEqual(WordTranslation.objects.get(pk=self.translation.pk).polly_url,
                         'https://files.le-francais.ru/new.mp3')

    def test_failure_keeps_the_old_link(self):
        with patch.object(YandexSpeechKitTask, 'synthesize', side_effect=OSError):
            with self.assertRaises(OSError):
                self.translation.create_yandex_task()
        self.assertEqual(WordTranslation.objects.get(pk=self.translation.pk).polly_url,
                         'https://files.le-francais.ru/old.mp3')

    def test_voice_works_without_markup(self):
        with patch('le_francais_dictionary.models.google_cloud_tts', return_value='https://files.le-francais.ru/g.mp3'):
            self.translation.voice()
        self.assertEqual(self.translation._polly_url, 'https://files.le-francais.ru/g.mp3')
