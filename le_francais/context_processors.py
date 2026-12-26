from django.conf import settings

from home.utils import is_country_ad_blocked, is_gpt_disabled


def geoip(request):
    if 'geoip' in request.session:
        return {
            'country_name': request.session['geoip'].get('country_name'),
            'country_code': request.session['geoip'].get('country_code'),
            'city': request.session['geoip'].get('city'),
            'region': request.session['geoip'].get('region')
        }
    else:
        return {
            'country_name': None,
            'country_code': None,
            'city': None,
            'region': None
        }

def gpt_disabled(request):
    return {
        'is_gpt_disabled': is_gpt_disabled(request),
        'is_country_ad_blocked': is_country_ad_blocked(request),
    }

def courses_base_url(request):
    from le_francais.domains import get_courses_base_url
    return {
        'COURSES_BASE_URL': get_courses_base_url(request)
    }

def forum_editor_legacy(request):
    return {
        'forum_editor_legacy': settings.FORUM_EDITOR_LEGACY or request.GET.get('editor') == 'legacy'
    }

def verbs_trainer_legacy(request):
    return {
        'verbs_trainer_legacy': settings.VERBS_TRAINER_LEGACY
    }
