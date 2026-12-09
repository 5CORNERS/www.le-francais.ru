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
    is_ru_host,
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

        self.assertTrue(is_ru_host('www.le-francais.ru'))
        self.assertTrue(is_ru_host('LE-FRANCAIS.RU:443'))
        self.assertFalse(is_ru_host('www.le-francais.online'))
        self.assertFalse(is_ru_host('hidden-refuge-27954.onrender.com'))

        req_online = self.rf.get('/', HTTP_HOST='WWW.LE-FRANCAIS.ONLINE:443')
        req_ru = self.rf.get('/', HTTP_HOST='www.le-francais.ru')
        req_other = self.rf.get('/', HTTP_HOST='hidden-refuge-27954.onrender.com')
        self.assertEqual(get_request_tld(req_online), 'online')
        self.assertEqual(get_request_tld(req_ru), 'ru')
        self.assertEqual(get_request_tld(req_other), 'online')
        self.assertEqual(get_request_tld(None), 'online')
        self.assertEqual(get_courses_base_url(req_online), 'https://courses.le-francais.online')
        self.assertEqual(get_courses_base_url(req_ru), 'https://courses.le-francais.ru')
        self.assertEqual(get_files_base_url(req_online), 'https://files.le-francais.online')
        self.assertEqual(get_files_base_url(req_ru), 'https://files.le-francais.ru')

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
        self.assertEqual(files_le_francais_url('/test.mp3'), 'https://files.le-francais.online/test.mp3')
        self.assertEqual(resp_online.cookies['sessionid']['domain'], '.le-francais.online')
        self.assertEqual(resp_online.cookies['old_sso']['domain'], '.le-francais.online')
        self.assertEqual(resp_online.cookies['old_sso']['max-age'], 0)
        self.assertIn('https://files.le-francais.online/a.mp3', resp_online.content.decode('utf-8'))

        req_ru = self.rf.get('/', HTTP_HOST='www.le-francais.ru')
        resp_ru = mw(req_ru)
        self.assertFalse(req_ru.is_online_domain)
        self.assertEqual(seen_files_url['inside'], 'https://files.le-francais.ru/test.mp3')
        self.assertEqual(files_le_francais_url('/test.mp3'), 'https://files.le-francais.online/test.mp3')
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
        self.assertEqual(redir['Location'], 'https://www.le-francais.online/test/')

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

    def test_middleware_rewrites_atom_feeds_and_resets_default_tld_to_online(self):
        atom_xml = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<feed xmlns="http://www.w3.org/2005/Atom">'
            '<link href="https://www.le-francais.ru/forum/feeds/topics/" rel="self"/>'
            '</feed>'
        )
        mw = DualDomainMiddleware(
            lambda _r: HttpResponse(atom_xml, content_type='application/atom+xml; charset=utf-8')
        )
        resp = mw(self.rf.get('/forum/feeds/topics/', HTTP_HOST='www.le-francais.online'))
        body = resp.content.decode('utf-8')
        self.assertIn('https://www.le-francais.online/forum/feeds/topics/', body)
        self.assertNotIn('www.le-francais.ru', body)
        self.assertEqual(get_request_tld(None), 'online')


