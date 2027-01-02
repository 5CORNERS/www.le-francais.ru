"""Finds recordings of real people in a folder with Shtooka files."""
import os
import re
import unicodedata
from collections import defaultdict, namedtuple
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from django.utils.text import slugify
from mutagen import MutagenError
from mutagen.easyid3 import EasyID3
from unidecode import unidecode

from le_francais_dictionary.consts import GENRE_FEMININE, GENRE_MASCULINE
from le_francais_dictionary.tts import FR_WORDS_URL, FTP_FR_WORDS_PATH, check_if_file_exists, put_to_ftp
from le_francais_dictionary.utils import remove_parenthesis

Recording = namedtuple('Recording', 'path feminine')

# The folder also holds files made by speech engines. In names, "synth" has to stand alone: "synthèse" is a word.
SYNTHETIC_NAME = re.compile(r'(^|[_/ ])synth($|[_/ .])', re.IGNORECASE)
SYNTHETIC_TAG = re.compile(
    r'synth|wavenet|neural|chirp|standard-|vocalizer|google|amazon|polly|yandex|pyttsx|\btts', re.IGNORECASE)
SUFFIX = re.compile(r'_(fem|hom)$', re.IGNORECASE)


def is_synthetic(path, artist, album):
    return bool(SYNTHETIC_NAME.search(path) or SYNTHETIC_TAG.search(artist) or SYNTHETIC_TAG.search(album))


def _key(text):
    text = unicodedata.normalize('NFC', remove_parenthesis(text)).lower()
    return ' '.join(re.sub(r"['’_\s?!.…]+", ' ', text).split())


def _read_tags(path):
    try:
        tags = EasyID3(str(path))
    except (MutagenError, OSError, EOFError, ValueError):
        return {}
    return {name: tags[name][0] for name in ('title', 'artist', 'album') if tags.get(name)}


def build_index(folder):
    """Map normalized texts to the recordings of people in the folder."""
    folder = Path(folder)
    if not folder.is_dir():
        raise NotADirectoryError(str(folder))
    paths = sorted(folder.rglob('*.mp3'))
    with ThreadPoolExecutor(16) as executor:
        all_tags = list(executor.map(_read_tags, paths))
    index = defaultdict(list)
    for path, tags in zip(paths, all_tags):
        if is_synthetic(path.relative_to(folder).as_posix(), tags.get('artist', ''), tags.get('album', '')):
            continue
        recording = Recording(path, '_fem' in path.stem.lower())
        for key in {_key(SUFFIX.sub('', path.stem)), _key(tags.get('title', ''))} - {''}:
            index[key].append(recording)
    return dict(index)


def find_recording(index, text, genre):
    """A recording of the text. A feminine word needs a woman's voice, a masculine one never gets it."""
    found = index.get(_key(text), [])
    feminine = [recording.path for recording in found if recording.feminine]
    other = [recording.path for recording in found if not recording.feminine]
    if genre == GENRE_FEMININE:
        choices = feminine
    elif genre == GENRE_MASCULINE:
        choices = other
    else:
        choices = other + feminine
    return choices[0] if choices else None


def upload_recording(path, word):
    """Upload the file, unchanged, under a name that is not taken. Returns its address."""
    name = '{}_{}'.format(slugify(unidecode(remove_parenthesis(word.word)))[:60], word.pk)
    number = 1
    filename = name + '.mp3'
    while check_if_file_exists(filename, FTP_FR_WORDS_PATH):
        number += 1
        filename = '{}_{}.mp3'.format(name, number)
    if not put_to_ftp(filename, str(path), FTP_FR_WORDS_PATH):
        raise OSError('{} was not uploaded'.format(os.path.basename(str(path))))
    return FR_WORDS_URL + filename
