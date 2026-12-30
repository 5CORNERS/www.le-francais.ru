import io
import os
from io import StringIO
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.test import SimpleTestCase
from mutagen.easyid3 import EasyID3

from le_francais_dictionary.corrections import QUEUE_COLUMNS
from le_francais_dictionary.models import UnifiedWord, Word, WordGroup, WordTranslation
from le_francais_dictionary.recordings import build_index, find_recording, is_synthetic
from le_francais_dictionary.tests.test_corrections import FolderTestCase, make_card

FILES = 'https://files.le-francais.ru/'
UPLOAD = 'le_francais_dictionary.recordings.put_to_ftp'
EXISTS = 'le_francais_dictionary.recordings.check_if_file_exists'


def write_mp3(folder, name, **tags):
    path = os.path.join(folder, *name.split('/'))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, 'wb').close()
    if tags:
        audio = EasyID3()
        for key, value in tags.items():
            audio[key] = value
        audio.save(path)
    return path


class SyntheticTests(SimpleTestCase):
    def test_synthetic_recordings_are_recognised(self):
        for path, artist, album in (
            ('a/chat_synth.mp3', '', ''), ('SYNTH/chat.mp3', '', ''), ('chat_SYNTH_hom.mp3', '', ''),
            ('chat.mp3', 'fr-FR-Wavenet-D', ''), ('chat.mp3', 'Vocalizer Expressive Thomas Harpo 22kHz', ''),
            ('chat.mp3', 'SYNTH (ex Cécile Gatina)', ''), ('chat.mp3', 'Lea', 'Amazon Polly'),
            ('chat.mp3', '', 'TTS'), ('chat.mp3', '', 'pyttsx3'), ('chat.mp3', 'fr-FR-Chirp3-HD-Zephyr', ''),
        ):
            with self.subTest(path=path, artist=artist, album=album):
                self.assertTrue(is_synthetic(path, artist, album))

    def test_people_are_not_synthetic(self):
        for path, artist in (('une_synthèse.mp3', 'Cécile Gatina'), ('watts.mp3', 'Vion Nicolas'), ('chat.mp3', '')):
            with self.subTest(path=path):
                self.assertFalse(is_synthetic(path, artist, 'Base Audio Libre De Mots Français'))


class RecordingTests(FolderTestCase):
    def find(self, text, genre=None):
        found = find_recording(build_index(self.folder), text, genre)
        return found and os.path.basename(str(found))

    def test_title_or_file_name_ignoring_case_brackets_and_apostrophe(self):
        write_mp3(self.folder, 'x/1.mp3', title="Un œuf d'or\r", artist='Cécile Gatina')
        write_mp3(self.folder, "l_arbre.mp3")
        self.assertEqual(self.find('un œuf d’or (m)'), '1.mp3')
        self.assertEqual(self.find("L'arbre"), 'l_arbre.mp3')
        self.assertIsNone(self.find('un arbre'))

    def test_synthetic_recordings_are_not_used(self):
        write_mp3(self.folder, 'chat.mp3', title='chat', artist='fr-FR-Wavenet-D')
        write_mp3(self.folder, 'SYNTH/chien.mp3', title='chien')
        self.assertIsNone(self.find('chat'))
        self.assertIsNone(self.find('chien'))

    def test_gender_of_the_voice(self):
        write_mp3(self.folder, 'une_série.mp3', title='une série', artist='Vion Nicolas')
        self.assertIsNone(self.find('une série', 'f'))
        write_mp3(self.folder, 'une_série_fem.mp3', title='une série', artist='Cécile Gatina')
        self.assertEqual(self.find('une série', 'f'), 'une_série_fem.mp3')
        self.assertEqual(self.find('une série', 'm'), 'une_série.mp3')
        write_mp3(self.folder, 'un_fer_fem.mp3', title='un fer', artist='Cécile Gatina')
        self.assertIsNone(self.find('un fer', 'm'))
        self.assertEqual(self.find('un fer'), 'un_fer_fem.mp3')

    def test_missing_folder(self):
        with self.assertRaises(OSError):
            build_index(self.path('nowhere'))