import json
import re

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
        self.assertIn('Sitemap: https://www.le-francais.online/sitemap.xml', txt_online)
        self.assertNotIn('le-francais.ru', txt_online)

        req_ru = self.rf.get('/robots.txt', HTTP_HOST='www.le-francais.ru', secure=True)
        txt_ru = render_to_string('robots.txt', {'request': req_ru})
        self.assertIn('Host: https://www.le-francais.ru', txt_ru)
        self.assertIn('Sitemap: https://www.le-francais.ru/sitemap.xml', txt_ru)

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

    def test_robots_txt_unblocks_static_components_and_scopes_mediapartners(self):
        req_online = self.rf.get('/robots.txt', HTTP_HOST='www.le-francais.online', secure=True)
        txt_online = render_to_string('robots.txt', {'request': req_online})
        self.assertIn('Host: https://www.le-francais.online', txt_online)
        self.assertIn('Sitemap: https://www.le-francais.online/sitemap.xml', txt_online)
        self.assertNotIn('Disallow: /static/components/', txt_online)
        self.assertIn('User-agent: Mediapartners-Google', txt_online)
        self.assertIn('Disallow: /accounts/', txt_online)
        self.assertNotIn('le-francais.ru', txt_online)

    def test_wagtail_noindex_templates_use_ascii_quotes(self):
        wagtail_templates = [
            'home/templates/home/article_page.html',
            'home/templates/home/article_page_without_sightbar.html',
            'home/templates/home/default_page.html',
            'home/templates/home/lesson_page.html',
            'home/templates/home/page_with_sidebar.html',
            'home/templates/home/page_with_sidebar_without_right_sidebar.html',
            'home/templates/home/podcast_page.html',
        ]
        for tpl_path in wagtail_templates:
            with open(tpl_path, encoding='utf-8') as f:
                body = f.read()
            self.assertNotIn('\u201drobot', body, msg=tpl_path)
            self.assertNotIn('\u201dnoindex\u201d', body, msg=tpl_path)
            self.assertIn('<meta name="robots" content="noindex" />', body, msg=tpl_path)

    def test_seo_jsonld_partial_and_opengraph_blocks_are_valid(self):
        req_online = self.rf.get('/conjugaison/avoir/', HTTP_HOST='www.le-francais.online', secure=True)
        rendered = render_to_string('includes/seo_jsonld.html', {'request': req_online})
        match = re.search(
            r'<script type="application/ld\+json">\s*(\{.*\})\s*</script>',
            rendered,
            re.DOTALL,
        )
        self.assertIsNotNone(match)
        data = json.loads(match.group(1))
        self.assertEqual(data['@context'], 'https://schema.org')
        types = {node['@type'] for node in data['@graph']}
        self.assertEqual(types, {'EducationalOrganization', 'WebSite'})
        website = [n for n in data['@graph'] if n['@type'] == 'WebSite'][0]
        self.assertEqual(website['url'], 'https://www.le-francais.online/')
        self.assertEqual(
            website['potentialAction']['target'],
            'https://www.le-francais.online/search/?query={search_term_string}',
        )

        for tpl_path in ('home/templates/base.html', 'home/templates/forum.html'):
            with open(tpl_path, encoding='utf-8') as f:
                tpl = f.read()
            self.assertIn('property="og:url"', tpl, msg=tpl_path)
            self.assertIn('property="og:site_name"', tpl, msg=tpl_path)
            self.assertIn("include 'includes/seo_jsonld.html'", tpl, msg=tpl_path)

    def test_le_nombres_templates_have_canonical_and_valid_online_jsonld(self):
        req_online = self.rf.get('/le_nombres/', HTTP_HOST='www.le-francais.online', secure=True)
        req_online.user_agent = MagicMock(is_pc=True)
        for tpl_name in ('indexf18b.html', 'indexf18b_mobile.html'):
            rendered = render_to_string(tpl_name, {'request': req_online})
            self.assertIn(
                '<link rel="canonical" href="https://www.le-francais.online/le_nombres/"/>',
                rendered,
                msg=tpl_name,
            )
            self.assertNotIn('languageguide.org', rendered.lower(), msg=tpl_name)
            match = re.search(
                r'<script type="application/ld\+json">\s*(\{.*?\})\s*</script>',
                rendered,
                re.DOTALL,
            )
            self.assertIsNotNone(match, msg=tpl_name)
            data = json.loads(match.group(1))
            self.assertEqual(data['@type'], 'BreadcrumbList')
            self.assertEqual(
                data['itemListElement'][0]['item']['@id'],
                'https://www.le-francais.online/',
            )


import datetime
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from rest_framework.exceptions import AuthenticationFailed
from unittest.mock import MagicMock, mock_open, patch

from le_francais.context_processors import courses_base_url
from le_francais.courses_client import get_courses_packets, get_signed_token
from le_francais.domains import set_current_tld
from le_francais.permsissions import IsValidCourses
from le_francais_dictionary.utils import login_from_courses_token


