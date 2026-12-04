# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import re
from django.contrib.sitemaps import views as sitemaps_views
from django.http import HttpResponse
from django.template.loader import render_to_string

from le_francais.domains import is_online_host

_SITEMAP_RU_RE = re.compile(r'https?://(?:www\.)?le-francais\.ru\b', re.IGNORECASE)


def _finalize_sitemap_response(request, response):
    if hasattr(response, 'render') and callable(response.render):
        response.render()
    if not is_online_host(request.get_host()):
        return response
    decoded = response.content.decode(response.charset or 'utf-8')
    rewritten = _SITEMAP_RU_RE.sub('https://www.le-francais.online', decoded)
    response.content = rewritten.encode(response.charset or 'utf-8')
    if response.has_header('Content-Length'):
        response['Content-Length'] = str(len(response.content))
    return response


def sitemap_index_view(request, sitemaps, **kwargs):
    response = sitemaps_views.index(request, sitemaps=sitemaps, **kwargs)
    return _finalize_sitemap_response(request, response)


def sitemap_section_view(request, sitemaps, section=None, **kwargs):
    response = sitemaps_views.sitemap(request, sitemaps=sitemaps, section=section, **kwargs)
    return _finalize_sitemap_response(request, response)


def static_sitemap_view(request):
    xml = render_to_string('static_sitemap.xml', {'request': request})
    response = HttpResponse(xml, content_type='application/xml')
    return _finalize_sitemap_response(request, response)
