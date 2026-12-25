"""Local copy of the Coverbe dictionary articles shown on the verb pages."""
import json
import unicodedata

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from conjugation.models import CoverbeArticle

VERB_MAX_LENGTH = CoverbeArticle._meta.get_field('verb').max_length


def normalize_verb(value):
    return unicodedata.normalize('NFC', value).strip()


def parse_as_of(value):
    """Parse the ISO 8601 time Coverbe sends. Raises ValueError if unusable."""
    parsed = parse_datetime(value) if isinstance(value, str) else None
    if parsed is None or timezone.is_naive(parsed):
        raise ValueError('asOf must be an ISO 8601 time with a timezone')
    return parsed.astimezone(timezone.utc)


def store_article(verb, article, as_of):
    """Store an article, or its deletion (None), unless we hold a newer one."""
    verb = normalize_verb(verb)
    payload = None if article is None else json.dumps(article, ensure_ascii=False)

    def update_older():
        return CoverbeArticle.objects.filter(verb=verb, as_of__lt=as_of).update(
            payload=payload, as_of=as_of)

    if update_older():
        return True
    try:
        with transaction.atomic():
            CoverbeArticle.objects.create(verb=verb, payload=payload, as_of=as_of)
        return True
    except IntegrityError:
        # The row exists: either it is newer, or another push just created it.
        return bool(update_older())


def _check_article(article):
    """Return the article's verb. Raises ValueError if the article is unusable."""
    verb = article.get('verb') if isinstance(article, dict) else None
    verb = normalize_verb(verb) if isinstance(verb, str) else ''
    if not 0 < len(verb) <= VERB_MAX_LENGTH:
        raise ValueError('article needs a verb')
    return verb


def parse_push(data):
    """Validate a push and return (verb, article, as_of). Raises ValueError."""
    if not isinstance(data, dict) or 'article' not in data:
        raise ValueError('verb, asOf and article are required')
    verb = _check_article(data)
    article = data['article']
    if article is not None and _check_article(article) != verb:
        raise ValueError('article belongs to another verb')
    return verb, article, parse_as_of(data.get('asOf'))