class RevoiceQueueTests(FolderTestCase):
    def setUp(self):
        super(RevoiceQueueTests, self).setUp()
        self.voiced = []

        def polly(word):
            self.voiced.append(('polly', word.word))
            word._polly_url = FILES + 'polly-{}.mp3'.format(word.pk)
            word.save()

        def yandex(translation):
            self.voiced.append(('yandex', translation.translation))
            translation._polly_url = FILES + 'yandex-{}.mp3'.format(translation.pk)
            translation.save()

        for target, side_effect in ((Word, polly), (WordTranslation, yandex)):
            name = 'create_polly_task_v2' if target is Word else 'create_yandex_task'
            patcher = patch.object(target, name, autospec=True, side_effect=side_effect)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)

    def card(self, word, genre='m', **fields):
        return make_card(word, 'перевод', genre=genre, _polly_url=FILES + 'old.mp3',
                         ru={'_polly_url': FILES + 'old-ru.mp3'}, **fields)

    def queue(self, *cards, **values):
        rows = []
        for card in cards:
            row = dict.fromkeys(QUEUE_COLUMNS, '')
            row.update(word_id=card.pk, language='fr', new_text=card.word, genre=card.genre or '',
                       old_url=FILES + 'old.mp3')
            row.update(values)
            rows.append(row)
        return rows

    def run_command(self, rows, **options):
        output = StringIO()
        call_command('dictionary_revoice_queue', self.write_csv('queue.csv', QUEUE_COLUMNS, rows),
                     stdout=output, **options)
        return output.getvalue()

    def url(self, card):
        return Word.objects.get(pk=card.pk).polly_url

    def test_dry_run_calls_no_engine(self):
        card = self.card('une série')
        write_mp3(self.folder, 'shtooka/x.mp3', title='un chat', artist='Vion Nicolas')
        cat = self.card('un chat')
        with patch(UPLOAD) as upload:
            output = self.run_command(self.queue(card, cat), recordings=self.path('shtooka'))
        self.assertEqual((self.voiced, upload.called), ([], False))
        self.assertIn('une série: Amazon Polly', output)
        self.assertIn('un chat: recording', output)
        self.assertIn('Dry run', output)

    def test_limit_and_next_run(self):
        cards = [self.card('mot {}'.format(number)) for number in range(5)]
        rows = self.queue(*cards)
        self.run_command(rows, apply=True, limit=3)
        self.assertEqual(len(self.voiced), 3)
        output = self.run_command(rows, apply=True)
        self.assertEqual(sorted(word for _, word in self.voiced), ['mot {}'.format(n) for n in range(5)])
        self.assertIn('voiced 2, already done 3', output)

    def test_text_changed_after_the_queue_was_written(self):
        card = self.card('une série')
        output = self.run_command(self.queue(card, new_text='une émission'), apply=True)
        self.assertEqual(self.voiced, [])
        self.assertIn('text changed 1', output)

    def test_deleted_card_is_reported(self):
        card = self.card('une série')
        rows = self.queue(card)
        card.delete()
        self.assertIn('text changed 1', self.run_command(rows, apply=True))

    def test_error_does_not_stop_the_rest(self):
        cards = [self.card('un'), self.card('deux')]
        original = self.create_polly_task_v2.side_effect

        def fail_first(word):
            if word.word == 'un':
                raise OSError('no connection')
            original(word)

        self.create_polly_task_v2.side_effect = fail_first
        with self.assertRaisesMessage(CommandError, '1'):
            self.run_command(self.queue(*cards), apply=True)
        self.assertEqual(self.url(cards[0]), FILES + 'old.mp3')
        self.assertNotEqual(self.url(cards[1]), FILES + 'old.mp3')

    def test_russian_uses_yandex_and_never_a_recording(self):
        card = self.card('un chat')
        translation = card.wordtranslation_set.get()
        write_mp3(self.folder, 'shtooka/x.mp3', title='перевод', artist='Vion Nicolas')
        rows = self.queue(card, language='ru', translation_id=translation.pk, new_text='перевод',
                          old_url=FILES + 'old-ru.mp3')
        self.run_command(rows + self.queue(card), apply=True, language='ru', recordings=self.path('shtooka'))
        self.assertEqual(self.voiced, [('yandex', 'перевод')])

    def test_recording_is_uploaded_under_a_new_name(self):
        card = self.card('un œuf (dur)')
        source = write_mp3(self.folder, 'shtooka/x.mp3', title='un œuf', artist='Vion Nicolas')
        with open(source, 'rb') as file:
            content = file.read()
        taken = []

        def exists(name, path):
            taken.append(name)
            return len(taken) == 1

        uploaded = []

        def upload(name, path, folder):
            with open(path, 'rb') as file:
                uploaded.append((name, file.read()))
            return True

        with patch(EXISTS, exists), patch(UPLOAD, upload):
            self.run_command(self.queue(card), apply=True, recordings=self.path('shtooka'))
        (name, data), = uploaded
        self.assertEqual(data, content)
        self.assertNotEqual(name, taken[0])
        self.assertIn(str(card.pk), name)
        self.assertTrue(self.url(card).endswith('/dictionnaires/sound/FR/' + name))
        self.assertEqual(self.voiced, [])

    def test_failed_upload_keeps_the_old_audio(self):
        card = self.card('un chat')
        write_mp3(self.folder, 'shtooka/x.mp3', title='un chat', artist='Vion Nicolas')
        with patch(EXISTS, return_value=False), patch(UPLOAD, return_value=False):
            with self.assertRaises(CommandError):
                self.run_command(self.queue(card), apply=True, recordings=self.path('shtooka'))
        self.assertEqual(self.url(card), FILES + 'old.mp3')

    def test_group_audio_follows_only_the_same_text(self):
        group = WordGroup.objects.create()
        same = UnifiedWord.objects.create(
            group=group, definition_num=1, word='une série', translation='x', word_polly_url=FILES + 'group.mp3')
        other = UnifiedWord.objects.create(
            group=group, definition_num=2, word='la série', translation='x', word_polly_url=FILES + 'group.mp3')
        cards = [self.card('une série', group=group, definition_num=number) for number in (1, 2)]
        self.run_command(self.queue(*cards), apply=True)
        same.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual((same.word_polly_url, other.word_polly_url), (self.url(cards[0]), FILES + 'group.mp3'))

    def test_cards_with_one_audio_file_are_all_voiced(self):
        cards = [self.card('une série') for _ in range(2)]
        self.run_command(self.queue(*cards), apply=True)
        self.assertEqual(len({self.url(card) for card in cards} | {FILES + 'old.mp3'}), 3)

    def test_redirected_output_on_windows(self):
        card = self.card('un chat')
        rows = self.queue(card, language='ru', translation_id=card.wordtranslation_set.get().pk,
                          new_text='перевод', old_url=FILES + 'old-ru.mp3')
        path = self.write_csv('queue.csv', QUEUE_COLUMNS, rows)
        raw = io.BytesIO()
        with patch('sys.stdout', io.TextIOWrapper(raw, encoding='cp1252')) as stdout:
            call_command('dictionary_revoice_queue', path, apply=True)
            stdout.flush()
            self.assertIn('voiced 1', raw.getvalue().decode('utf-8'))

    def test_unreadable_queue(self):
        path = self.write_csv('bad.csv', ['id'], [{'id': 1}])
        with self.assertRaises(CommandError):
            call_command('dictionary_revoice_queue', path, stdout=StringIO())
