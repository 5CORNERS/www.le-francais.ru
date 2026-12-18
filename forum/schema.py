# -*- coding: utf-8 -*-
from __future__ import unicode_literals

from collections import OrderedDict
import json
import os
import re
from html.parser import HTMLParser

from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from forum.reactions import prefetch_posts_reactions

IMAGE_EXTENSIONS = ('.jpg', '.jpeg', '.png', '.gif', '.webp', '.svg', '.bmp')

_BLOCK_TAGS = frozenset([
    'p', 'br', 'div', 'li', 'blockquote', 'pre', 'tr',
    'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'hr', 'details', 'summary',
])


def safe_jsonld_dumps(payload):
    """Serialize JSON-LD safely for embedding inside a <script> tag."""
    raw = json.dumps(payload, ensure_ascii=False)
    return (
        raw.replace('<', '\\u003c')
        .replace('>', '\\u003e')
        .replace('&', '\\u0026')
        .replace('\u2028', '\\u2028')
        .replace('\u2029', '\\u2029')
    )


def _format_iso_datetime(dt):
    if dt is None:
        return None
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt, timezone.utc)
    return dt.isoformat()


def _to_absolute_url(url_or_path, base_url):
    if not url_or_path:
        return None
    value = url_or_path.strip()
    if not value:
        return None
    lower = value.lower()
    if lower.startswith('data:') or lower.startswith('javascript:'):
        return None
    if lower.startswith('http://') or lower.startswith('https://'):
        return value
    if value.startswith('//'):
        return 'https:' + value
    if value.startswith('/'):
        return base_url + value
    return base_url + '/' + value


def _build_author_dict(user, base_url):
    username = ''
    if user is not None:
        username = user.get_username() or ''
    display_name = username or 'Anonymous'
    author = OrderedDict([
        ('@type', 'Person'),
        ('name', display_name),
    ])
    if username:
        try:
            user_path = reverse('pybb:user', args=[username])
            author['url'] = base_url + user_path
        except NoReverseMatch:
            pass
    return author


class _PostHtmlExtractor(HTMLParser):
    def __init__(self, base_url):
        super(_PostHtmlExtractor, self).__init__(convert_charrefs=True)
        self.base_url = base_url
        self._text_parts = []
        self.images = []
        self._seen_images = set()

    def _append_newline(self):
        if self._text_parts and not self._text_parts[-1].endswith('\n'):
            self._text_parts.append('\n')

    def _handle_img(self, attrs_dict):
        cls = attrs_dict.get('class') or ''
        if 'emojione' in cls.split():
            alt_text = (attrs_dict.get('alt') or attrs_dict.get('title') or '').strip()
            if alt_text:
                self._text_parts.append(alt_text)
            return
        abs_url = _to_absolute_url(attrs_dict.get('src'), self.base_url)
        if abs_url and abs_url not in self._seen_images:
            self._seen_images.add(abs_url)
            self.images.append(abs_url)

    def handle_starttag(self, tag, attrs):
        tag_lower = tag.lower()
        if tag_lower in _BLOCK_TAGS:
            self._append_newline()
        elif tag_lower == 'img':
            self._handle_img(dict(attrs))

    def handle_startendtag(self, tag, attrs):
        tag_lower = tag.lower()
        if tag_lower in _BLOCK_TAGS:
            self._append_newline()
        elif tag_lower == 'img':
            self._handle_img(dict(attrs))

    def handle_endtag(self, tag):
        if tag.lower() in _BLOCK_TAGS:
            self._append_newline()

    def handle_data(self, data):
        if data:
            self._text_parts.append(data)

    def get_text(self):
        joined = ''.join(self._text_parts)
        joined = re.sub(r'[ \t]+\n', '\n', joined)
        joined = re.sub(r'\n{3,}', '\n\n', joined)
        return joined.strip()


def extract_post_schema_content(post, base_url, fallback_text=None):
    """
    Extract plain text and absolute content image URLs from a forum Post.
    Emoji <img> tags (class="emojione") contribute their alt text rather than
    polluting the schema image list.
    """
    html_body = getattr(post, 'body_html', '') or ''
    extractor = _PostHtmlExtractor(base_url)
    extractor.feed(html_body)
    extractor.close()

    text = extractor.get_text()
    images = list(extractor.images)

    if not text and not images:
        if getattr(post, 'pk', None):
            attachment_names = []
            for attachment in post.attachments.all():
                file_name = getattr(attachment.file, 'name', '') or ''
                lower_name = file_name.lower()
                if lower_name.endswith(IMAGE_EXTENSIONS):
                    try:
                        att_url = _to_absolute_url(attachment.file.url, base_url)
                    except Exception:
                        att_url = None
                    if att_url and att_url not in images:
                        images.append(att_url)
                elif file_name:
                    attachment_names.append(os.path.basename(file_name))
            if attachment_names and not text:
                text = ', '.join(attachment_names)

        if not text and not images:
            raw_body = (getattr(post, 'body', '') or '').strip()
            if raw_body:
                text = raw_body
            elif fallback_text:
                text = fallback_text

    return text, images


