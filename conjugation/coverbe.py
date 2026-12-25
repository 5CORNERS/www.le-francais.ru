"""Local copy of the Coverbe dictionary articles shown on the verb pages."""
import json
import unicodedata

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from conjugation.models import CoverbeArticle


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
