# -*- coding: utf-8 -*-
from __future__ import unicode_literals

from django.http import HttpResponse, HttpResponseRedirect, StreamingHttpResponse
from django.test import RequestFactory, SimpleTestCase, override_settings

from le_francais.adapter import AccountAdapter
from le_francais.domains import (
    get_courses_base_url,
    get_files_base_url,
    get_request_tld,
    is_online_host,
    rewrite_ru_urls_for_online,
)
from le_francais.middleware import (
    DualDomainMiddleware,
    EnforceCustomDomainMiddleware,
    FrameMiddleware,
)


class DualDomainCoreTests(SimpleTestCase):
    def setUp(self):
        self.rf = RequestFactory()

    @override_settings(
        DEBUG=False,
        FILES_LE_FRANCAIS_HTTPS=True,
        FILES_LE_FRANCAIS_SITENAME='files.le-francais.ru',
    )
    def test_host_classification_handles_case_and_ports(self):
        self.assertTrue(is_online_host('www.le-francais.online'))
        self.assertTrue(is_online_host('WWW.LE-FRANCAIS.ONLINE:443'))
        self.assertTrue(is_online_host('le-francais.online:8000'))
        self.assertFalse(is_online_host('www.le-francais.ru'))
        self.assertFalse(is_online_host('hidden-refuge-27954.onrender.com'))

        req_online = self.rf.get('/', HTTP_HOST='WWW.LE-FRANCAIS.ONLINE:443')
        req_ru = self.rf.get('/', HTTP_HOST='www.le-francais.ru')
        self.assertEqual(get_request_tld(req_online), 'online')
        self.assertEqual(get_request_tld(req_ru), 'ru')
        self.assertEqual(get_request_tld(None), 'ru')
        self.assertEqual(get_courses_base_url(req_online), 'https://courses.le-francais.online')
        self.assertEqual(get_files_base_url(req_online), 'https://files.le-francais.online')

    def test_rewrite_subdomains_preserves_emails_pay_mail_and_eu(self):
        raw = (
            '<a href="https://www.le-francais.ru/grammaire/">G</a> '
            '<audio src="https://files.le-francais.ru/conjugaison/polly/a.mp3"></audio> '
            '<a href="//courses.le-francais.ru/unit/">C</a> '
            '<a href="https://video.le-francais.ru/media/1.m3u8">V</a> '
            '<a href="https://chat.le-francais.ru/">Chat</a> '
            '<a href="https://voting.le-francais.ru/">Vote</a> '
            '<a href="https://volontaire.le-francais.ru/">Vol</a> '
            'mailto:support@le-francais.ru mailto:ilia.dumov@mail.le-francais.ru '
            'user@www.le-francais.ru '
            'https://pay.le-francais.ru/?order=LF-1 '
            'https://mail.le-francais.ru/roundcube '
            'https://www.le-francais.eu/payments/'
        )
        rewritten = rewrite_ru_urls_for_online(raw)
        self.assertIn('https://www.le-francais.online/grammaire/', rewritten)
        self.assertIn('https://files.le-francais.online/conjugaison/polly/a.mp3', rewritten)
        self.assertIn('//courses.le-francais.online/unit/', rewritten)
        self.assertIn('https://video.le-francais.online/media/1.m3u8', rewritten)
        self.assertIn('https://chat.le-francais.online/', rewritten)
        self.assertIn('https://voting.le-francais.online/', rewritten)
        self.assertIn('https://volontaire.le-francais.online/', rewritten)
        self.assertIn('mailto:support@le-francais.ru', rewritten)
        self.assertIn('mailto:ilia.dumov@mail.le-francais.ru', rewritten)
        self.assertIn('user@www.le-francais.ru', rewritten)
        self.assertIn('https://pay.le-francais.ru/?order=LF-1', rewritten)
        self.assertIn('https://mail.le-francais.ru/roundcube', rewritten)
        self.assertIn('https://www.le-francais.eu/payments/', rewritten)

    @override_settings(
        FILES_LE_FRANCAIS_HTTPS=True,
        FILES_LE_FRANCAIS_SITENAME='files.le-francais.ru',
    )
    def test_middleware_rewrites_cookies_and_delete_cookie_on_online_only(self):
        from home.utils import files_le_francais_url
        seen_files_url = {}

        def get_response(request):
            seen_files_url['inside'] = files_le_francais_url('/test.mp3')
            resp = HttpResponse(
                '<a href="https://files.le-francais.ru/a.mp3">mp3</a>',
                content_type='text/html; charset=utf-8',
            )
            resp.set_cookie('sessionid', 'abc', domain='.le-francais.ru')
            resp.delete_cookie('old_sso', domain='.le-francais.ru')
            return resp

        mw = DualDomainMiddleware(get_response)

        req_online = self.rf.get('/', HTTP_HOST='www.le-francais.online')
        resp_online = mw(req_online)
        self.assertTrue(req_online.is_online_domain)
        self.assertEqual(seen_files_url['inside'], 'https://files.le-francais.online/test.mp3')
        self.assertEqual(files_le_francais_url('/test.mp3'), 'https://files.le-francais.ru/test.mp3')
        self.assertEqual(resp_online.cookies['sessionid']['domain'], '.le-francais.online')
        self.assertEqual(resp_online.cookies['old_sso']['domain'], '.le-francais.online')
        self.assertEqual(resp_online.cookies['old_sso']['max-age'], 0)
        self.assertIn('https://files.le-francais.online/a.mp3', resp_online.content.decode('utf-8'))

        req_ru = self.rf.get('/', HTTP_HOST='www.le-francais.ru')
        resp_ru = mw(req_ru)
        self.assertFalse(req_ru.is_online_domain)
        self.assertEqual(resp_ru.cookies['sessionid']['domain'], '.le-francais.ru')
        self.assertIn('https://files.le-francais.ru/a.mp3', resp_ru.content.decode('utf-8'))

    def test_middleware_skips_streaming_and_binary_responses_safely(self):
        chunks = [b'https://files.le-francais.ru/raw.mp3']

        def get_streaming(_request):
            resp = StreamingHttpResponse(iter(chunks), content_type='audio/mpeg')
            resp.set_cookie('sessionid', 'xyz', domain='.le-francais.ru')
            return resp

        mw = DualDomainMiddleware(get_streaming)
        req = self.rf.get('/audio.mp3', HTTP_HOST='www.le-francais.online')
        resp = mw(req)
        self.assertEqual(resp.cookies['sessionid']['domain'], '.le-francais.online')
        self.assertEqual(b''.join(resp.streaming_content), b'https://files.le-francais.ru/raw.mp3')

        def get_redirect(_request):
            resp = HttpResponseRedirect('/login/')
            resp.set_cookie('sessionid', 'redir', domain='.le-francais.ru')
            return resp

        mw_redirect = DualDomainMiddleware(get_redirect)
        resp_redir = mw_redirect(self.rf.get('/', HTTP_HOST='www.le-francais.online'))
        self.assertEqual(resp_redir.status_code, 302)
        self.assertEqual(resp_redir.cookies['sessionid']['domain'], '.le-francais.online')

    @override_settings(DEBUG=False)
    def test_enforce_custom_domain_and_frame_middleware_support_online(self):
        enforce = EnforceCustomDomainMiddleware(lambda _r: HttpResponse('ok'))
        self.assertEqual(
            enforce(self.rf.get('/test/', HTTP_HOST='www.le-francais.online')).status_code,
            200,
        )
        self.assertEqual(
            enforce(self.rf.get('/test/', HTTP_HOST='WWW.LE-FRANCAIS.ONLINE:443')).status_code,
            200,
        )
        redir = enforce(self.rf.get('/test/', HTTP_HOST='hidden-refuge-27954.onrender.com'))
        self.assertEqual(redir.status_code, 301)

        def inner(req):
            req.is_online_domain = is_online_host(req.get_host())
            return HttpResponse('framed')

        frame = FrameMiddleware(inner)
        resp_online = frame(self.rf.get('/', HTTP_HOST='www.le-francais.online'))
        self.assertEqual(
            resp_online['Content-Security-Policy'],
            "frame-ancestors 'self' https://courses.le-francais.online",
        )
        resp_ru = frame(self.rf.get('/', HTTP_HOST='www.le-francais.ru'))
        self.assertEqual(
            resp_ru['Content-Security-Policy'],
            "frame-ancestors 'self' https://courses.le-francais.ru",
        )

        adapter = AccountAdapter()
        self.assertTrue(adapter.is_safe_url('https://courses.le-francais.online/dashboard/'))
        self.assertTrue(adapter.is_safe_url('https://www.le-francais.online/'))