class DualDomainSsoAndFrontendTests(SimpleTestCase):
    def setUp(self):
        self.rf = RequestFactory()
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.priv_pem = key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode('utf-8')
        self.pub_pem = key.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode('utf-8')

    @override_settings(DEBUG=False)
    def test_courses_base_url_context_processor_follows_request_tld(self):
        req_online = self.rf.get('/', HTTP_HOST='www.le-francais.online')
        req_ru = self.rf.get('/', HTTP_HOST='www.le-francais.ru')
        self.assertEqual(
            courses_base_url(req_online),
            {'COURSES_BASE_URL': 'https://courses.le-francais.online'},
        )
        self.assertEqual(
            courses_base_url(req_ru),
            {'COURSES_BASE_URL': 'https://courses.le-francais.ru'},
        )

    def test_is_valid_courses_accepts_both_ru_and_online_jwt_claims(self):
        perm = IsValidCourses()
        for iss, aud in [
            ('courses.le-francais.ru', 'www.le-francais.ru'),
            ('courses.le-francais.online', 'www.le-francais.online'),
        ]:
            tok = jwt.encode(
                {
                    'iss': iss,
                    'aud': aud,
                    'exp': datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=5),
                },
                self.priv_pem,
                algorithm='RS256',
            )
            req = self.rf.get('/api/auth/session/1/', HTTP_AUTHORIZATION='Bearer ' + tok)
            with patch('builtins.open', mock_open(read_data=self.pub_pem)):
                self.assertTrue(perm.has_permission(req, None))

        bad_iss_tok = jwt.encode(
            {
                'user_id': 42,
                'iss': 'evil.example.com',
                'aud': 'www.le-francais.online',
                'exp': datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=5),
            },
            self.priv_pem,
            algorithm='RS256',
        )
        req_bad = self.rf.get('/api/auth/session/1/', HTTP_AUTHORIZATION='Bearer ' + bad_iss_tok)
        with patch('builtins.open', mock_open(read_data=self.pub_pem)):
            with self.assertRaises(AuthenticationFailed):
                perm.has_permission(req_bad, None)

        missing_iss_tok = jwt.encode(
            {
                'aud': 'www.le-francais.online',
                'exp': datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=5),
            },
            self.priv_pem,
            algorithm='RS256',
        )
        req_missing_iss = self.rf.get('/api/auth/session/1/', HTTP_AUTHORIZATION='Bearer ' + missing_iss_tok)
        with patch('builtins.open', mock_open(read_data=self.pub_pem)):
            with self.assertRaises(AuthenticationFailed):
                perm.has_permission(req_missing_iss, None)

        embed_tok = jwt.encode(
            {
                'user_id': 42,
                'iss': 'courses.le-francais.online',
                'aud': 'www.le-francais.online',
                'exp': datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=5),
            },
            self.priv_pem,
            algorithm='RS256',
        )
        req_embed = self.rf.get('/dictionary/?token=' + embed_tok, HTTP_HOST='www.le-francais.online')
        fake_user = MagicMock(pk=42, is_authenticated=True)
        with patch('le_francais_dictionary.utils._courses_public_key', self.pub_pem), \
                patch('custom_user.models.User.objects.get', return_value=fake_user) as mock_user_get, \
                patch('django.contrib.auth.login'):
            self.assertEqual(login_from_courses_token(req_embed), fake_user)
            mock_user_get.assert_called_once_with(pk=42, is_active=True)

            mock_user_get.reset_mock()
            req_embed_bad = self.rf.get('/dictionary/?token=' + bad_iss_tok, HTTP_HOST='www.le-francais.online')
            self.assertIsNone(login_from_courses_token(req_embed_bad))
            mock_user_get.assert_not_called()

        with patch('builtins.open', mock_open(read_data=self.priv_pem)):
            out_tok = get_signed_token('courses.le-francais.online', tld='online')
        decoded = jwt.decode(
            out_tok,
            self.pub_pem,
            algorithms=['RS256'],
            issuer='www.le-francais.online',
            audience='courses.le-francais.online',
        )
        self.assertEqual(decoded['iss'], 'www.le-francais.online')

    def test_courses_client_thread_local_tld_and_get_courses_packets(self):
        set_current_tld('online')
        try:
            with patch('builtins.open', mock_open(read_data=self.priv_pem)):
                tl_tok = get_signed_token('courses.le-francais.online')
            tl_decoded = jwt.decode(
                tl_tok,
                self.pub_pem,
                algorithms=['RS256'],
                issuer='www.le-francais.online',
                audience='courses.le-francais.online',
            )
            self.assertEqual(tl_decoded['iss'], 'www.le-francais.online')
            self.assertEqual(tl_decoded['aud'], 'courses.le-francais.online')

            mock_resp = MagicMock()
            mock_resp.ok = True
            mock_resp.json.return_value = {'success': True, 'packets': [101, 202]}
            with patch('builtins.open', mock_open(read_data=self.priv_pem)), \
                    patch('le_francais.courses_client.requests.get', return_value=mock_resp) as mock_get:
                packets = get_courses_packets(7, 'courses.le-francais.ru')
            self.assertEqual(packets, [101, 202])
            mock_get.assert_called_once()
            called_url = mock_get.call_args[0][0]
            called_headers = mock_get.call_args[1]['headers']
            self.assertEqual(called_url, 'https://courses.le-francais.online/flashcards/api/7/packets/')
            self.assertTrue(called_headers['Authorization'].startswith('Bearer '))
            bearer_tok = called_headers['Authorization'].split(' ', 1)[1]
            pkt_decoded = jwt.decode(
                bearer_tok,
                self.pub_pem,
                algorithms=['RS256'],
                issuer='www.le-francais.online',
                audience='courses.le-francais.online',
            )
            self.assertEqual(pkt_decoded['iss'], 'www.le-francais.online')
            self.assertEqual(pkt_decoded['aud'], 'courses.le-francais.online')
        finally:
            set_current_tld('online')

        with patch('builtins.open', mock_open(read_data=self.priv_pem)):
            default_tok = get_signed_token('courses.le-francais.online')
        default_decoded = jwt.decode(
            default_tok,
            self.pub_pem,
            algorithms=['RS256'],
            issuer='www.le-francais.online',
            audience='courses.le-francais.online',
        )
        self.assertEqual(default_decoded['iss'], 'www.le-francais.online')

        with patch('builtins.open', mock_open(read_data=self.priv_pem)):
            ru_tok = get_signed_token('courses.le-francais.ru', tld='ru')
        ru_decoded = jwt.decode(
            ru_tok,
            self.pub_pem,
            algorithms=['RS256'],
            issuer='www.le-francais.ru',
            audience='courses.le-francais.ru',
        )
        self.assertEqual(ru_decoded['iss'], 'www.le-francais.ru')

    def test_silent_logout_learning_apps_and_lessons_js_support_online(self):
        logout_html = render_to_string(
            'account/silent_logout.html',
            {'COURSES_BASE_URL': 'https://courses.le-francais.online'},
        )
        self.assertIn("postMessage('logged_out', 'https://courses.le-francais.online')", logout_html)

        logout_default_html = render_to_string('account/silent_logout.html', {})
        self.assertIn("postMessage('logged_out', 'https://courses.le-francais.online')", logout_default_html)

        with open('home/templates/blocks/learning_apps_block.html', encoding='utf-8') as f:
            la_tpl = f.read()
        self.assertIn('files.le-francais.online', la_tpl)

        with open('home/static/js/lessons.js', encoding='utf-8') as f:
            lessons_js = f.read()
        with open('home/static/js/lessons.min.js', encoding='utf-8') as f:
            lessons_min = f.read()
        self.assertIn('files.le-francais.online', lessons_js)
        self.assertIn('files.le-francais.online', lessons_min)

    def test_oauth_buttons_render_google_and_facebook_without_ru_cloak(self):
        req_ru_geo = self.rf.get('/accounts/login/', HTTP_HOST='www.le-francais.online', secure=True)
        req_ru_geo.session = {'geoip': {'country_code': 'RU'}}
        html = render_to_string('account/oauth-buttons.html', {'request': req_ru_geo})
        self.assertIn('google-oauth-btn', html)
        self.assertIn('facebook-oauth-btn', html)
        self.assertNotIn('initScrollSync', html)
        self.assertNotIn('Evasion sync failed', html)

    def test_mass_mailer_unsubscribe_and_top_menu_use_online_brand(self):
        from mass_mailer.models import Profile
        p = Profile(key='12345678-1234-4123-8123-123456789abc')
        self.assertTrue(p.get_unsubscribe_url().startswith('https://www.le-francais.online/'))

        with open('home/templates/tags/top_menu.html', encoding='utf-8') as f:
            menu_tpl = f.read()
        self.assertIn('Le-Francais.online', menu_tpl)
        self.assertNotIn('Le-Francais.ru', menu_tpl)
        self.assertNotIn('Поддержать le-francais.ru', menu_tpl)

    def test_day_x_settings_email_and_brand_defaults(self):
        from le_francais.settings import base as base_settings
        from forum.reactions import BERET_SVG_TEMPLATE, REACTIONS

        self.assertEqual(base_settings.BASE_URL, 'https://www.le-francais.online')
        self.assertEqual(base_settings.ACCOUNT_DEFAULT_HTTP_PROTOCOL, 'https')
        self.assertEqual(base_settings.COURSES_BASE_URL, 'https://courses.le-francais.online')
        self.assertEqual(base_settings.CROSS_SITE_KEYS_DOMAINS['courses'], 'courses.le-francais.online')

        for path in (
            'mass_mailer/templates/mass_mailer/auto_messages/after_payment.html',
            'mass_mailer/templates/mass_mailer/auto_messages/after_payment.txt',
        ):
            with open(path, encoding='utf-8') as f:
                content = f.read()
            self.assertIn('https://www.le-francais.online/forum/topic/3139/', content, msg=path)
            self.assertNotIn('https://www.le-francais.ru', content, msg=path)

        for path in (
            'home/templates/pybb/mail_templates/quote_email_body-html.html',
            'home/templates/pybb/mail_templates/reply_email_body-html.html',
        ):
            with open(path, encoding='utf-8') as f:
                content = f.read()
            self.assertIn('на форуме le-francais.online', content, msg=path)
            self.assertNotIn('на форуме le-francais.ru', content, msg=path)

        self.assertEqual(REACTIONS['beret']['label'], 'Vive le-francais.online !')
        self.assertIn('Vive le-francais.online !', BERET_SVG_TEMPLATE)


