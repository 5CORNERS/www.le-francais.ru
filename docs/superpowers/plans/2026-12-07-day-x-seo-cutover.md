# Day X SEO Cutover (`www.le-francais.ru` -> `www.le-francais.online`) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Promote `www.le-francais.online` to the primary canonical domain with zero SEO weight loss by fixing audited rendering/meta/schema/cross-domain bugs, flipping primary defaults across `le-francais`, `courses-le-francais`, and `le-francais-eu`, opening `.online` to search crawlers, and enabling single-hop `1:1` `301` redirects from `.le-francais.ru` while exempting Let's Encrypt ACME and POST/Bearer webhooks.

**Architecture:** Deploy and verify all code, SEO, OpenGraph, Schema.org JSON-LD, OAuth uncloaking, and flashcard fixes across Render and Hestia while `.ru` continues serving normally (`DualDomainMiddleware` keeps both TLDs operational during the deploy window). Then execute an atomic edge + database cutover: flip FirstVDS `online-gate-map.conf` to `"open"`, remove the temporary `X-Robots-Tag` from `files.le-francais.online`, add `X-Robots-Tag: noindex, nofollow` on `video.le-francais.*` in Orange Pi Caddy, update single-row `django_site` and `wagtailcore_site` records in PostgreSQL, and reload `.ru` Nginx vhosts with single-hop `location /` `301` redirects plus `:443` POST/Bearer webhook exemptions before submitting Google Search Console Change of Address and Google AdSense review.

**Tech Stack:**
- `le-francais`: Django 1.11.29 / Wagtail 2.1 / Python 3.7.16 (production builds via Docker `Dockerfile` with Heroku-based builder on Render `srv-cg4vrp7dvk4n2c1ivpig`, branch `render`; local Windows development/tests run via Micromamba `tools\bin\micromamba.exe run -p tools\env python`).
- `courses-le-francais`: Django 5.x / Wagtail 6.x / Python 3.12+ on Render (`srv-cu2j245ds78s73dtts20`, branch `master`).
- `le-francais-eu`: Static HTML/JS on Oracle Cloud Hestia (`<hestia-ip>`, `/home/le-francais/web/le-francais.eu/public_html`).
- Edge & Media: FirstVDS (`<ssh-user>@<firstvds-ip>`, ISPmanager 6 + Nginx 1.26.3), Orange Pi (`<ssh-user>@<orange-pi-ip>:<ssh-port>`, Caddy + Docker `myvideosite` + Rocket.Chat).

**Spec:** `C:\Users\anton\PycharmProjects\le-francais\docs\superpowers\specs\2026-12-07-day-x-seo-cutover-design.md`

## Global Constraints

