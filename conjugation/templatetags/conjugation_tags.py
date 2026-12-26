from django import template

from conjugation.utils import get_url_from_switches
from home.models import PageLayoutAdvertisementSnippet

register = template.Library()


@register.simple_tag()
def colored(html, tag_i, color_i, tag_b, color_b):
    return html.replace(
        '<i>', f'<{tag_i} style="color:{color_i};">'
    ).replace(
        '</i>', f'</{tag_i}>'
    ).replace(
        '<b>', f'<{tag_b} style="color:{color_b};">'
    ).replace('</b>', f'</{tag_b}>')


@register.assignment_tag(takes_context=True)
def option_url(context, option):
    feminin = context.dicts[3]['feminin']
    reflexive = context.dicts[3]['reflexive']
    passive = context.dicts[3]['passive']
    negative = context.dicts[3]['negative']
    question = context.dicts[3]['question']

    if option == 'gender':
        feminin = not feminin
    elif option == 'reflexive':
        reflexive = not reflexive
    elif option == 'passive':
        passive = not passive
    elif option == 'negative':
        negative = not negative
    elif option == 'question':
        question = not question

    infinitive = context.dicts[3]['v'].infinitive_no_accents

    return get_url_from_switches(infinitive, negative, question, passive, reflexive, feminin)


@register.inclusion_tag('tags/conjugation_advert_body.html', takes_context=True)
def conjugation_advertisement_body(context, code, google_unit=None, google_sizes=None):
    """With google_unit, our ad server comes first and Google fills the place when it has nothing to show."""
    try:
        request = context.get('request')
        user = request.user
        if user.is_authenticated and user.has_payed() and not code=='conjugations_sidebar_top':
            return dict(body=None)
        snippet:PageLayoutAdvertisementSnippet = PageLayoutAdvertisementSnippet.objects.filter(code=code).exclude(live=False).first()
        placements = [p.code for p in snippet.placements.all()]
        gpt_disabled = context.get('is_gpt_disabled')
        own_ads_first = google_unit is not None
        if gpt_disabled or (user.is_authenticated and user.has_payed()):
            google_unit = None
        return dict(body=snippet.body, snippet=snippet,
                    use_own_ads=gpt_disabled or own_ads_first,
                    google_unit=google_unit,
                    google_sizes=google_sizes,
                    request=context.get('request'),
                    utm_source=f"{snippet.code}",
                    placements=placements
                    )
    except:
        return dict(body=None)

@register.inclusion_tag('tags/conjugation_advert_head.html', takes_context=True)
def conjugation_advertisement_head(context, code):
    if context.get('is_gpt_disabled'):
        return dict(head=[])
    try:
        return dict(head=PageLayoutAdvertisementSnippet.objects.filter(code=code).exclude(live=False)[0].head)
    except:
        return dict(head=[])
