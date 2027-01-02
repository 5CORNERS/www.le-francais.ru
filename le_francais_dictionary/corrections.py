"""Corrects dictionary cards from a reviewed CSV file and lists the cards to voice again."""
import csv
import io
import sys
from collections import OrderedDict, defaultdict
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, unquote

import requests
from django.core import serializers
from django.db import transaction
from mutagen import MutagenError
from mutagen.easyid3 import EasyID3
from urllib3.exceptions import HTTPError

from le_francais_dictionary.consts import GENRE_CHOICES, PARTOFSPEECH_CHOICES
from le_francais_dictionary.models import UnifiedWord, Word, WordTranslation

FIELDS = ('word', 'translation', 'part_of_speech', 'genre')
REQUIRED_COLUMNS = ['old_' + name for name in FIELDS] + ['new_' + name for name in FIELDS] + [
    'needs_revoice_word', 'needs_revoice_translation']
QUEUE_COLUMNS = (
    'word_id', 'translation_id', 'language', 'old_text', 'new_text', 'part_of_speech', 'genre',
    'old_url', 'old_voice', 'old_engine',
)
MAX_TEXT_LENGTH = 120
TAG_BYTES = 32 * 1024
TAG_TIMEOUT = 15


class CorrectionFileError(ValueError):
    pass


class Plan(object):
    def __init__(self):
        self.words = OrderedDict()  # Word -> new field values
        self.translations = OrderedDict()  # WordTranslation -> new field values
        self.groups = OrderedDict()  # UnifiedWord -> new field values
        self.queue = []
        self.matched = 0
        self.already_corrected = 0
        self.not_found = []
        self.problems = []
        self.cards = set()


