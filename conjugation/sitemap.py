from django.contrib.sitemaps import Sitemap

from .coverbe import normalize_verb
from .models import CoverbeArticle, Verb


class ConjugationSitemap(Sitemap):
    """The single forms of every verb. Combinations of forms are left out on purpose."""
    limit = 2000  # verbs; each has up to 6 pages

    def items(self):
        # Not by count: it grows with every visit, which would move verbs from one sitemap page to another
        verbs = Verb.objects.order_by('pk').select_related('reflexiveverb').defer('html_sizes')
        # Verbs that differ only in accents share their pages. Like views.verb_page,
        # take the one marked as the first homonym, or else the first one.
        by_address = {}
        for verb in verbs:
            address = (verb.infinitive_no_accents, verb.homonym == 2)
            if address not in by_address or (verb.homonym == 1 and by_address[address].homonym != 1):
                by_address[address] = verb
        return list(by_address.values())

    def _urls(self, page, protocol, domain):
        verbs = self.paginator.page(page).object_list
        changed = dict(
            CoverbeArticle.objects
            .filter(verb__in=[normalize_verb(verb.infinitive) for verb in verbs], changed_at__isnull=False)
            .values_list('verb', 'changed_at'))
        urls = []
        for verb in verbs:
            for i, form in enumerate(verb.single_forms()):
                urls.append({
                    'item': verb,
                    'location': '%s://%s%s' % (protocol, domain, form.url),
                    'lastmod': changed.get(normalize_verb(verb.infinitive)),
                    'changefreq': None,
                    'priority': '0.5' if i else '0.6',
                })
        dates = [url['lastmod'] for url in urls]
        if dates and None not in dates:
            self.latest_lastmod = max(dates)
        return urls
