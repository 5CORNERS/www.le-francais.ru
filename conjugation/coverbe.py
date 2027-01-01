"""Local copy of the Coverbe dictionary articles shown on the verb pages."""
import base64
import json
import unicodedata

import requests
from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.safestring import mark_safe

from conjugation.models import CoverbeArticle

VERB_MAX_LENGTH = CoverbeArticle._meta.get_field('verb').max_length

# The same text the Coverbe API returns for a verb without an article
NO_ARTICLE_COMMENT = (
    'У этого глагола еще нет своей статьи со значениями. Мы будем вам признательны, если Вы <a '
    'href="{url}">поможете нам ее наполнить</a>. <details '
    'class="verb-comment-details"><summary>еще...</summary><div>Существует удобное веб-приложение '
    'для создания и правок таких словарных статей. Создавая новую карточку значений, вы можете стать '
    '«владельцем» глагола — и принимать (либо отклонять) будущие правки, предлагаемые другими '
    'участниками. Ну или же  делегировать эту функцию нам — по вашему выбору. <br> В приложении по '
    'ссылке выше мы можете выбрать демо-режим (он не требует регистрации) и гулять там по глаголам, '
    'все трогать руками и не бояться что-то сломать.<br> Давайте вместе развивать раздел переводов — '
    'это то место, где без помощи комьюнити нам одним не справиться!</div></details>'
)


def normalize_verb(value):
    return unicodedata.normalize('NFC', value).strip()


def parse_as_of(value):
    """Parse the ISO 8601 time Coverbe sends. Raises ValueError if unusable."""
    parsed = parse_datetime(value) if isinstance(value, str) else None
    if parsed is None or timezone.is_naive(parsed):
        raise ValueError('asOf must be an ISO 8601 time with a timezone')
    return parsed.astimezone(timezone.utc)


def _content(payload):
    return None if payload is None else json.loads(payload)


def store_article(verb, article, as_of):
    """Store an article, or its deletion (None), unless we hold a newer one."""
    verb = normalize_verb(verb)
    payload = None if article is None else json.dumps(dict(article, verb=verb), ensure_ascii=False)

    def update_older():
        older = CoverbeArticle.objects.filter(verb=verb, as_of__lt=as_of)
        stored = older.first()
        if stored is None:
            return 0
        fields = {'payload': payload, 'as_of': as_of}
        if _content(stored.payload) != _content(payload):
            fields['changed_at'] = as_of
        return older.update(**fields)

    if update_older():
        return True
    try:
        with transaction.atomic():
            CoverbeArticle.objects.create(
                verb=verb, payload=payload, as_of=as_of, changed_at=None if article is None else as_of)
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


def fetch_export():
    """Download every article from Coverbe. Raises RequestException or ValueError."""
    response = requests.get(
        settings.COVERBE_EXPORT_URL,
        headers={'Authorization': 'Bearer ' + settings.COVERBE_SYNC_SECRET},
        timeout=60)
    response.raise_for_status()
    return response.json()


def _select_articles(exported):
    """Return one article per verb, and the IDs left out.

    Coverbe accepts any text as an ID, so one odd ID must not stop the whole sync.
    """
    articles, skipped = {}, []
    # Properly written IDs come first and win over variants of the same verb
    for article in sorted(exported, key=_is_odd):
        try:
            verb = _check_article(article)
        except ValueError:
            verb = None
        if verb is None or verb in articles:
            skipped.append(article['verb'])
        else:
            articles[verb] = article
    return articles, skipped


def _is_odd(article):
    if not isinstance(article, dict) or not isinstance(article.get('verb'), str):
        raise ValueError('the export is malformed')
    return article['verb'] != normalize_verb(article['verb'])


def apply_export(data):
    """Bring all articles in line with a full export; pushes newer than it are kept.

    The export is validated first, because articles missing from it are deleted.
    """
    if not isinstance(data, dict) or not isinstance(data.get('articles'), list):
        raise ValueError('not an export')
    as_of = parse_as_of(data.get('asOf'))
    if len(data['articles']) != data.get('count'):
        raise ValueError('the export is incomplete')
    articles, skipped = _select_articles(data['articles'])
    if not articles:
        raise ValueError('the export is empty')

    with transaction.atomic():
        stored = sum(store_article(verb, article, as_of) for verb, article in articles.items())
        deleted = (CoverbeArticle.objects
                   .filter(payload__isnull=False, as_of__lt=as_of)
                   .exclude(verb__in=list(articles))
                   .update(payload=None, as_of=as_of, changed_at=as_of))
    return {'stored': stored, 'deleted': deleted, 'unchanged': len(articles) - stored, 'skipped': skipped}


def article_for_page(infinitive):
    """The article for a verb page, or the invitation to write one if there is none."""
    verb = normalize_verb(infinitive)
    payload = CoverbeArticle.objects.filter(verb=verb).values_list('payload', flat=True).first()
    if payload is not None:
        return json.loads(payload)
    encoded = base64.urlsafe_b64encode(verb.encode('utf-8')).decode('ascii').rstrip('=')
    return {
        'verb': verb,
        'moderationStatus': 'none',
        'comment': NO_ARTICLE_COMMENT.format(url='https://coverbe.web.app/' + encoded),
        'groups': [],
        'phrases': [],
        'idioms': [],
    }


def json_for_script(data):
    """Serialize for a <script> element: nothing in the data can close it."""
    text = json.dumps(data, ensure_ascii=False)
    for char in '<>&\u2028\u2029':
        text = text.replace(char, '\\u%04x' % ord(char))
    return mark_safe(text)