- `le-francais` code must remain strictly Python 3.7.16 compatible (no `:=`, no `match/case`, no positional-only `/`).
- Never run `python` directly on Windows in `le-francais` — always invoke via `$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"; tools\bin\micromamba.exe run -p tools\env python ...`.
- Never run `manage.py test` or `manage.py migrate` on a clean local DB in `le-francais`; run `SimpleTestCase` suites via Micromamba `django.setup()` + `unittest.TextTestRunner`.
- Never insert a second `wagtailcore_site` row in Wagtail 2.1 (`COUNT(*)` must remain `1`); update the single `is_default_site = TRUE` row in place.
- Never alter existing URL shapes, trailing slashes, or `/forum/topic/<pk>/?page=1` canonical patterns during the domain move.
- Keep `<meta name="robots" content="noindex">` in `courses-le-francais\courses\templates\courses\base.html:9` untouched during Day X.
- Never edit compiled `.css` or `.min.js` directly in `C:\Users\anton\WebstormProjects\le-francais-eu` (only edit `.html` source files with CRLF line endings).
- Never stage or commit git changes without explicit user instruction (`AGENTS.md:172`); never stage `myvideosite\docker-compose.yml`.
- All local commands must use Windows PowerShell 5.1 syntax (`;`, `$LASTEXITCODE`, `curl.exe`, backslashes `\` for local paths). All Linux Nginx/Caddy configs uploaded via `scp` must use UTF-8 (no BOM) and LF (`\n`) line endings, and backups must be placed in `/root/dayX-backup/` (never inside `/etc/nginx/conf.d/` or `/etc/nginx/vhosts-resources/`).

## Review Focus

1. **Multi-hop redirect chain on bare HTTP `.ru` (`http://le-francais.ru/conjugaison/avoir/?test=1`):** Must redirect in `1` single hop directly to `https://www.le-francais.online/conjugaison/avoir/?test=1` (never `http://.ru` -> `https://.ru` -> `https://www..ru` -> `.online`). Pinned by `curl.exe` `num_redirects=1` check in Task 8 Step 1.
2. **T-Bank / Audio PHP `POST` webhooks and RS256 `Authorization: Bearer` APIs on `.ru` after `301` cutover:** `POST /tinkoff/notification/`, `POST /api/listen/`, `POST /api/auth/*`, `POST /dictionary/api/*` on `www.le-francais.ru` and `POST /payments/webhook/tbank/`, `GET /flashcards/*` on `courses.le-francais.ru` must proxy directly without returning `301` (preventing `POST` -> `GET` downgrade and Bearer header stripping). Pinned by dual-domain tests in Tasks 2–3 and external `POST` non-`301` checks in Task 8 Step 1.
3. **Let's Encrypt HTTP-01 renewal on `.ru` domains (`http://le-francais.ru/.well-known/acme-challenge/ping`):** Must be served locally by ISPmanager's `vhosts-includes/letsencrypt.conf` (returning `404` for a nonexistent token, NOT `301`) so `.ru` SSL certificates auto-renew for 12+ months of `301` redirects. Pinned by placing `return 301` inside `location / {}` in Task 7 and testing ACME non-`301` in Task 8 Step 1.
4. **Malformed JSON-LD when page host/title/JSON contains special characters:** `home\templates\includes\seo_jsonld.html` and `le_nombres` JSON-LD must always parse cleanly with `json.loads(...)`. Pinned by `json.loads` unit tests in Task 1 Step 1.
5. **Credentialed Flashcards Vue `app.js` XHR fallback in `courses-le-francais`:** `flash_cards_table_block.html` without `data-base-url` falls back to `https://www.le-francais.ru/` and fails CORS on `301`. Pinned by template render + `words_count_for_review` unit tests in Task 3 Step 1.

---

### Task 1: `le-francais` SEO Rendering Fixes, OpenGraph Meta Tags & Schema.org JSON-LD

**Files:**
- Create: `C:\Users\anton\PycharmProjects\le-francais\home\templates\includes\seo_jsonld.html`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\templates\robots.txt:1-18`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\templates\home\article_page.html:27-33`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\templates\home\default_page.html:1-10`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\templates\home\lesson_page.html:193-200`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\templates\home\page_with_sidebar.html:15-22`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\templates\home\page_with_sidebar_without_right_sidebar.html:15-22`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\templates\home\podcast_page.html:15-22`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\templates\home\article_page_without_sightbar.html:26-29`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\templates\base.html:110-122`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\templates\forum.html:78-92`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\le_nombres\templates\indexf18b.html:87-102`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\le_nombres\templates\indexf18b_mobile.html:48-63`
- Test: `C:\Users\anton\PycharmProjects\le-francais\home\test_dual_domain.py`

**Interfaces:**
- Consumes: `get_full_path` and `split_canonical` template tags from `home\templatetags\site_tags.py`; `request.get_host` on Django `HttpRequest`.
- Produces: Reusable `includes\seo_jsonld.html` partial (`@graph` with `EducationalOrganization` + `WebSite`), overrideable `{% block opengraph %}` & `{% block structured_data %}` blocks in `base.html` and `forum.html`, valid ASCII `<meta name="robots" content="noindex" />` across all 7 Wagtail page templates, unblocked `/static/components/` + `Mediapartners-Google` directives in `robots.txt`, and `.online`-ready `le_nombres` canonical + JSON-LD.

- [ ] **Step 1: Add failing SEO unit tests to `home\test_dual_domain.py`**

Append the following test methods to `DualDomainSeoAndAdsTests` in `C:\Users\anton\PycharmProjects\le-francais\home\test_dual_domain.py` (and update `test_robots_txt_uses_request_host` to expect capitalized `Sitemap:`):

```python
import json
import re
```

Inside `DualDomainSeoAndAdsTests`:

```python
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
```

- [ ] **Step 2: Run the new tests to verify they fail**

Run in PowerShell from `C:\Users\anton\PycharmProjects\le-francais`:
```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
tools\bin\micromamba.exe run -p tools\env python -c "import os, unittest, django; os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'le_francais.settings.dev'); django.setup(); suite = unittest.defaultTestLoader.loadTestsFromName('home.test_dual_domain.DualDomainSeoAndAdsTests'); res = unittest.TextTestRunner(verbosity=2).run(suite); raise SystemExit(0 if res.wasSuccessful() else 1)"
```
Expected: FAIL (`Disallow: /static/components/` still present, curly quotes found, `includes/seo_jsonld.html` TemplateDoesNotExist, `languageguide.org` found).

- [ ] **Step 3: Update `home\templates\robots.txt`**

Replace contents of `C:\Users\anton\PycharmProjects\le-francais\home\templates\robots.txt`:
```text
User-agent: Mediapartners-Google
Disallow: /accounts/
Disallow: /comments
Disallow: /payments/
Disallow: /old_site/
Disallow: /conjugation/
Disallow: /conjugaison/polly/
Disallow: /conjugaison/verbs_autocomplete/
Allow: /

User-agent: *
Disallow: /lecons/bibliotheque/resumes/
Disallow: /lecons/futur/
Disallow: /old_site/
Disallow: /accounts/
Disallow: /forum/post/
Disallow: /forum/users/
Disallow: /comments
Disallow: /conjugation/
Disallow: /payments/
Disallow: /conjugaison/polly/
Disallow: /conjugaison/verbs_autocomplete/
Disallow: /home/lesson-transcript-prototype/

Host: https://{{ request.get_host }}

Sitemap: https://{{ request.get_host }}/sitemap.xml
```

- [ ] **Step 4: Fix Unicode curly quotes in all 7 Wagtail templates**

In each of:
- `C:\Users\anton\PycharmProjects\le-francais\home\templates\home\article_page.html:30`
- `C:\Users\anton\PycharmProjects\le-francais\home\templates\home\default_page.html:5`
- `C:\Users\anton\PycharmProjects\le-francais\home\templates\home\lesson_page.html:196`
- `C:\Users\anton\PycharmProjects\le-francais\home\templates\home\page_with_sidebar.html:18`
- `C:\Users\anton\PycharmProjects\le-francais\home\templates\home\page_with_sidebar_without_right_sidebar.html:18`
- `C:\Users\anton\PycharmProjects\le-francais\home\templates\home\podcast_page.html:18`

Replace:
```django
{% if not self.show_in_sitemap %}<meta name=”robots” content=”noindex” />{% endif %}
```
with:
```django
{% if not self.show_in_sitemap %}<meta name="robots" content="noindex" />{% endif %}
```

And in `C:\Users\anton\PycharmProjects\le-francais\home\templates\home\article_page_without_sightbar.html:26-29`, add the missing guard inside `{% block meta %}`:
```django
{% block meta %}
    <meta name="nav-root-id" content="{{ self.get_nav_root.id }}">
    <meta name="page-id" content="{{ self.id }}">
    {% if not self.show_in_sitemap %}<meta name="robots" content="noindex" />{% endif %}
{% endblock %}
```

- [ ] **Step 5: Create `home\templates\includes\seo_jsonld.html` and wire OpenGraph + JSON-LD into `base.html` and `forum.html`**

Create `C:\Users\anton\PycharmProjects\le-francais\home\templates\includes\seo_jsonld.html`:
```django
{% load static %}
<script type="application/ld+json">
{
  "@context": "https://schema.org",
  "@graph": [
    {
      "@type": "EducationalOrganization",
      "@id": "https://{{ request.get_host }}/#organization",
      "name": "Le-Francais.online",
      "alternateName": "Le-Francais",
      "url": "https://{{ request.get_host }}/",
      "logo": {
        "@type": "ImageObject",
        "url": "https://{{ request.get_host }}{% static 'images/cat_logo.png' %}"
      },
      "sameAs": [
        "https://vk.com/le_francais_ru",
        "https://www.facebook.com/groups/lefrancais.ru/",
        "https://t.me/le_francais",
        "https://twitter.com/le_francais_ru",
        "https://www.youtube.com/channel/UCX2cAgrJEcOJH24xOBnMoiw"
      ]
    },
    {
      "@type": "WebSite",
      "@id": "https://{{ request.get_host }}/#website",
      "url": "https://{{ request.get_host }}/",
      "name": "Le-Francais.online",
      "inLanguage": "ru",
      "publisher": {
        "@id": "https://{{ request.get_host }}/#organization"
      },
      "potentialAction": {
        "@type": "SearchAction",
        "target": "https://{{ request.get_host }}/search/?query={search_term_string}",
        "query-input": "required name=search_term_string"
      }
    }
  ]
}
</script>
```

In `C:\Users\anton\PycharmProjects\le-francais\home\templates\base.html` directly after line 113 (`{% block canonical %}...{% endblock %}`), add:
```django
    {% block opengraph %}
    <meta property="og:type" content="{% block og_type %}website{% endblock %}"/>
    <meta property="og:site_name" content="Le-Francais.online"/>
    <meta property="og:locale" content="ru_RU"/>
    <meta property="og:url" content="{% block og_url %}{% split_canonical full_path %}{% endblock %}"/>
    <meta property="og:title" content="{% block og_title %}{% if self.seo_title %}{{ self.seo_title }}{% elif self.title %}{{ self.title }}{% else %}Французский язык{% endif %}{% endblock %}"/>
    <meta property="og:description" content="{% block og_description %}{% if self.search_description %}{{ self.search_description }}{% endif %}{% endblock %}"/>
    <meta property="og:image" content="{% block og_image %}https://{{ request.get_host }}{% static 'favicon/android-chrome-192x192.png' %}{% endblock %}"/>
    {% endblock %}
    {% block structured_data %}{% include 'includes/seo_jsonld.html' %}{% endblock %}
```

In `C:\Users\anton\PycharmProjects\le-francais\home\templates\forum.html` directly after line 81 (`{% block canonical %}...{% endblock %}`), add:
```django
	{% block opengraph %}
	<meta property="og:type" content="{% block og_type %}website{% endblock %}"/>
	<meta property="og:site_name" content="Le-Francais.online"/>
	<meta property="og:locale" content="ru_RU"/>
	<meta property="og:url" content="{% block og_url %}{% split_canonical full_path %}{% endblock %}"/>
	<meta property="og:title" content="{% block og_title %}Французский язык - Форум{% endblock %}"/>
	<meta property="og:description" content="{% block og_description %}{% endblock %}"/>
	<meta property="og:image" content="{% block og_image %}https://{{ request.get_host }}{% static 'favicon/android-chrome-192x192.png' %}{% endblock %}"/>
	{% endblock %}
	{% block structured_data %}{% include 'includes/seo_jsonld.html' %}{% endblock %}
```

- [ ] **Step 6: Fix `le_nombres` canonical & JSON-LD in `indexf18b.html` and `indexf18b_mobile.html`**

In both `C:\Users\anton\PycharmProjects\le-francais\le_nombres\templates\indexf18b.html:87-101` and `C:\Users\anton\PycharmProjects\le-francais\le_nombres\templates\indexf18b_mobile.html:48-62`, replace the `<title>` and `<script type="application/ld+json">` block with:
```django
    <title>Французские числительные — Le-Francais.online</title>
    <meta http-equiv="Content-Type" content="text/html; charset=utf-8"/>
    <meta http-equiv="content-language" content="ru"/>
    <link rel="canonical" href="https://{{ request.get_host }}{{ request.path }}"/>

    <link href="{% static 'css/new_tabs4.min.css' %}" rel="stylesheet" type="text/css"/>
    <meta name="description"
          content="Наведите курсор на число, чтобы услышать произношение на французском языке, и проверьте себя в режиме викторины."/>
    <script type="application/ld+json">
    {
      "@context": "https://schema.org",
      "@type": "BreadcrumbList",
      "itemListElement": [
        {
          "@type": "ListItem",
          "position": 1,
          "item": {
            "@id": "https://{{ request.get_host }}/",
            "name": "Le-Francais.online"
          }
        },
        {
          "@type": "ListItem",
          "position": 2,
          "item": {
            "@id": "https://{{ request.get_host }}/le_nombres/",
            "name": "Французские числительные"
          }
        }
      ]
    }
    </script>
```

- [ ] **Step 7: Run `DualDomainSeoAndAdsTests` and `manage.py check`**

Run in PowerShell from `C:\Users\anton\PycharmProjects\le-francais`:
```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
tools\bin\micromamba.exe run -p tools\env python -c "import os, unittest, django; os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'le_francais.settings.dev'); django.setup(); suite = unittest.defaultTestLoader.loadTestsFromName('home.test_dual_domain'); res = unittest.TextTestRunner(verbosity=2).run(suite); raise SystemExit(0 if res.wasSuccessful() else 1)"
if ($LASTEXITCODE -ne 0) { throw "unit tests failed" }
tools\bin\micromamba.exe run -p tools\env python manage.py check
```
Expected: All `home.test_dual_domain` tests PASS and `System check identified no issues (0 silenced).`

- [ ] **Step 8: Commit Task 1 (only when executing on feature branch `feat/day-x-seo-cutover` after user approval)**

```powershell
git add home\templates\robots.txt home\templates\includes\seo_jsonld.html home\templates\base.html home\templates\forum.html home\templates\home\article_page.html home\templates\home\article_page_without_sightbar.html home\templates\home\default_page.html home\templates\home\lesson_page.html home\templates\home\page_with_sidebar.html home\templates\home\page_with_sidebar_without_right_sidebar.html home\templates\home\podcast_page.html le_nombres\templates\indexf18b.html le_nombres\templates\indexf18b_mobile.html home\test_dual_domain.py
git commit -m "seo: fix robots.txt render block, Wagtail noindex quotes, OpenGraph and Schema.org JSON-LD"
```

---

### Task 2: `le-francais` Primary-Domain Default Flip, Atom Feed Rewrite, HTTPS Emails, OAuth Uncloaking & Brand Copy

**Files:**
- Modify: `C:\Users\anton\PycharmProjects\le-francais\le_francais\domains.py:34-77`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\le_francais\middleware.py:151-215`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\le_francais\settings\base.py:420-436, 677-692`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\templates\account\silent_logout.html:4-7`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\templates\account\oauth-buttons.html:28-116`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\mass_mailer\models.py:80-83, 950-952`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\mass_mailer\templates\auto_messages\after_payment.html`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\mass_mailer\templates\auto_messages\after_payment.txt`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\notifications\models.py:421-430, 644-646`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\le_francais_dictionary\notifications.py:12-16`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\forum\utils.py:72-79`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\src\pybbm\pybb\subscription.py:30-34, 48-58`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\templates\tags\top_menu.html:8-11, 75-77`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\conjugation\templates\conjugation\_base.html:10-14`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\conjugation\templates\conjugation\index.html:1-8`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\templates\404.html:12-18`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\templates\410.html:12-18`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\templates\pybb\post_template.html:242-248`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\forum\reactions.py:58-76`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\static\js\forum-reactions.js:26-44`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\templates\pybb\mail_templates\quote_email_body-html.html:8-12`
- Modify: `C:\Users\anton\PycharmProjects\le-francais\home\templates\pybb\mail_templates\reply_email_body-html.html:8-12`
- Test: `C:\Users\anton\PycharmProjects\le-francais\home\test_dual_domain.py`

**Interfaces:**
- Consumes: `le_francais\domains.py` and `DualDomainMiddleware` from Phase 1.
- Produces: `is_ru_host(host)` helper; `'online'` as default TLD outside an explicit `.ru` request; `DualDomainMiddleware.REWRITABLE_CONTENT_TYPES = ('text/html', 'application/json', 'application/atom+xml')`; `EnforceCustomDomainMiddleware` redirecting `*.onrender.com` -> `https://www.le-francais.online<path>`; SSR-rendered Google & Facebook OAuth buttons without RU mousemove evasion; HTTPS `.online` notification/unsubscribe URLs.

- [ ] **Step 1: Update and add failing tests in `home\test_dual_domain.py`**

Update the `'ru'` default expectations in `home\test_dual_domain.py` (`line 42`: `get_request_tld(None) == 'online'`; `line 100`: `files_le_francais_url('/test.mp3') == 'https://files.le-francais.online/test.mp3'`; `line 149`: `redir['Location'] == 'https://www.le-francais.online/test/'`; `line 385-396`: test `set_current_tld('online')` default and explicit `get_signed_token('courses.le-francais.ru', tld='ru')`; `line 406`: `silent_logout.html` default `'https://courses.le-francais.online'`) and add the following tests:

```python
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
        p = Profile(key='test-unsub-key')
        self.assertTrue(p.get_unsubscribe_url().startswith('https://www.le-francais.online/'))

        with open('home/templates/tags/top_menu.html', encoding='utf-8') as f:
            menu_tpl = f.read()
        self.assertIn('Le-Francais.online', menu_tpl)
        self.assertNotIn('Le-Francais.ru', menu_tpl)
        self.assertNotIn('Поддержать le-francais.ru', menu_tpl)
```

- [ ] **Step 2: Run `home.test_dual_domain` to verify new assertions fail**

Run in PowerShell from `C:\Users\anton\PycharmProjects\le-francais`:
```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
tools\bin\micromamba.exe run -p tools\env python -c "import os, unittest, django; os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'le_francais.settings.dev'); django.setup(); suite = unittest.defaultTestLoader.loadTestsFromName('home.test_dual_domain'); res = unittest.TextTestRunner(verbosity=2).run(suite); raise SystemExit(0 if res.wasSuccessful() else 1)"
```
Expected: FAIL on the new Day X assertions.

- [ ] **Step 3: Update `le_francais\domains.py` and `le_francais\middleware.py`**

In `C:\Users\anton\PycharmProjects\le-francais\le_francais\domains.py`, update lines 34–77:
```python
def is_online_host(host):
    clean = normalize_host(host)
    return clean == ONLINE_ROOT or clean.endswith('.' + ONLINE_ROOT)


def is_ru_host(host):
    clean = normalize_host(host)
    return clean == RU_ROOT or clean.endswith('.' + RU_ROOT)


def set_current_tld(tld):
    _THREAD_STATE.active_tld = tld


def get_request_tld(request=None):
    if request is None:
        return getattr(_THREAD_STATE, 'active_tld', 'online')
    if getattr(request, 'active_tld', None) in ('online', 'ru'):
        return request.active_tld
    try:
        host = request.get_host()
    except Exception:
        host = request.META.get('HTTP_HOST', '')
    return 'ru' if is_ru_host(host) else 'online'


def get_portal_domain(tld='online'):
    return 'www.le-francais.online' if tld == 'online' else 'www.le-francais.ru'


def get_courses_domain(tld='online'):
    return 'courses.le-francais.online' if tld == 'online' else 'courses.le-francais.ru'


def get_courses_base_url(request=None):
    if getattr(settings, 'DEBUG', False):
        return 'http://localhost:8081'
    tld = get_request_tld(request)
    return 'https://' + get_courses_domain(tld)


def get_files_base_url(request=None):
    tld = get_request_tld(request)
    scheme = 'https' if getattr(settings, 'FILES_LE_FRANCAIS_HTTPS', True) else 'http'
    if tld == 'online':
        return '{}://files.le-francais.online'.format(scheme)
    sitename = getattr(settings, 'FILES_LE_FRANCAIS_SITENAME', 'files.le-francais.ru')
    return '{}://{}'.format(scheme, sitename)
```

In `C:\Users\anton\PycharmProjects\le-francais\le_francais\middleware.py`:
- Line 152: `REWRITABLE_CONTENT_TYPES = ('text/html', 'application/json', 'application/atom+xml')`
- Line 166: `set_current_tld('online')`
- Line 213: `new_url = "https://www.le-francais.online{}".format(request.get_full_path())`

- [ ] **Step 4: Update `le_francais\settings\base.py`, `silent_logout.html`, emails & notification URLs**

1. In `C:\Users\anton\PycharmProjects\le-francais\le_francais\settings\base.py`:
   - Line 423: `BASE_URL = 'https://www.le-francais.online'`
   - After line 435 (`ACCOUNT_EMAIL_VERIFICATION = 'mandatory'`): add `ACCOUNT_DEFAULT_HTTP_PROTOCOL = 'https'`
   - Line 678: `FILES_LE_FRANCAIS_SITENAME = os.getenv('FILES_LE_FRANCAIS_SITENAME', 'files.le-francais.online')`
   - Line 688: `'courses': 'courses.le-francais.online'`
   - Line 691: `COURSES_BASE_URL = 'https://courses.le-francais.online'`
   *(Keep `SESSION_COOKIE_DOMAIN = '.le-francais.ru'` in `base.py:173` and `production.py:34` because `DualDomainMiddleware:170-172` already rewrites `.le-francais.ru` cookie morsels to `.le-francais.online` on `.online` responses while preserving `.le-francais.ru` cookies if an exempted `.ru` endpoint ever sets one.)*
2. In `C:\Users\anton\PycharmProjects\le-francais\home\templates\account\silent_logout.html:6`:
   ```html
   window.parent.postMessage('logged_out', '{{ COURSES_BASE_URL|default:"https://courses.le-francais.online" }}');
   ```
3. In `C:\Users\anton\PycharmProjects\le-francais\mass_mailer\models.py`:
   - Line 81: `domain = 'www.le-francais.online'`
   - Line 951: `domain="www.le-francais.online",`
4. In `C:\Users\anton\PycharmProjects\le-francais\mass_mailer\templates\auto_messages\after_payment.html` and `after_payment.txt`: replace `https://www.le-francais.ru` -> `https://www.le-francais.online`.
5. In `C:\Users\anton\PycharmProjects\le-francais\notifications\models.py`:
   - Lines 425–427: replace `'http://%s%s'` with `'https://%s%s'`
   - Line 645: `image_url = 'https://www.le-francais.online/static/images/cat_logo.png'`
6. In `C:\Users\anton\PycharmProjects\le-francais\le_francais_dictionary\notifications.py:14`: replace `https://www.le-francais.ru/static/images/cat_logo.png` with `https://www.le-francais.online/static/images/cat_logo.png`.
7. In `C:\Users\anton\PycharmProjects\le-francais\forum\utils.py:76`: replace `'http://%s%s'` with `'https://%s%s'`.
8. In `C:\Users\anton\PycharmProjects\le-francais\src\pybbm\pybb\subscription.py:32, 50-52`: replace `'http://%s%s'` with `'https://%s%s'`.

- [ ] **Step 5: Uncloak Google & Facebook OAuth in `home\templates\account\oauth-buttons.html` and update visible brand labels**

Replace `C:\Users\anton\PycharmProjects\le-francais\home\templates\account\oauth-buttons.html` lines 28–116 with:
```django
    <div class="col-xl-4 col-md-6 google-oauth-btn">
        <a class="btn btn-google btn-block" href="{% url "social:begin" "google-oauth2" %}{% if request.GET.next %}?next={{ request.GET.next }}{% elif next %}?next={{ next }}{% endif %}"
           style="margin-bottom:10px">
            Google
        </a>
    </div>
    <div class="col-xl-4 col-md-6 facebook-oauth-btn">
        <a class="btn btn-facebook btn-block" style="margin-bottom:10px"
           href="{% url "social:begin" "facebook" %}{% if request.GET.next %}?next={{ request.GET.next }}{% elif next %}?next={{ next }}{% endif %}">
            Facebook
        </a>
    </div>
</div>
```

Update visible UI brand strings:
- `home\templates\tags\top_menu.html:10`: `&nbsp;Le-Francais.online`
- `home\templates\tags\top_menu.html:76`: `Поддержать Le-Francais`
- `conjugation\templates\conjugation\_base.html:12` & `conjugation\templates\conjugation\index.html:5`: `от создателей le-français.online`
- `home\templates\404.html:15` & `home\templates\410.html:15`: `le-francais.online`
- `home\templates\pybb\post_template.html:245`, `forum\reactions.py:61, 73`, `home\static\js\forum-reactions.js:29, 40`: `Vive le-francais.online !`
- `home\templates\pybb\mail_templates\quote_email_body-html.html:10` & `reply_email_body-html.html:10`: `на форуме le-francais.online`

- [ ] **Step 6: Run full `home.test_dual_domain` test suite and `manage.py check`**

Run in PowerShell from `C:\Users\anton\PycharmProjects\le-francais`:
```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
tools\bin\micromamba.exe run -p tools\env python -c "import os, unittest, django; os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'le_francais.settings.dev'); django.setup(); suite = unittest.defaultTestLoader.loadTestsFromName('home.test_dual_domain'); res = unittest.TextTestRunner(verbosity=2).run(suite); raise SystemExit(0 if res.wasSuccessful() else 1)"
if ($LASTEXITCODE -ne 0) { throw "unit tests failed" }
tools\bin\micromamba.exe run -p tools\env python manage.py check
```
Expected: All tests PASS and `0` check issues.

- [ ] **Step 7: Commit Task 2 (only on `feat/day-x-seo-cutover` after user approval)**

```powershell
git add le_francais\domains.py le_francais\middleware.py le_francais\settings\base.py home\templates\account\silent_logout.html home\templates\account\oauth-buttons.html mass_mailer\models.py mass_mailer\templates\auto_messages\after_payment.html mass_mailer\templates\auto_messages\after_payment.txt notifications\models.py le_francais_dictionary\notifications.py forum\utils.py src\pybbm\pybb\subscription.py home\templates\tags\top_menu.html conjugation\templates\conjugation\_base.html conjugation\templates\conjugation\index.html home\templates\404.html home\templates\410.html home\templates\pybb\post_template.html forum\reactions.py home\static\js\forum-reactions.js home\templates\pybb\mail_templates\quote_email_body-html.html home\templates\pybb\mail_templates\reply_email_body-html.html home\test_dual_domain.py
git commit -m "feat: flip le-francais primary defaults to .online, uncloak OAuth, and update brand/email URLs"
```

---

### Task 3: `courses-le-francais` Flashcard `.ru` Bugfixes & `.online` Primary Default Flip

**Files:**
- Modify: `C:\Users\anton\PycharmProjects\courses-le-francais\flash_cards\templatetags\flash_cards.py:1-35`
- Modify: `C:\Users\anton\PycharmProjects\courses-le-francais\flash_cards\templates\flash_cards\wagtail_blocks\flash_cards_table_block.html:7-10`
- Modify: `C:\Users\anton\PycharmProjects\courses-le-francais\courses_le_francais\domains.py:12-32`
- Modify: `C:\Users\anton\PycharmProjects\courses-le-francais\courses_le_francais\settings.py:36-41, 174-175, 301`
- Test: `C:\Users\anton\PycharmProjects\courses-le-francais\courses_user\tests_dual_domain.py`

**Interfaces:**
- Consumes: `get_le_francais_base_url` from `courses_le_francais\domains.py`; `LE_FRANCAIS_URL` from `courses_le_francais\le_francais_context_processors.py`.
- Produces: `.online` default `_ACTIVE_TLD`; `ALLOWED_HOSTS[0] == 'courses.le-francais.online'` (with `'courses.le-francais.ru'` at index 1); host-aware `words_count_for_review` with `timeout=5`; `data-base-url="{{ LE_FRANCAIS_URL }}"` on `flash_cards_table_block.html`; `<meta name="robots" content="noindex">` preserved in `courses\templates\courses\base.html:9`.

- [ ] **Step 1: Update & add failing tests in `courses_user\tests_dual_domain.py`**

In `C:\Users\anton\PycharmProjects\courses-le-francais\courses_user\tests_dual_domain.py`:
1. Update `test_allowed_hosts_keeps_ru_at_index_zero_for_tbank_webhook` (rename to `test_allowed_hosts_promotes_online_to_index_zero_and_keeps_ru`):
   ```python
   def test_allowed_hosts_promotes_online_to_index_zero_and_keeps_ru(self):
       self.assertEqual(settings.ALLOWED_HOSTS[0], 'courses.le-francais.online')
       self.assertIn('courses.le-francais.ru', settings.ALLOWED_HOSTS)
   ```
2. Update line 98 from `self.assertEqual(get_active_tld(), 'ru')` to `self.assertEqual(get_active_tld(), 'online')`.
3. Add the following test method to `CoursesDualDomainTests`:
   ```python
   @override_settings(
       LOCAL_DEBUG=False,
       LE_FRANCAIS_URL='https://www.le-francais.online',
   )
   def test_flash_cards_review_count_table_block_and_tbank_notification_use_online(self):
       from django.template import Context
       from django.template.loader import render_to_string
       from flash_cards.templatetags.flash_cards import words_count_for_review
       from payments.backends.tbank import TBankBackend

       # 1. words_count_for_review calls .online with explicit timeout
       req = self.rf.get('/', HTTP_HOST='courses.le-francais.online')
       req.session = {}
       req.COOKIES['sessionid'] = 'sess-online-1'
       ctx = Context({'request': req})
       ctx.request = req
       mock_resp = MagicMock()
       mock_resp.json.return_value = {'count': 12}
       with patch('flash_cards.templatetags.flash_cards.get', return_value=mock_resp) as mock_get:
           count = words_count_for_review(ctx)
       self.assertEqual(count, 12)
       self.assertEqual(
           mock_get.call_args[0][0],
           'https://www.le-francais.online/dictionary/repeat-words/count/',
       )
       self.assertEqual(mock_get.call_args[1].get('timeout'), 5)

       # 2. FlashCardsTableBlock emits data-base-url so app.js never falls back to .ru
       block_html = render_to_string(
           'flash_cards/wagtail_blocks/flash_cards_table_block.html',
           {'packet_id': 42, 'mode': 'table', 'LE_FRANCAIS_URL': 'https://www.le-francais.online'},
       )
       self.assertIn('data-base-url="https://www.le-francais.online"', block_html)

       # 3. T-Bank NotificationURL uses ALLOWED_HOSTS[0] = courses.le-francais.online
       backend = TBankBackend.__new__(TBankBackend)
       self.assertEqual(
           backend._get_notification_url(),
           'https://courses.le-francais.online/payments/webhook/tbank/',
       )

       # 4. courses base template keeps noindex during Day X
       with open('courses/templates/courses/base.html', encoding='utf-8') as f:
           base_html = f.read()
       self.assertIn('<meta name="robots" content="noindex">', base_html)
   ```

- [ ] **Step 2: Run `courses_user.tests_dual_domain` to verify failure**

Run in PowerShell from `C:\Users\anton\PycharmProjects\courses-le-francais`:
```powershell
.\.venv\Scripts\python.exe manage.py test courses_user.tests_dual_domain -v 2
```
Expected: FAIL (`ALLOWED_HOSTS[0]` is still `'courses.le-francais.ru'`, `timeout` missing, `data-base-url` missing).

- [ ] **Step 3: Apply the 4 code fixes in `courses-le-francais`**

1. `C:\Users\anton\PycharmProjects\courses-le-francais\flash_cards\templatetags\flash_cards.py`:
   Import `from courses_le_francais.domains import get_le_francais_base_url` and replace lines 27–30 with:
   ```python
   base_url = get_le_francais_base_url(context.get('request'))
   response = get(
       f'{base_url}/dictionary/repeat-words/count/',
       cookies={'sessionid': sessionid},
       timeout=5,
   )
   ```
2. `C:\Users\anton\PycharmProjects\courses-le-francais\flash_cards\templates\flash_cards\wagtail_blocks\flash_cards_table_block.html:8`:
   ```html
   <div id="dict-app" data-packet-pk="{{ packet_id }}" data-mode="{{ mode }}" data-base-url="{{ LE_FRANCAIS_URL }}"></div>
   ```
3. `C:\Users\anton\PycharmProjects\courses-le-francais\courses_le_francais\domains.py:12` and lines 22–31:
   ```python
   _ACTIVE_TLD: contextvars.ContextVar[str] = contextvars.ContextVar('active_tld', default='online')
   ```
   and add `is_ru_host(host)` so explicit `*.le-francais.ru` requests return `'ru'` while `.online` and default contexts return `'online'`:
   ```python
   def is_ru_host(host: str | None) -> bool:
       if not host:
           return False
       clean = host.split(':', 1)[0].strip().lower()
       return clean == 'le-francais.ru' or clean.endswith('.le-francais.ru')

   def get_active_tld(request=None) -> str:
       if request is not None:
           if getattr(request, 'active_tld', None) in ('online', 'ru'):
               return request.active_tld
           try:
               host = request.get_host()
           except Exception:
               host = request.META.get('HTTP_HOST', '')
           return 'ru' if is_ru_host(host) else 'online'
       return _ACTIVE_TLD.get()
   ```
4. `C:\Users\anton\PycharmProjects\courses-le-francais\courses_le_francais\settings.py`:
   - Lines 36–40:
     ```python
     ALLOWED_HOSTS = [
         'courses.le-francais.online',
         'courses.le-francais.ru',
         'courses-le-francais.onrender.com',
     ]
     ```
   - Line 174: `LE_FRANCAIS_URL = os.environ.get('LE_FRANCAIS_BASE_URL', 'https://www.le-francais.online')`
   - Line 301: `WAGTAILADMIN_BASE_URL = 'https://courses.le-francais.online'`

- [ ] **Step 4: Run `courses-le-francais` dual-domain tests, full regression suite, and `manage.py check`**

Run in PowerShell from `C:\Users\anton\PycharmProjects\courses-le-francais`:
```powershell
.\.venv\Scripts\python.exe manage.py test courses_user.tests_dual_domain -v 2
if ($LASTEXITCODE -ne 0) { throw "dual-domain tests failed" }
.\.venv\Scripts\python.exe manage.py test
if ($LASTEXITCODE -ne 0) { throw "regression tests failed" }
.\.venv\Scripts\python.exe manage.py check
```
Expected: All tests PASS and `0` check issues.

- [ ] **Step 5: Commit Task 3 (only on feature branch after user approval)**

```powershell
git add flash_cards\templatetags\flash_cards.py flash_cards\templates\flash_cards\wagtail_blocks\flash_cards_table_block.html courses_le_francais\domains.py courses_le_francais\settings.py courses_user\tests_dual_domain.py
git commit -m "feat: fix flashcard .ru fallbacks and promote courses.le-francais.online defaults"
```

---

### Task 4: `le-francais-eu` Cross-Domain Canonical & Link Update + Hestia (`<hestia-ip>`) Sync

**Files:**
- Modify: `C:\Users\anton\WebstormProjects\le-francais-eu\index.html`
- Modify: `C:\Users\anton\WebstormProjects\le-francais-eu\payments\index.html`
- Modify: `C:\Users\anton\WebstormProjects\le-francais-eu\payments\support\index.html`
- Remote Target: `<hestia-ip>:/home/le-francais/web/le-francais.eu/public_html/`

**Interfaces:**
- Consumes: Live `https://www.le-francais.online` and `https://files.le-francais.online` from Phase 1.
- Produces: Updated `le-francais.eu` landing and payment portal HTML whose `<link rel="canonical">` and navigation/asset links point to `.le-francais.online` (zero `.ru` canonical target).

- [ ] **Step 1: Verify all `.le-francais.ru` occurrences in the 3 `le-francais-eu` HTML files**

Run in PowerShell:
```powershell
Select-String -Path 'C:\Users\anton\WebstormProjects\le-francais-eu\index.html','C:\Users\anton\WebstormProjects\le-francais-eu\payments\index.html','C:\Users\anton\WebstormProjects\le-francais-eu\payments\support\index.html' -Pattern 'le-francais\.ru' | Select-Object Filename, LineNumber, Line
```

- [ ] **Step 2: Update canonical, asset URLs, and navigation links in the 3 HTML files (CRLF preserved, never edit `.css` or `.min.js`)**

1. In `C:\Users\anton\WebstormProjects\le-francais-eu\index.html`:
   - Line 24: `<link rel="canonical" href="https://www.le-francais.online/welcome/the-best-french-lessons/">`
   - Replace `https://files.le-francais.ru/` -> `https://files.le-francais.online/` and `https://www.le-francais.ru/` -> `https://www.le-francais.online/` across all `href`, `src`, `content`, `data-original`, and CSS `url(...)` references.
2. In `C:\Users\anton\WebstormProjects\le-francais-eu\payments\index.html` and `payments\support\index.html`:
   - Replace `https://www.le-francais.ru/` -> `https://www.le-francais.online/` and `https://files.le-francais.ru/` -> `https://files.le-francais.online/` (keeping Revolut links untouched until the Payments sub-project).
3. Verify zero `www.le-francais.ru` or `files.le-francais.ru` URLs remain in the 3 files:
```powershell
Select-String -Path 'C:\Users\anton\WebstormProjects\le-francais-eu\index.html','C:\Users\anton\WebstormProjects\le-francais-eu\payments\index.html','C:\Users\anton\WebstormProjects\le-francais-eu\payments\support\index.html' -Pattern '(www|files)\.le-francais\.ru'
```
Expected: No matches.

- [ ] **Step 3: Back up remote files on Hestia (`<hestia-ip>`) and upload the 3 HTML files**

Run in PowerShell (confirming SSH username/agent from WebStorm `.idea\webServers.xml` if not `le-francais`):
```powershell
ssh -o BatchMode=yes <ssh-user>@<hestia-ip> "mkdir -p ~/dayX-backup/payments/support && cp -a /home/le-francais/web/le-francais.eu/public_html/index.html ~/dayX-backup/ && cp -a /home/le-francais/web/le-francais.eu/public_html/payments/index.html ~/dayX-backup/payments/ && cp -a /home/le-francais/web/le-francais.eu/public_html/payments/support/index.html ~/dayX-backup/payments/support/"
if ($LASTEXITCODE -ne 0) { throw "Hestia backup failed" }

scp -o BatchMode=yes "C:\Users\anton\WebstormProjects\le-francais-eu\index.html" <ssh-user>@<hestia-ip>:/home/le-francais/web/le-francais.eu/public_html/index.html
scp -o BatchMode=yes "C:\Users\anton\WebstormProjects\le-francais-eu\payments\index.html" <ssh-user>@<hestia-ip>:/home/le-francais/web/le-francais.eu/public_html/payments/index.html
scp -o BatchMode=yes "C:\Users\anton\WebstormProjects\le-francais-eu\payments\support\index.html" <ssh-user>@<hestia-ip>:/home/le-francais/web/le-francais.eu/public_html/payments/support/index.html
```

- [ ] **Step 4: Verify live `https://www.le-francais.eu/` canonical**

```powershell
(& curl.exe -s https://www.le-francais.eu/) | Select-String -Pattern 'rel="canonical"|files\.le-francais'
```
Expected: `<link rel="canonical" href="https://www.le-francais.online/welcome/the-best-french-lessons/">` and `files.le-francais.online`.

---

### Task 5: Render Env Vars, Branch Merge/Deploy (`le-francais` & `courses-le-francais`), and Pre-Cutover Smoke Tests

**Files / Systems:**
- Render service `srv-cg4vrp7dvk4n2c1ivpig` (`hidden-refuge-27954`, branch `render`)
- Render service `srv-cu2j245ds78s73dtts20` (`courses-le-francais`, branch `master`)

**Interfaces:**
- Consumes: Tested commits from Tasks 1–3 on `le-francais` and `courses-le-francais`.
- Produces: Live Render builds serving all SEO fixes, OpenGraph, JSON-LD, uncloaked OAuth, and `.online` defaults while `.ru` is still live (zero downtime before Task 6–7 cutover).

- [ ] **Step 1: Inspect and update Render env vars on `srv-cu2j245ds78s73dtts20` (`courses-le-francais`)**

1. Call `render:list_environment_variables` for `srv-cu2j245ds78s73dtts20` and inspect `LE_FRANCAIS_BASE_URL` and `LICENSE_SERVER_URL`.
2. Call `render:update_environment_variables` (after reading its MCP schema `<appDataDir>\mcp\render\update_environment_variables.json` to confirm whether `replace` is `false` / merge mode) to set:
   - `LE_FRANCAIS_BASE_URL=https://www.le-francais.online`
   - `LICENSE_SERVER_URL=https://video.le-francais.online/license/getlicense/1/`

- [ ] **Step 2: Push/merge `le-francais` (`render`) and `courses-le-francais` (`master`) and monitor deploys until `live`**

1. After explicit user push/merge approval:
   - Push `le-francais` to `origin render` and call `render:trigger_deploy` on `srv-cg4vrp7dvk4n2c1ivpig` (`autoDeploy: no`).
   - Push `courses-le-francais` to `origin master` (`autoDeploy: yes`).
2. Poll `render:get_deploy` for both services until both report `"status": "live"`.

- [ ] **Step 3: Pre-cutover live smoke check on `https://www.le-francais.online/` (Chrome UA)**

Run in PowerShell:
```powershell
$chromeUA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
Write-Output "=== robots.txt ==="
& curl.exe -s https://www.le-francais.online/robots.txt
Write-Output "=== Home OpenGraph + JSON-LD + Brand ==="
(& curl.exe -s -A $chromeUA https://www.le-francais.online/) | Select-String -Pattern 'og:url|og:site_name|ld\+json|EducationalOrganization|Le-Francais\.online'
Write-Output "=== Login page OAuth uncloaked ==="
(& curl.exe -s -A $chromeUA https://www.le-francais.online/accounts/login/) | Select-String -Pattern 'google-oauth-btn|facebook-oauth-btn|initScrollSync'
Write-Output "=== le_nombres canonical & JSON-LD ==="
(& curl.exe -s -A $chromeUA https://www.le-francais.online/le_nombres/) | Select-String -Pattern 'canonical|BreadcrumbList|languageguide'
```
Expected:
- `robots.txt` contains `User-agent: Mediapartners-Google`, `Sitemap: https://www.le-francais.online/sitemap.xml`, and does **NOT** contain `Disallow: /static/components/`.
- Home contains `og:url`, `og:site_name`, `application/ld+json`, `EducationalOrganization`, `Le-Francais.online`.
- Login contains `google-oauth-btn` and `facebook-oauth-btn`, and does **NOT** contain `initScrollSync`.
- `/le_nombres/` contains `https://www.le-francais.online/le_nombres/` canonical and zero `languageguide` references.

---

### Task 6: Open `.online` Gate, Clean Subdomain Headers (`files` & Orange Pi Caddy), and Flip Production `django_site` / `wagtailcore_site` Rows

**Files / Systems:**
- FirstVDS (`<ssh-user>@<firstvds-ip>`): `/etc/nginx/conf.d/online-gate-map.conf`, `/etc/nginx/vhosts/www-root/le-francais.online.conf`, `/etc/nginx/vhosts-resources/files.le-francais.online/cors-and-internal.conf`
- Orange Pi (`<ssh-user>@<orange-pi-ip>:<ssh-port>`): `/etc/caddy/Caddyfile`
- Production PostgreSQL (`le-francais` DB & `courses` DB via Render MCP `query_render_postgres` or `psql` with `DATABASE_URL`)

**Interfaces:**
- Consumes: Live Task 5 Render deploys.
- Produces: Open `200 OK` access on `*.le-francais.online` for all crawlers (including Smartphone `Googlebot`), single-hop `http://le-francais.online` -> `https://www.le-francais.online`, unblocked `files.le-francais.online` PDFs (temporary `X-Robots-Tag` removed), `noindex` on `video.le-francais.*`, permanent `301` on `volontaire.le-francais.ru`, and PostgreSQL `django_site`/`wagtailcore_site` pointing to `.online`.

- [ ] **Step 1: Take full pre-cutover backups on FirstVDS (`<firstvds-ip>`) and Orange Pi (`<orange-pi-ip>:<ssh-port>`)**

Run in PowerShell:
```powershell
ssh -o BatchMode=yes <ssh-user>@<firstvds-ip> "mkdir -p /root/dayX-backup && cp -a /etc/nginx/conf.d/online-gate-map.conf /etc/nginx/vhosts/www-root/le-francais.online.conf /etc/nginx/vhosts/www-root/le-francais.ru.conf /etc/nginx/vhosts/www-root/courses.le-francais.ru.conf /etc/nginx/vhosts/www-root/files.le-francais.ru.conf /etc/nginx/vhosts/www-root/chat.le-francais.ru.conf /etc/nginx/vhosts-resources/files.le-francais.online/cors-and-internal.conf /root/dayX-backup/ && ls -la /root/dayX-backup/"
if ($LASTEXITCODE -ne 0) { throw "FirstVDS backup failed" }

ssh -o BatchMode=yes -p <ssh-port> -i "<ssh-key>" <ssh-user>@<orange-pi-ip> "cp -a /etc/caddy/Caddyfile /etc/caddy/Caddyfile.bak.dayX && ls -la /etc/caddy/Caddyfile.bak.dayX"
if ($LASTEXITCODE -ne 0) { throw "Orange Pi backup failed" }
```

- [ ] **Step 2: Flip `online-gate-map.conf` to `"open"`, remove temporary `X-Robots-Tag` on `files.le-francais.online`, and make `http://le-francais.online` 1-hop `301`**

1. Inspect `/etc/nginx/vhosts/www-root/le-francais.online.conf` `:80` block on `<firstvds-ip>`:
```powershell
ssh -o BatchMode=yes <ssh-user>@<firstvds-ip> "head -n 35 /etc/nginx/vhosts/www-root/le-francais.online.conf"
```
2. Write local LF-encoded scratch files in `C:\Users\anton\.gemini\antigravity-cli\brain\2461648e-d456-4a1a-adc6-a8ac2d16c0ad\scratch\`:
   - `online-gate-map.conf`: change `default "moderation";` to `default "open";` inside `map $host $online_gate_stage` (preserving all other maps).
   - `cors-and-internal.conf` (for `files.le-francais.online`):
     ```nginx
     add_header 'Access-Control-Allow-Origin' $files_online_cors_origin always;
     add_header 'Vary' 'Origin' always;
     ```
   - `le-francais.online.conf`: in the `:80` server block, remove any bare server-scope `return 301 https://$host:443$request_uri;` and place `return 301 https://www.le-francais.online$request_uri;` inside `location / {}` (keeping `include /etc/nginx/vhosts-includes/*.conf;` so `/.well-known/acme-challenge/` remains served locally).
3. Upload via `scp`, run `chmod 644 ... && nginx -t && systemctl reload nginx`, and delete the local scratch files.

- [ ] **Step 3: Update Orange Pi `/etc/caddy/Caddyfile` (`video` `noindex` + `volontaire.ru` permanent `301`)**

Update `volontaire.le-francais.ru`, `video.le-francais.ru`, and `video.le-francais.online` blocks in `/etc/caddy/Caddyfile` (keeping all other sites — `french-for-refugees.eu`, `webdav.local`, `langtool.dumant.net`, `homeassistant.dumant.net`, `volontaire.le-francais.online` — unchanged):
```caddyfile
volontaire.le-francais.ru {
	redir https://volontaire.le-francais.online{uri} permanent
}

video.le-francais.ru {
	header X-Robots-Tag "noindex, nofollow"
	reverse_proxy localhost:8082
}

video.le-francais.online {
	header X-Robots-Tag "noindex, nofollow"
	reverse_proxy localhost:8082
}
```
Upload via LF-encoded temp file + `scp -P <ssh-port> -i "<ssh-key>"` and reload Caddy:
```powershell
ssh -o BatchMode=yes -p <ssh-port> -i "<ssh-key>" <ssh-user>@<orange-pi-ip> "caddy validate --config /etc/caddy/Caddyfile && systemctl reload caddy"
```
Expected: `Valid configuration` and exit code `0`.

- [ ] **Step 4: Update single-row `django_site` and `wagtailcore_site` in production PostgreSQL databases**

First inspect current values and row counts (recording them for rollback):
```sql
-- On le-francais production PostgreSQL:
SELECT id, domain, name FROM django_site ORDER BY id;
SELECT id, hostname, port, site_name, is_default_site FROM wagtailcore_site ORDER BY id;
-- Assert wagtailcore_site COUNT(*) = 1 before updating!

BEGIN;
UPDATE django_site
   SET domain = 'www.le-francais.online',
       name   = 'Le-Francais.online'
 WHERE id = 1;

UPDATE wagtailcore_site
   SET hostname  = 'www.le-francais.online',
       port      = 443,
       site_name = 'Le-Francais.online'
 WHERE is_default_site = TRUE;
COMMIT;

-- On courses production PostgreSQL:
SELECT id, hostname, port, site_name, is_default_site FROM wagtailcore_site ORDER BY id;
BEGIN;
UPDATE wagtailcore_site
   SET hostname = 'courses.le-francais.online',
       port     = 443
 WHERE is_default_site = TRUE;
COMMIT;
```

- [ ] **Step 5: Verify `.online` open access for Smartphone `Googlebot`, sitemaps, and Atom feeds**

Run in PowerShell:
```powershell
$gbotMobile = 'Mozilla/5.0 (Linux; Android 6.0.1; Nexus 5X Build/MMB29P) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)'
foreach ($u in @(
    'https://www.le-francais.online/',
    'https://www.le-francais.online/conjugaison/avoir/',
    'https://www.le-francais.online/sitemap.xml',
    'https://www.le-francais.online/sitemap-wagtail.xml',
    'https://www.le-francais.online/forum/feeds/topics/'
)) {
    $c = & curl.exe -s -o NUL -w '%{http_code}' -A $gbotMobile $u
    Write-Output "$u -> $c"
}
(& curl.exe -s -A $gbotMobile https://www.le-francais.online/forum/feeds/topics/) | Select-String -Pattern 'le-francais\.(ru|online)' | Select-Object -First 8
```
Expected: All 5 return `200`, and `/forum/feeds/topics/` contains `www.le-francais.online` with zero `www.le-francais.ru` links.

---

### Task 7: Enable Single-Hop `1:1` `301` Redirects Across `.ru` Vhosts with Webhook & ACME Exemptions

**Files / Systems:**
- FirstVDS (`<ssh-user>@<firstvds-ip>`):
  - `/etc/nginx/vhosts/www-root/le-francais.ru.conf`
  - `/etc/nginx/vhosts/www-root/courses.le-francais.ru.conf`
  - `/etc/nginx/vhosts/www-root/files.le-francais.ru.conf`
  - `/etc/nginx/vhosts/www-root/chat.le-francais.ru.conf`

**Interfaces:**
- Consumes: Open `.online` destinations from Task 6; `/etc/nginx/vhosts-includes/letsencrypt.conf` (`location ^~ /.well-known/acme-challenge/`).
- Produces: Single-hop `1:1` `301` redirects from every `.ru` HTTP/HTTPS host to `.online`, preserving `.ru` SSL auto-renewal and exempting all `:443` POST/Bearer server-to-server webhook/API routes.

- [ ] **Step 1: Prepare and upload `le-francais.ru.conf` (LF line endings, `scp`)**

Write the following complete config locally with UTF-8 (no BOM) and LF (`\n`) endings and upload to `/etc/nginx/vhosts/www-root/le-francais.ru.conf`:
```nginx
server {
	server_name le-francais.ru www.le-francais.ru;
	charset off;
	disable_symlinks if_not_owner from=$root_path;
	include /etc/nginx/vhosts-includes/*.conf;
	include /etc/nginx/vhosts-resources/le-francais.ru/*.conf;
	include /etc/nginx/users-resources/www-root/*.conf;
	access_log /var/www/httpd-logs/le-francais.ru.access.log;
	error_log /var/www/httpd-logs/le-francais.ru.error.log notice;
	set $root_path /var/www/www-root/data/www/le-francais.ru;
	root $root_path;

	location / {
		return 301 https://www.le-francais.online$request_uri;
	}
	listen <firstvds-ip>:80;
}

server {
	server_name le-francais.ru www.le-francais.ru;
	ssl_certificate "/var/www/httpd-cert/www-root/le-francais.ru_le3.crtca";
	ssl_certificate_key "/var/www/httpd-cert/www-root/le-francais.ru_le3.key";
	ssl_ciphers EECDH:+AES256:-3DES:RSA+AES:!NULL:!RC4;
	ssl_prefer_server_ciphers on;
	ssl_protocols TLSv1.2 TLSv1.3;
	ssl_dhparam /etc/ssl/certs/dhparam4096.pem;
	ssl_ecdh_curve X25519MLKEM768:X25519:prime256v1;
	charset off;
	disable_symlinks if_not_owner from=$root_path;
	include /etc/nginx/vhosts-includes/*.conf;
	include /etc/nginx/vhosts-resources/le-francais.ru/*.conf;
	include /etc/nginx/users-resources/www-root/*.conf;
	access_log /var/www/httpd-logs/le-francais.ru.access.log;
	error_log /var/www/httpd-logs/le-francais.ru.error.log notice;
	set $root_path /var/www/www-root/data/www/le-francais.ru;
	root $root_path;

	# Exempt server-to-server POST webhooks and RS256 Bearer APIs from 301
	location = /tinkoff/notification/ {
		proxy_pass https://hidden-refuge-27954.onrender.com;
		proxy_set_header Host hidden-refuge-27954.onrender.com;
		proxy_ssl_server_name on;
		proxy_ssl_name hidden-refuge-27954.onrender.com;
		proxy_ssl_protocols TLSv1.2 TLSv1.3;
		proxy_set_header X-Real-IP $remote_addr;
		proxy_set_header X-Forwarded-Host $host;
		proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
		proxy_set_header X-Forwarded-Proto $scheme;
	}

	location = /payments/wallet_one/ {
		proxy_pass https://hidden-refuge-27954.onrender.com;
		proxy_set_header Host hidden-refuge-27954.onrender.com;
		proxy_ssl_server_name on;
		proxy_ssl_name hidden-refuge-27954.onrender.com;
		proxy_ssl_protocols TLSv1.2 TLSv1.3;
		proxy_set_header X-Real-IP $remote_addr;
		proxy_set_header X-Forwarded-Host $host;
		proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
		proxy_set_header X-Forwarded-Proto $scheme;
	}

	location ^~ /django-admin/django-ses/ {
		proxy_pass https://hidden-refuge-27954.onrender.com;
		proxy_set_header Host hidden-refuge-27954.onrender.com;
		proxy_ssl_server_name on;
		proxy_ssl_name hidden-refuge-27954.onrender.com;
		proxy_ssl_protocols TLSv1.2 TLSv1.3;
		proxy_set_header X-Real-IP $remote_addr;
		proxy_set_header X-Forwarded-Host $host;
		proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
		proxy_set_header X-Forwarded-Proto $scheme;
	}

	location ^~ /api/listen/ {
		proxy_pass https://hidden-refuge-27954.onrender.com;
		proxy_set_header Host hidden-refuge-27954.onrender.com;
		proxy_ssl_server_name on;
		proxy_ssl_name hidden-refuge-27954.onrender.com;
		proxy_ssl_protocols TLSv1.2 TLSv1.3;
		proxy_set_header X-Real-IP $remote_addr;
		proxy_set_header X-Forwarded-Host $host;
		proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
		proxy_set_header X-Forwarded-Proto $scheme;
	}

	location ^~ /api/check_listen/ {
		proxy_pass https://hidden-refuge-27954.onrender.com;
		proxy_set_header Host hidden-refuge-27954.onrender.com;
		proxy_ssl_server_name on;
		proxy_ssl_name hidden-refuge-27954.onrender.com;
		proxy_ssl_protocols TLSv1.2 TLSv1.3;
		proxy_set_header X-Real-IP $remote_addr;
		proxy_set_header X-Forwarded-Host $host;
		proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
		proxy_set_header X-Forwarded-Proto $scheme;
	}

	location ^~ /api/auth/ {
		proxy_pass https://hidden-refuge-27954.onrender.com;
		proxy_set_header Host hidden-refuge-27954.onrender.com;
		proxy_ssl_server_name on;
		proxy_ssl_name hidden-refuge-27954.onrender.com;
		proxy_ssl_protocols TLSv1.2 TLSv1.3;
		proxy_set_header X-Real-IP $remote_addr;
		proxy_set_header X-Forwarded-Host $host;
		proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
		proxy_set_header X-Forwarded-Proto $scheme;
	}

	location ^~ /dictionary/api/ {
		proxy_pass https://hidden-refuge-27954.onrender.com;
		proxy_set_header Host hidden-refuge-27954.onrender.com;
		proxy_ssl_server_name on;
		proxy_ssl_name hidden-refuge-27954.onrender.com;
		proxy_ssl_protocols TLSv1.2 TLSv1.3;
		proxy_set_header X-Real-IP $remote_addr;
		proxy_set_header X-Forwarded-Host $host;
		proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
		proxy_set_header X-Forwarded-Proto $scheme;
	}

	location ^~ /dictionary/verbs/ {
		proxy_pass https://hidden-refuge-27954.onrender.com;
		proxy_set_header Host hidden-refuge-27954.onrender.com;
		proxy_ssl_server_name on;
		proxy_ssl_name hidden-refuge-27954.onrender.com;
		proxy_ssl_protocols TLSv1.2 TLSv1.3;
		proxy_set_header X-Real-IP $remote_addr;
		proxy_set_header X-Forwarded-Host $host;
		proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
		proxy_set_header X-Forwarded-Proto $scheme;
	}

	location / {
		return 301 https://www.le-francais.online$request_uri;
	}
	listen <firstvds-ip>:443 ssl;
}
```

- [ ] **Step 2: Prepare and upload `courses.le-francais.ru.conf` (LF line endings, `scp`)**

```nginx
server {
	server_name courses.le-francais.ru;
	charset off;
	disable_symlinks if_not_owner from=$root_path;
	include /etc/nginx/vhosts-includes/*.conf;
	include /etc/nginx/vhosts-resources/courses.le-francais.ru/*.conf;
	include /etc/nginx/users-resources/www-root/*.conf;
	access_log /var/www/httpd-logs/courses.le-francais.ru.access.log;
	error_log /var/www/httpd-logs/courses.le-francais.ru.error.log notice;
	set $root_path /var/www/www-root/data/www/courses.le-francais.ru;
	root $root_path;

	location / {
		return 301 https://courses.le-francais.online$request_uri;
	}
	listen <firstvds-ip>:80;
}

server {
	server_name courses.le-francais.ru;
	ssl_certificate "/var/www/httpd-cert/www-root/courses.le-francais.ru_le2.crtca";
	ssl_certificate_key "/var/www/httpd-cert/www-root/courses.le-francais.ru_le2.key";
	ssl_ciphers EECDH:+AES256:-3DES:RSA+AES:!NULL:!RC4;
	ssl_prefer_server_ciphers on;
	ssl_protocols TLSv1.2 TLSv1.3;
	add_header Strict-Transport-Security "max-age=63072000; includeSubDomains; preload";
	ssl_dhparam /etc/ssl/certs/dhparam4096.pem;
	ssl_ecdh_curve X25519MLKEM768:X25519:prime256v1;
	charset off;
	disable_symlinks if_not_owner from=$root_path;
	include /etc/nginx/vhosts-includes/*.conf;
	include /etc/nginx/vhosts-resources/courses.le-francais.ru/*.conf;
	include /etc/nginx/users-resources/www-root/*.conf;
	access_log /var/www/httpd-logs/courses.le-francais.ru.access.log;
	error_log /var/www/httpd-logs/courses.le-francais.ru.error.log notice;
	set $root_path /var/www/www-root/data/www/courses.le-francais.ru;
	root $root_path;

	# Exempt 14-day in-flight T-Bank webhooks, AWS SES events, and Bearer flashcard APIs
	location = /payments/webhook/tbank/ {
		proxy_pass https://courses-le-francais.onrender.com;
		proxy_set_header Host courses-le-francais.onrender.com;
		proxy_ssl_server_name on;
		proxy_ssl_name courses-le-francais.onrender.com;
		proxy_ssl_protocols TLSv1.2 TLSv1.3;
		proxy_set_header X-Real-IP $remote_addr;
		proxy_set_header X-Forwarded-Host $host;
		proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
		proxy_set_header X-Forwarded-Proto $scheme;
	}

	location = /ses/event-webhook/ {
		proxy_pass https://courses-le-francais.onrender.com;
		proxy_set_header Host courses-le-francais.onrender.com;
		proxy_ssl_server_name on;
		proxy_ssl_name courses-le-francais.onrender.com;
		proxy_ssl_protocols TLSv1.2 TLSv1.3;
		proxy_set_header X-Real-IP $remote_addr;
		proxy_set_header X-Forwarded-Host $host;
		proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
		proxy_set_header X-Forwarded-Proto $scheme;
	}

	location ^~ /flashcards/ {
		proxy_pass https://courses-le-francais.onrender.com;
		proxy_set_header Host courses-le-francais.onrender.com;
		proxy_ssl_server_name on;
		proxy_ssl_name courses-le-francais.onrender.com;
		proxy_ssl_protocols TLSv1.2 TLSv1.3;
		proxy_set_header X-Real-IP $remote_addr;
		proxy_set_header X-Forwarded-Host $host;
		proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
		proxy_set_header X-Forwarded-Proto $scheme;
	}

	location / {
		return 301 https://courses.le-francais.online$request_uri;
	}
	listen <firstvds-ip>:443 ssl;
}
```

- [ ] **Step 3: Prepare and upload `files.le-francais.ru.conf` and `chat.le-francais.ru.conf` (LF line endings, `scp`)**

`files.le-francais.ru.conf`:
```nginx
server {
	server_name files.le-francais.ru;
	add_header 'Access-Control-Allow-Origin' '*' always;
	charset off;
	disable_symlinks if_not_owner from=$root_path;
	include /etc/nginx/vhosts-includes/*.conf;
	include /etc/nginx/vhosts-resources/files.le-francais.ru/*.conf;
	include /etc/nginx/users-resources/www-root/*.conf;
	access_log /var/www/httpd-logs/files.le-francais.ru.access.log;
	error_log /var/www/httpd-logs/files.le-francais.ru.error.log notice;
	set $root_path /var/www/www-root/data/www/files.le-francais.ru;
	root $root_path;

	location / {
		return 301 https://files.le-francais.online$request_uri;
	}
	listen <firstvds-ip>:80;
}

server {
	server_name files.le-francais.ru;
	add_header 'Access-Control-Allow-Origin' '*' always;
	ssl_certificate "/var/www/httpd-cert/www-root/files.le-francais.ru_le1.crtca";
	ssl_certificate_key "/var/www/httpd-cert/www-root/files.le-francais.ru_le1.key";
	ssl_ciphers EECDH:+AES256:-3DES:RSA+AES:!NULL:!RC4;
	ssl_prefer_server_ciphers on;
	ssl_protocols TLSv1.2 TLSv1.3;
	add_header Strict-Transport-Security "max-age=31536000;";
	ssl_dhparam /etc/ssl/certs/dhparam4096.pem;
	charset off;
	disable_symlinks if_not_owner from=$root_path;
	include /etc/nginx/vhosts-includes/*.conf;
	include /etc/nginx/vhosts-resources/files.le-francais.ru/*.conf;
	include /etc/nginx/users-resources/www-root/*.conf;
	access_log /var/www/httpd-logs/files.le-francais.ru.access.log;
	error_log /var/www/httpd-logs/files.le-francais.ru.error.log notice;
	set $root_path /var/www/www-root/data/www/files.le-francais.ru;
	root $root_path;
	http2 on;

	location / {
		return 301 https://files.le-francais.online$request_uri;
	}
	listen <firstvds-ip>:443 ssl;
}
```

`chat.le-francais.ru.conf`:
```nginx
server {
	server_name chat.le-francais.ru;
	include /etc/nginx/vhosts-includes/*.conf;
	access_log /var/www/httpd-logs/chat.le-francais.ru.access.log;
	error_log /var/www/httpd-logs/chat.le-francais.ru.error.log notice;

	location / {
		return 301 https://chat.le-francais.online$request_uri;
	}
	listen <firstvds-ip>:80;
}

server {
	server_name chat.le-francais.ru;
	ssl_certificate "/var/www/httpd-cert/www-root/chat.le-francais.ru_le1.crtca";
	ssl_certificate_key "/var/www/httpd-cert/www-root/chat.le-francais.ru_le1.key";
	ssl_ciphers EECDH:+AES256:-3DES:RSA+AES:!NULL:!RC4;
	ssl_prefer_server_ciphers on;
	ssl_protocols TLSv1.2 TLSv1.3;
	add_header Strict-Transport-Security "max-age=31536000;";
	ssl_dhparam /etc/ssl/certs/dhparam4096.pem;
	charset off;
	include /etc/nginx/vhosts-includes/*.conf;
	include /etc/nginx/vhosts-resources/chat.le-francais.ru/*.conf;
	include /etc/nginx/users-resources/www-root/*.conf;
	access_log /var/www/httpd-logs/chat.le-francais.ru.access.log;
	error_log /var/www/httpd-logs/chat.le-francais.ru.error.log notice;

	location / {
		return 301 https://chat.le-francais.online$request_uri;
	}
	listen <firstvds-ip>:443 ssl;
}
```

- [ ] **Step 4: Validate and reload Nginx on `<firstvds-ip>` (and remove local scratch files)**

```powershell
ssh -o BatchMode=yes <ssh-user>@<firstvds-ip> "chmod 644 /etc/nginx/vhosts/www-root/*.ru.conf && nginx -t && systemctl reload nginx"
```
Expected: `nginx: configuration file /etc/nginx/nginx.conf test is successful` and exit code `0`.

---

### Task 8: External Cutover Verification Suite, 60-Second Rollback Playbook & External SEO/AdSense Console Actions

**Files / Systems:**
- External verification from Windows PowerShell (`curl.exe`)
- External Consoles: Google Search Console, Google AdSense, Yandex Webmaster, Bing Webmaster Tools, Google Tag Manager (`GTM-WC2Q4XT`) / GA4 / Yandex Metrika, social profiles

**Interfaces:**
- Consumes: Completed Tasks 1–7.
- Produces: Verified 1-hop `301` domain migration, verified webhook/ACME safety, submitted GSC Change of Address and AdSense review.

- [ ] **Step 1: Run the complete external Day X verification script from Windows PowerShell**

```powershell
$gbotMobile = 'Mozilla/5.0 (Linux; Android 6.0.1; Nexus 5X Build/MMB29P) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)'

Write-Output "=== 1. SINGLE-HOP 301 REDIRECTS (expect code=301, 1 hop, exact Location) ==="
$redirects = @(
    @{ Url = 'http://le-francais.ru/conjugaison/avoir/?test=1';           ExpectLoc = 'https://www.le-francais.online/conjugaison/avoir/?test=1' },
    @{ Url = 'http://www.le-francais.ru/conjugaison/avoir/?test=1';       ExpectLoc = 'https://www.le-francais.online/conjugaison/avoir/?test=1' },
    @{ Url = 'https://le-francais.ru/conjugaison/avoir/?test=1';          ExpectLoc = 'https://www.le-francais.online/conjugaison/avoir/?test=1' },
    @{ Url = 'https://www.le-francais.ru/conjugaison/avoir/?test=1';      ExpectLoc = 'https://www.le-francais.online/conjugaison/avoir/?test=1' },
    @{ Url = 'http://le-francais.online/conjugaison/avoir/?test=1';       ExpectLoc = 'https://www.le-francais.online/conjugaison/avoir/?test=1' },
    @{ Url = 'https://www.le-francais.ru/robots.txt';                     ExpectLoc = 'https://www.le-francais.online/robots.txt' },
    @{ Url = 'https://www.le-francais.ru/sitemap.xml';                    ExpectLoc = 'https://www.le-francais.online/sitemap.xml' },
    @{ Url = 'https://courses.le-francais.ru/';                           ExpectLoc = 'https://courses.le-francais.online/' },
    @{ Url = 'https://files.le-francais.ru/resumes/resume_ann-06.pdf';    ExpectLoc = 'https://files.le-francais.online/resumes/resume_ann-06.pdf' },
    @{ Url = 'https://chat.le-francais.ru/';                              ExpectLoc = 'https://chat.le-francais.online/' },
    @{ Url = 'https://volontaire.le-francais.ru/';                        ExpectLoc = 'https://volontaire.le-francais.online/' }
)
foreach ($r in $redirects) {
    $out = & curl.exe -s -o NUL -w '%{http_code}|%{redirect_url}' -A $gbotMobile $r.Url
    $parts = $out -split '\|', 2
    $ok = if ($parts[0] -eq '301' -and $parts[1] -eq $r.ExpectLoc) { 'PASS' } else { 'FAIL' }
    Write-Output ("[{0}] {1} -> {2} {3}" -f $ok, $r.Url, $parts[0], $parts[1])
}

Write-Output "`n=== 2. FOLLOW-REDIRECT HOP COUNT CHECK (expect num_redirects=1, final=200) ==="
& curl.exe -sL -o NUL -w 'http://le-francais.ru -> code=%{http_code} hops=%{num_redirects} final=%{url_effective}`n' -A $gbotMobile 'http://le-francais.ru/conjugaison/avoir/'

Write-Output "`n=== 3. ACME CHALLENGE EXEMPTION ON .RU (expect 404 local, NOT 301) ==="
& curl.exe -s -o NUL -w 'acme .ru -> %{http_code}`n' 'http://le-francais.ru/.well-known/acme-challenge/dayx-ping'

Write-Output "`n=== 4. EXEMPTED POST WEBHOOKS ON .RU (expect NOT 301) ==="
& curl.exe -s -o NUL -w 'www.ru /tinkoff/notification/ -> %{http_code}`n' -X POST -H 'Content-Type: application/json' -d '{}' 'https://www.le-francais.ru/tinkoff/notification/'
& curl.exe -s -o NUL -w 'courses.ru /payments/webhook/tbank/ -> %{http_code}`n' -X POST -H 'Content-Type: application/json' -d '{}' 'https://courses.le-francais.ru/payments/webhook/tbank/'
& curl.exe -s -o NUL -w 'www.ru /api/listen/ -> %{http_code}`n' -X POST 'https://www.le-francais.ru/api/listen/'

Write-Output "`n=== 5. GOOGLEBOT + ADSENSE ACCESS & HEADERS ON .ONLINE ==="
& curl.exe -s -o NUL -w 'Googlebot www.online / -> %{http_code}`n' -A $gbotMobile 'https://www.le-francais.online/'
& curl.exe -s -o NUL -w 'Mediapartners www.online / -> %{http_code}`n' -A 'Mediapartners-Google' 'https://www.le-francais.online/'
& curl.exe -s -o NUL -w 'Googlebot bootstrap.css -> %{http_code}`n' -A $gbotMobile 'https://www.le-francais.online/static/components/css/bootstrap.css'
Write-Output "--- files.online PDF (expect 200, NO X-Robots-Tag) ---"
(& curl.exe -sI https://files.le-francais.online/resumes/resume_ann-06.pdf) | Select-String -Pattern '^HTTP/|X-Robots-Tag|Access-Control-Allow-Origin'
Write-Output "--- video.online (expect X-Robots-Tag: noindex, nofollow) ---"
(& curl.exe -sI https://video.le-francais.online/) | Select-String -Pattern '^HTTP/|X-Robots-Tag'
Write-Output "--- www.le-francais.eu canonical ---"
(& curl.exe -s https://www.le-francais.eu/) | Select-String -Pattern 'rel="canonical"'
```

- [ ] **Step 2: 60-Second Emergency Rollback Playbook (Run ONLY if Step 1 fails — BEFORE GSC Change of Address)**

```powershell
# 1. Restore FirstVDS Nginx configs & reload:
ssh -o BatchMode=yes <ssh-user>@<firstvds-ip> "cp -a /root/dayX-backup/online-gate-map.conf /etc/nginx/conf.d/online-gate-map.conf && cp -a /root/dayX-backup/cors-and-internal.conf /etc/nginx/vhosts-resources/files.le-francais.online/cors-and-internal.conf && cp -a /root/dayX-backup/le-francais.online.conf /root/dayX-backup/le-francais.ru.conf /root/dayX-backup/courses.le-francais.ru.conf /root/dayX-backup/files.le-francais.ru.conf /root/dayX-backup/chat.le-francais.ru.conf /etc/nginx/vhosts/www-root/ && nginx -t && systemctl reload nginx"
# 2. Restore Orange Pi Caddyfile & reload:
ssh -o BatchMode=yes -p <ssh-port> -i "<ssh-key>" <ssh-user>@<orange-pi-ip> "cp -a /etc/caddy/Caddyfile.bak.dayX /etc/caddy/Caddyfile && caddy validate --config /etc/caddy/Caddyfile && systemctl reload caddy"
# 3. Revert single-row django_site & wagtailcore_site in PostgreSQL back to www.le-francais.ru / courses.le-francais.ru.
```

- [ ] **Step 3: Execute External SEO, AdSense & Analytics Console Actions (Only after Step 1 passes 100%)**

1. **Google Search Console (`le-francais.online` & `le-francais.ru`):**
   - In `le-francais.online` property -> **URL Inspection** -> test live URL `https://www.le-francais.online/` and `https://www.le-francais.online/conjugaison/avoir/`. Confirm *URL is available to Google*, rendered screenshot loads Bootstrap CSS cleanly, and canonical is `.online`.
   - In `le-francais.online` property -> **Sitemaps** -> submit `https://www.le-francais.online/sitemap.xml`.
   - **Keep** old `.ru` sitemaps submitted inside `le-francais.ru` property for 60 days so Googlebot rapidly crawls `.ru` `301`s across all verb conjugation pages.
   - In `le-francais.ru` property -> **Settings -> Change of Address** -> select `le-francais.online` -> **Validate & Update**.
2. **Google AdSense:**
   - Open *Sites -> `le-francais.online`* -> verify `ads.txt` shows Authorized -> check **"I confirm I have fixed the issues"** -> click **Request review**.
3. **Yandex Webmaster & Bing Webmaster Tools:**
   - In **Yandex Webmaster** (`https://www.le-francais.ru`): *Indexing -> Move site (Переезд сайта)* -> select verified `https://www.le-francais.online`.
   - In **Bing Webmaster Tools**: import `le-francais.online` from Google Search Console and submit `https://www.le-francais.online/sitemap.xml`.
4. **GTM (`GTM-WC2Q4XT`), GA4 & Yandex Metrika:**
   - In `GTM-WC2Q4XT` -> verify GA4 Google Tag `cookie_domain` is `auto` and no triggers filter strictly on `Page Hostname contains le-francais.ru`.
   - In GA4 Admin -> *Data Streams -> Configure tag settings -> Configure your domains* -> include `le-francais.online` and `le-francais.ru`; in *List unwanted referrals* ensure `securepay.tinkoff.ru` and `securepay.tbank.ru` are listed.
   - In Yandex Metrika counter settings -> add `www.le-francais.online` (and `courses.le-francais.online`) as counter domains.
5. **External Brand Citations (Google AI Overviews & Knowledge Graph):**
   - Update official project links from `.ru` to `https://www.le-francais.online` in VK (`vk.com/le_francais_ru`), Telegram (`t.me/le_francais`), YouTube channel description, Facebook group, and X/Twitter bio.
6. **T-Bank Merchant Dashboard (Optional Cleanup After 14 Days):**
   - Once ready to stop relying on the exempted `.ru` `/tinkoff/notification/` proxy, update `le-francais` T-Bank terminal `NotificationURL`, `SuccessURL`, and `FailURL` to `https://www.le-francais.online/...`.
