"""schema.org data (JSON-LD) of a verb page: what it teaches and where it is on the site."""
import html

from django.template.loader import render_to_string
from django.urls import reverse


def verb_page_schema(request, context):
    """Describe the page with the same title, description and address that its <head> shows."""
    verb, suffix = context['v'], context['form_suffix']
    site = 'https://' + request.get_host()
    url = 'https://' + request.build_absolute_uri(request.path).split('://', 1)[1]

    if context['reflexive']:
        shown_verb = verb.reflexiveverb.infinitive
    elif context['pronoun']:
        shown_verb = "s'en " + verb.infinitive
    else:
        shown_verb = verb.infinitive

    crumbs = [
        ('Главная', site + '/'),
        ('Спряжение французских глаголов', site + reverse('conjugation:index')),
    ]
    forms = verb.single_forms()
    if suffix and forms:
        base_name = verb.reflexiveverb.infinitive if forms[0].key == 'reflexive' else verb.infinitive
        crumbs += [(base_name, site + forms[0].url), (suffix, url)]
    else:
        crumbs.append((shown_verb, url))

    def text(template):
        # The templates escape for HTML, JSON needs the plain text
        return html.unescape(render_to_string('conjugation/' + template, context)).strip()

    return {
        '@context': 'https://schema.org',
        '@graph': [{
            '@type': ['WebPage', 'LearningResource'],
            '@id': url + '#webpage',
            'url': url,
            'name': text('conjugation_title.html'),
            'description': text('conjugation_descritpion.html'),
            'inLanguage': 'ru',
            'isPartOf': {'@id': site + '/#website'},
            'isAccessibleForFree': True,
            'learningResourceType': 'Таблица спряжения',
            'teaches': ('Спряжение глагола %s %s' % (shown_verb, suffix)).strip(),
            'about': {'@type': 'DefinedTerm', 'name': shown_verb, 'inLanguage': 'fr'},
            'breadcrumb': {
                '@type': 'BreadcrumbList',
                'itemListElement': [
                    {'@type': 'ListItem', 'position': position, 'name': name, 'item': item}
                    for position, (name, item) in enumerate(crumbs, 1)
                ],
            },
        }],
    }