class RenderProductionErrorHardeningTests(SimpleTestCase):
    def setUp(self):
        self.rf = RequestFactory()

    def test_server_email_safe_admin_handler_and_botocore_loggers(self):
        from le_francais.log import SafeAdminEmailHandler
        from le_francais.settings import base as base_settings

        self.assertEqual(base_settings.SERVER_EMAIL, base_settings.DEFAULT_FROM_EMAIL)
        self.assertNotIn('root@localhost', base_settings.SERVER_EMAIL)
        self.assertEqual(
            base_settings.LOGGING['handlers']['mail_admins']['class'],
            'le_francais.log.SafeAdminEmailHandler',
        )
        for logger_name in ('botocore', 'boto3', 'urllib3', 's3transfer'):
            cfg = base_settings.LOGGING['loggers'][logger_name]
            self.assertEqual(cfg['level'], 'WARNING', msg=logger_name)
            self.assertIs(cfg['propagate'], False, msg=logger_name)

        handler = SafeAdminEmailHandler()
        with patch('django.core.mail.mail_admins', side_effect=RuntimeError('SES rejected')):
            handler.send_mail('subject', 'message')

    @override_settings(DEBUG=False)
    def test_django_request_error_sends_single_admin_email_not_duplicate(self):
        import logging
        from le_francais.settings import base as base_settings

        django_logger_cfg = base_settings.LOGGING['loggers'].get('django')
        self.assertIsNotNone(django_logger_cfg)
        self.assertIs(django_logger_cfg.get('propagate'), False)
        self.assertIn('mail_admins', django_logger_cfg.get('handlers', []))

        with patch('le_francais.log.SafeAdminEmailHandler.send_mail') as mock_send_mail:
            logging.getLogger('django.request').error('Internal Server Error: /test/')
            self.assertEqual(mock_send_mail.call_count, 1)

            mock_send_mail.reset_mock()
            logging.getLogger('custom_app_test').error('App error')
            self.assertEqual(mock_send_mail.call_count, 1)

    def test_beret_reaction_notification_title_fits_field_max_length(self):
        from forum.reactions import REACTIONS
        from notifications.models import Notification, create_post_reaction_notification

        title_field = Notification._meta.get_field('title')
        self.assertEqual(title_field.max_length, 100)

        expected_title = 'Новая реакция на ваш пост: {}'.format(REACTIONS['beret']['label'])
        self.assertLessEqual(len(expected_title), title_field.max_length)

        fake_notification = MagicMock()
        fake_notification.LIKES = Notification.LIKES
        fake_instance = MagicMock()
        fake_instance.id = 123
        fake_instance.reaction_type = 'beret'
        fake_instance.active = True
        fake_instance.user = MagicMock()
        fake_instance.user.pybb_profile.avatar_url = 'https://www.le-francais.online/media/a.png'
        fake_instance.user.pybb_profile.get_display_name.return_value = 'Alice'
        fake_instance.post = MagicMock()
        fake_instance.post.user = MagicMock()
        fake_instance.post.get_absolute_url.return_value = '/forum/post/26952/'
        fake_instance.post.body = 'Bonjour'
        fake_instance.post.topic.get_absolute_url.return_value = '/forum/topic/1/'

        with patch('notifications.models.ContentType.objects.get_for_model', return_value=MagicMock()), \
                patch('notifications.models.NotificationImage.objects.get_or_create', return_value=(MagicMock(), False)), \
                patch('notifications.models.Notification.objects.get_or_create', return_value=(fake_notification, False)), \
                patch('notifications.models.clean_post', return_value='Bonjour'):
            create_post_reaction_notification(sender=None, instance=fake_instance)
            self.assertEqual(fake_notification.title, expected_title)
            self.assertLessEqual(len(fake_notification.title), 100)

            with patch('forum.reactions.get_reaction', return_value={'label': 'x' * 150, 'emoji': None, 'image': None}):
                create_post_reaction_notification(sender=None, instance=fake_instance)
                self.assertEqual(len(fake_notification.title), 100)

    def test_has_new_notifications_handles_get_gracefully_for_redirected_tabs(self):
        from django.contrib.auth.models import AnonymousUser
        from notifications.views import has_new_notifications

        req = self.rf.get('/api/has_new_notifications/', HTTP_HOST='www.le-francais.online')
        req.user = AnonymousUser()
        resp = has_new_notifications(req)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(json.loads(resp.content.decode('utf-8')), {'hasNewNotifications': False})

    def test_bot_probed_views_return_400_or_empty_instead_of_500(self):
        from django.contrib.auth.models import AnonymousUser
        from ads.views import _parse_creative_sizes
        from conjugation.utils import autocomplete_infinitive_levenshtein
        from custom_user.views import add_log_message
        from home.views import get_lesson_url

        req_get_lesson = self.rf.get('/api/get_lesson_url/')
        req_get_lesson.session = MagicMock(session_key=None)
        self.assertEqual(get_lesson_url(req_get_lesson).status_code, 400)

        req_post_lesson = self.rf.post('/api/get_lesson_url/', {})
        req_post_lesson.session = MagicMock(session_key=None)
        self.assertEqual(get_lesson_url(req_post_lesson).status_code, 400)

        for body in (
            b'',
            b'{',
            json.dumps({'message': 'test', 'type': 'invalid_type'}).encode('utf-8'),
        ):
            req_log = self.rf.post('/accounts/add-log-message/', data=body, content_type='application/json')
            req_log.user = AnonymousUser()
            req_log.session = MagicMock(session_key=None)
            resp_log = add_log_message(req_log)
            self.assertIsInstance(resp_log, HttpResponse)
            self.assertEqual(resp_log.status_code, 400)

        with patch('conjugation.models.Verb.objects.raw') as mock_raw:
            self.assertEqual(autocomplete_infinitive_levenshtein('w' * 260, False, 10), [])
            mock_raw.assert_not_called()

        parsed = _parse_creative_sizes(
            ['300x600:false&sizes=336x280:false', 'bad', 'abcx100:false', '300x250:false', 'nullx0:true'],
            500,
        )
        self.assertEqual(
            parsed,
            [
                {'width': None, 'height': 0, 'fluid': True},
                {'width': 300, 'height': 250, 'fluid': False},
            ],
        )

    def test_robots_txt_blocks_aggressive_crawlers_and_oauth_complete_endpoints(self):
        req_online = self.rf.get('/robots.txt', HTTP_HOST='www.le-francais.online', secure=True)
        txt = render_to_string('robots.txt', {'request': req_online})
        self.assertIn('Host: https://www.le-francais.online', txt)
        self.assertIn('Sitemap: https://www.le-francais.online/sitemap.xml', txt)
        self.assertIn('User-agent: Mediapartners-Google', txt)
        self.assertNotIn('Disallow: /static/components/', txt)
        self.assertNotIn('le-francais.ru', txt)

        for agent_block in (
            'User-agent: MJ12bot\nDisallow: /',
            'User-agent: AwarioBot\nDisallow: /',
            'User-agent: meta-externalagent',
            'User-agent: meta-webindexer',
            'User-agent: ClaudeBot\nCrawl-delay: 2',
        ):
            normalized = txt.replace('\r\n', '\n')
            self.assertIn(agent_block, normalized)

        star_section = txt.replace('\r\n', '\n').split('User-agent: *', 1)[1]
        self.assertIn('Disallow: /login/', star_section)
        self.assertIn('Disallow: /complete/', star_section)
        self.assertIn('Disallow: /disconnect/', star_section)

    @override_settings(STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
    def test_top_menu_auth_and_payment_links_use_nofollow_and_avoid_self_nesting(self):
        from django.contrib.auth.models import AnonymousUser

        with open('home/templates/tags/top_menu.html', encoding='utf-8') as f:
            menu_tpl = f.read()
        self.assertIn('rel="nofollow"', menu_tpl)

        req_login = self.rf.get('/accounts/login/', HTTP_HOST='www.le-francais.online', secure=True)
        req_login.user = AnonymousUser()
        req_login.site = None
        empty_qs = MagicMock()
        empty_qs.first.return_value = None
        with patch('wagtail.core.templatetags.wagtailcore_tags.Page.objects.filter', return_value=empty_qs):
            html_login = render_to_string('tags/top_menu.html', {'request': req_login, 'user': req_login.user})
            self.assertNotIn('?next=/accounts/login/', html_login)
            self.assertNotIn('next=/accounts/login/', html_login)
            self.assertIn('href="/accounts/login/"', html_login)
            self.assertIn('href="/accounts/signup/"', html_login)
            self.assertIn('rel="nofollow"', html_login)

            req_conj = self.rf.get('/conjugaison/avoir/', HTTP_HOST='www.le-francais.online', secure=True)
            req_conj.user = AnonymousUser()
            req_conj.site = None
            html_conj = render_to_string('tags/top_menu.html', {'request': req_conj, 'user': req_conj.user})
            self.assertIn('href="/accounts/login/?next=/conjugaison/avoir/"', html_conj)
            self.assertIn('href="/accounts/signup/?next=/conjugaison/avoir/"', html_conj)
            self.assertIn('next=/conjugaison/avoir/&', html_conj)