def use_utf8_output():
    """Windows uses an old code page for redirected output, and Russian text would stop the command."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')


def read_table(path, columns):
    """Rows of a CSV file as dictionaries, or CorrectionFileError."""
    try:
        with open(path, encoding='utf-8-sig', newline='') as file:
            reader = csv.DictReader(file)
            missing = [name for name in columns if name not in (reader.fieldnames or [])]
            if missing:
                raise CorrectionFileError('{}: missing columns {}'.format(path, ', '.join(missing)))
            return [{name: row[name] or '' for name in columns} for row in reader]
    except (OSError, UnicodeDecodeError, csv.Error) as error:
        raise CorrectionFileError('{}: {}'.format(path, error))


def _code(value, choices):
    """The code, or '' for one that is not among the choices.

    Old cards have codes such as "m(pl)" and "-". The course site drops them, and the CSV was made from its data.
    """
    value = (value or '').strip()
    return value if value in dict(choices) else ''


def _key(word, translation, part_of_speech, genre):
    return (word.strip(), translation.strip(),
            _code(part_of_speech, PARTOFSPEECH_CHOICES), _code(genre, GENRE_CHOICES))


def _invalid(new):
    for name in ('word', 'translation'):
        if not new[name]:
            return 'the new {} is empty'.format(name)
        if len(new[name]) > MAX_TEXT_LENGTH:
            return 'the new {} is longer than {} characters'.format(name, MAX_TEXT_LENGTH)
    for name, choices in (('part_of_speech', PARTOFSPEECH_CHOICES), ('genre', GENRE_CHOICES)):
        if new[name] and new[name] not in dict(choices):
            return 'unknown {} "{}"'.format(name, new[name])
    return ''


def plan_corrections(rows):
    """Match the rows with the cards by content. Nothing is saved."""
    plan = Plan()
    cards = WordTranslation.objects.filter(
        word__cross_site_id__isnull=True, word__is_archived=False).select_related('word').order_by('pk')
    by_content = defaultdict(list)
    for translation in cards:
        word = translation.word
        by_content[_key(word.word, translation.translation, word.part_of_speech, word.genre)].append(translation)

    for number, row in enumerate(rows, 2):
        label = 'row {}, "{}" - "{}"'.format(number, row['old_word'], row['old_translation'])
        new = {name: row['new_' + name].strip() for name in FIELDS}
        problem = _invalid(new)
        if problem:
            plan.problems.append('{}: {}'.format(label, problem))
            continue
        old_key = _key(*(row['old_' + name] for name in FIELDS))
        new_key = _key(*(new[name] for name in FIELDS))
        found = by_content.get(old_key, []) if old_key != new_key else []
        if not found:
            if by_content.get(new_key):
                plan.already_corrected += 1
            else:
                plan.not_found.append(label)
            continue
        plan.matched += 1
        for translation in found:
            _plan_card(plan, row, new, translation, label)
    _plan_groups(plan)
    return plan


def _plan_card(plan, row, new, translation, label):
    word = translation.word
    word_values = {
        name: new[name] or None for name in ('part_of_speech', 'genre') if row['old_' + name] != new[name]}
    if word.word.strip() != new['word']:
        # The markup holds the old text and would be spoken instead of the new one.
        word_values.update(word=new['word'], word_ssml=None, word_string=None)
    # A card with several translations is matched once for each of them.
    if plan.words.get(word, word_values) != word_values:
        plan.problems.append('{}: card {} has another correction'.format(label, word.pk))
        return
    plan.cards.add(word.pk)
    if word_values:
        plan.words[word] = word_values
    if translation.translation.strip() != new['translation']:
        plan.translations[translation] = {
            'translation': new['translation'], 'translations_ssml': None, 'translation_string': None}

    card = {'word_id': word.pk, 'part_of_speech': new['part_of_speech'], 'genre': new['genre'],
            'old_voice': '', 'old_engine': ''}
    if row['needs_revoice_word'] == '1':
        plan.queue.append(dict(
            card, translation_id='', language='fr', old_text=word.word, new_text=new['word'],
            old_url=word.polly_url or ''))
    if row['needs_revoice_translation'] == '1':
        plan.queue.append(dict(
            card, translation_id=translation.pk, language='ru', old_text=translation.translation,
            new_text=new['translation'], old_url=translation.polly_url or ''))


def _plan_groups(plan):
    """Change the text of a group if all its cards agree on it."""
    changed = {word.pk: word for word in plan.words if 'word' in plan.words[word]}
    changed.update((translation.word_id, translation.word) for translation in plan.translations)
    new_words = {word.pk: values['word'] for word, values in plan.words.items() if 'word' in values}
    new_translations = {item.pk: values['translation'] for item, values in plan.translations.items()}
    groups = {word.group_id for word in changed.values() if word.group_id}
    members = defaultdict(list)
    for item in WordTranslation.objects.filter(
            word__group__in=groups, word__is_archived=False).select_related('word').order_by('pk'):
        members[(item.word.group_id, item.word.definition_num)].append(item)

    for unified in UnifiedWord.objects.filter(group__in=groups).order_by('pk'):
        cards = members[(unified.group_id, unified.definition_num)]
        if not any(item.word_id in changed for item in cards):
            continue
        texts = {
            'word': [(item.word.word, new_words.get(item.word_id, item.word.word)) for item in cards],
            'translation': [
                (item.translation, new_translations.get(item.pk, item.translation)) for item in cards],
        }
        values = {}
        for name, pairs in texts.items():
            current = getattr(unified, name)
            if all(old == new for old, new in pairs):
                continue
            wanted = {new for old, new in pairs if old.strip() == current.strip()}
            if len(wanted) == 1:
                new = wanted.pop()
                if new != current:
                    values[name] = new
            elif wanted or current not in {new for _, new in pairs}:
                plan.problems.append('group {}, "{}": {}, the text of the group is left as it is'.format(
                    unified.group_id, current,
                    'its cards now have different texts' if wanted else 'differs from its cards'))
        if values:
            plan.groups[unified] = values


def read_audio_tags(url):
    """Artist and album from the start of an MP3 file; {} if they cannot be read."""
    try:
        response = requests.get(
            quote(unquote(url), safe='/:'), headers={'Range': 'bytes=0-{}'.format(TAG_BYTES - 1)},
            timeout=TAG_TIMEOUT, stream=True)
        try:
            response.raise_for_status()
            tags = EasyID3(io.BytesIO(response.raw.read(TAG_BYTES)))
        finally:
            response.close()
    except (requests.RequestException, HTTPError, MutagenError, OSError, EOFError, ValueError):
        return {}
    return {name: tags[name][0] for name in ('artist', 'album') if tags.get(name)}


def read_voices(queue):
    """Tags of every current audio file in the queue, by its address."""
    urls = sorted({row['old_url'] for row in queue if row['old_url']})
    with ThreadPoolExecutor(8) as executor:
        return dict(zip(urls, executor.map(read_audio_tags, urls)))


def write_queue(file, queue, voices):
    writer = csv.DictWriter(file, QUEUE_COLUMNS)
    writer.writeheader()
    for row in queue:
        tags = voices.get(row['old_url'], {})
        writer.writerow(dict(row, old_voice=tags.get('artist', ''), old_engine=tags.get('album', '')))


def apply_corrections(rows, backup, queue, voices):
    """Save the corrections. Both files are written before anything is committed."""
    with transaction.atomic():
        # No row locks: they would block students' answers, which refer to the cards.
        plan = plan_corrections(rows)
        changes = [(item, values) for part in (plan.words, plan.translations, plan.groups)
                   for item, values in part.items()]
        # The planned objects still hold the old values.
        backup.write(serializers.serialize('json', [item for item, _ in changes], ensure_ascii=False, indent=1))
        backup.flush()
        write_queue(queue, plan.queue, voices)
        queue.flush()
        for item, values in changes:
            unchanged = {name: getattr(item, name) for name in values}
            if type(item).objects.filter(pk=item.pk, **unchanged).update(**values) != 1:
                raise CorrectionFileError('"{}" was edited at the same moment, try again'.format(item))
    return plan