def build_topic_discussion_jsonld(topic, post_list=None, page_obj=None, request=None):
    """
    Build a schema.org DiscussionForumPosting JSON-LD dict for a forum topic page.
    Returns None if the topic is missing, on moderation, or has no head post.
    """
    if topic is None or getattr(topic, 'on_moderation', False):
        return None

    host = request.get_host() if request is not None else 'www.le-francais.online'
    base_url = 'https://{}'.format(host)
    page_num = getattr(page_obj, 'number', None) or 1

    visible_posts = [p for p in (post_list or []) if not getattr(p, 'on_moderation', False)]

    if page_num == 1 and visible_posts:
        head = min(visible_posts, key=lambda p: (p.created, p.id))
    else:
        head = (
            topic.posts.filter(on_moderation=False)
            .select_related('user')
            .order_by('created', 'id')
            .first()
        )
    if head is None:
        return None

    replies = [p for p in visible_posts if p.id != head.id]
    prefetch_posts_reactions([head] + replies)

    topic_url = base_url + topic.get_absolute_url()
    headline = (topic.name or '').strip() or 'Topic #{}'.format(topic.pk)
    head_text, head_images = extract_post_schema_content(head, base_url, fallback_text=headline)

    date_published = _format_iso_datetime(head.created or topic.created)
    date_modified = _format_iso_datetime(head.updated or topic.updated or head.created or topic.created)

    reply_count = max((topic.post_count or 1) - 1, 0)
    view_count = max(topic.views or 0, 0)
    head_likes = len(getattr(head, '_prefetched_reactions', []))

    data = OrderedDict([
        ('@context', 'https://schema.org'),
        ('@type', 'DiscussionForumPosting'),
        ('@id', topic_url),
        ('url', topic_url),
        ('headline', headline),
        ('author', _build_author_dict(head.user, base_url)),
    ])
    if date_published:
        data['datePublished'] = date_published
    if date_modified:
        data['dateModified'] = date_modified
    if head_text:
        data['text'] = head_text
    if head_images:
        data['image'] = head_images[0] if len(head_images) == 1 else head_images

    data['interactionStatistic'] = [
        OrderedDict([
            ('@type', 'InteractionCounter'),
            ('interactionType', 'https://schema.org/CommentAction'),
            ('userInteractionCount', reply_count),
        ]),
        OrderedDict([
            ('@type', 'InteractionCounter'),
            ('interactionType', 'https://schema.org/ViewAction'),
            ('userInteractionCount', view_count),
        ]),
        OrderedDict([
            ('@type', 'InteractionCounter'),
            ('interactionType', 'https://schema.org/LikeAction'),
            ('userInteractionCount', head_likes),
        ]),
    ]

    comments = []
    for reply in replies:
        reply_text, reply_images = extract_post_schema_content(reply, base_url, fallback_text=None)
        if not reply_text and not reply_images:
            continue
        if page_num == 1:
            reply_url = '{}#post-{}'.format(topic_url, reply.id)
        else:
            reply_url = '{}?page={}#post-{}'.format(topic_url, page_num, reply.id)

        comment_node = OrderedDict([
            ('@type', 'Comment'),
            ('url', reply_url),
            ('author', _build_author_dict(reply.user, base_url)),
        ])
        reply_published = _format_iso_datetime(reply.created)
        if reply_published:
            comment_node['datePublished'] = reply_published
        if reply.updated:
            comment_node['dateModified'] = _format_iso_datetime(reply.updated)
        if reply_text:
            comment_node['text'] = reply_text
        if reply_images:
            comment_node['image'] = reply_images[0] if len(reply_images) == 1 else reply_images

        comment_node['interactionStatistic'] = OrderedDict([
            ('@type', 'InteractionCounter'),
            ('interactionType', 'https://schema.org/LikeAction'),
            ('userInteractionCount', len(getattr(reply, '_prefetched_reactions', []))),
        ])
        comments.append(comment_node)

    if comments:
        data['comment'] = comments

    return data