from django.template.loader import render_to_string
from django.template.response import TemplateResponse
from le_francais.sitemaps import _finalize_sitemap_response


class DualDomainSeoAndAdsTests(SimpleTestCase):
    def setUp(self):
        self.rf = RequestFactory()

    def test_robots_txt_uses_request_host(self):
        req_online = self.rf.get('/robots.txt', HTTP_HOST='www.le-francais.online', secure=True)
        txt_online = render_to_string('robots.txt', {'request': req_online})
        self.assertIn('Host: https://www.le-francais.online', txt_online)
        self.assertIn('sitemap: https://www.le-francais.online/sitemap.xml', txt_online)
        self.assertNotIn('le-francais.ru', txt_online)

        req_ru = self.rf.get('/robots.txt', HTTP_HOST='www.le-francais.ru', secure=True)
        txt_ru = render_to_string('robots.txt', {'request': req_ru})
        self.assertIn('Host: https://www.le-francais.ru', txt_ru)
        self.assertIn('sitemap: https://www.le-francais.ru/sitemap.xml', txt_ru)

    def test_sitemap_response_helper_rewrites_online_xml_without_touching_ru(self):
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<urlset><url><loc>http://www.le-francais.ru/conjugaison/avoir/</loc></url>'
            '<url><loc>https://www.le-francais.ru/grammaire/articles/</loc></url></urlset>'
        )
        req_online = self.rf.get('/sitemap-wagtail.xml', HTTP_HOST='www.le-francais.online', secure=True)
        resp_online = _finalize_sitemap_response(req_online, HttpResponse(xml, content_type='application/xml'))
        body_online = resp_online.content.decode('utf-8')
        self.assertIn('<loc>https://www.le-francais.online/conjugaison/avoir/</loc>', body_online)
        self.assertIn('<loc>https://www.le-francais.online/grammaire/articles/</loc>', body_online)
        self.assertNotIn('le-francais.ru', body_online)

        req_ru = self.rf.get('/sitemap-wagtail.xml', HTTP_HOST='www.le-francais.ru', secure=True)
        resp_ru = _finalize_sitemap_response(req_ru, HttpResponse(xml, content_type='application/xml'))
        self.assertIn('https://www.le-francais.ru/grammaire/articles/', resp_ru.content.decode('utf-8'))

    def test_adfinity_tag_switches_to_2789_on_online(self):
        with open('home/templates/base.html', encoding='utf-8') as f:
            base_tpl = f.read()
        with open('home/templates/forum.html', encoding='utf-8') as f:
            forum_tpl = f.read()
        self.assertIn('https://cdn.adfinity.pro/code/2789/adfinity.js', base_tpl)
        self.assertIn('https://cdn.adfinity.pro/code/le-francais.ru/adfinity.js', base_tpl)
        self.assertIn('https://cdn.adfinity.pro/code/2789/adfinity.js', forum_tpl)
        self.assertIn('https://cdn.adfinity.pro/code/le-francais.ru/adfinity.js', forum_tpl)

        with open('home/templates/pybb/topic.html', encoding='utf-8') as f:
            topic_tpl = f.read()
        self.assertNotIn('href="https://www.le-francais.ru{{', topic_tpl)
        self.assertIn('https://{{ request.get_host }}{{ topic.get_absolute_url }}', topic_tpl)
