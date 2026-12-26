import random
from functools import reduce
from operator import concat
from typing import Dict, List

from dateutil.parser import isoparse
from django.contrib.postgres.aggregates import ArrayAgg
from django.db import router, transaction
from django.db.models import F, Q, Count, Func
from django.http import JsonResponse, HttpResponseNotFound, \
    HttpResponseRedirect, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.generic import RedirectView, TemplateView
from user_sessions.models import Session as UserSession

from home.utils import is_gpt_disabled

from .consts import LOG_TYPE_VIEW, LOG_TYPE_CLICK
from .models import Creative, LineItem, Log
from .utils import clear_session_data, calculate_times, merge_ads_session_state


class AdCounterRedirectView(RedirectView):
    """
    ?utm_campaign=campaign&utm_medium=medium&utm_source=source
    """
    def get_redirect_url(self, *args, **kwargs):
        user = self.request.user
        creative = get_object_or_404(Creative, uuid=kwargs['uuid'])
        line_item = creative.line_item
        utm_campaign = creative.utm_campaign or creative.line_item.utm_campaign
        if utm_campaign is not None:
            utm_campaign = f"utm_campaign={utm_campaign}"
        utm_medium = creative.utm_medium or creative.line_item.utm_medium
        if utm_medium is not None:
            utm_medium = f"utm_medium={utm_medium}"
        if 'utm_source' in kwargs:
            utm_source = f"utm_source={kwargs['utm_source']}"
        else:
            utm_source = None
        #
        # if creative.utm_source is not None:
        #     utm_source = f"utm_source={creative.utm_source}"

        log_id = kwargs.get('log_id', None)
        if log_id is not None:
            try:
                log_object = Log.objects.get(pk=log_id)
                log_object.clicked = True
                log_object.click_datetime = timezone.now()
                log_object.save(update_fields=['clicked', 'click_datetime'])
            except Log.DoesNotExist:
                pass

        get_args = [utm_campaign, utm_medium, utm_source]
        get_string = "?" + "&".join([a for a in get_args if a is not None])
        url = creative.image_click_through_url
        if not url:
            url = "https://example.com"
        return url + get_string


class TestView(TemplateView):
    template_name = 'ads/test.html'

CAPPING_EMPTY = {
    'first_time': None,
    'last_time': None,
    'times': []
}
LABELS_EMPTY = {
    'labels': [],
    'datetime': None
}

IMAGE_CREATIVE_MIN_FIT_RATIO = 0.8


def _is_image_creative(creative: Creative) -> bool:
    return not creative.fluid and not creative.html and not creative.iframe


def _matches_fixed_pairs(creative: Creative, fixed_pairs) -> bool:
    cw = creative.width
    ch = creative.height
    if cw is None or ch is None:
        return False
    if (cw, ch) in fixed_pairs:
        return True
    if not _is_image_creative(creative):
        return False
    for sw, sh in fixed_pairs:
        if sw is None or sh is None or sw <= 0 or sh <= 0:
            continue
        if (
            sw * IMAGE_CREATIVE_MIN_FIT_RATIO <= cw <= sw
            and sh * IMAGE_CREATIVE_MIN_FIT_RATIO <= ch <= sh
        ):
            return True
    return False


def _parse_creative_sizes(raw_sizes, max_width):
    fixed_width_sizes = []
    fluid_sizes = []
    for size in raw_sizes:
        if not isinstance(size, str) or size.count(':') != 1:
            continue
        size_str, fluid_str = size.split(':')
        if size_str.count('x') != 1:
            continue
        width_str, height_str = size_str.split('x')
        try:
            width = int(width_str) if width_str != 'null' else None
            height = int(height_str) if height_str != 'null' else None
        except ValueError:
            continue
        fluid = fluid_str == 'true'
        if not fluid and width is not None:
            fixed_width_sizes.append(
                {'width': width, 'height': height, 'fluid': fluid})
        else:
            fluid_sizes.append(
                {'width': width, 'height': height, 'fluid': fluid})

    fixed_width_sizes = [x for x in fixed_width_sizes if x['width'] <= max_width]
    fixed_width_sizes.sort(key=lambda x: x['width'], reverse=True)
    return fluid_sizes + fixed_width_sizes


def get_creative_dict(request) -> Dict:
    name = request.GET.get('ad_unit_name')
    placements = [p for p in request.GET.getlist('placement') if p]
    raw_sizes = [s for s in request.GET.getlist('sizes') if s]
    geoip = request.session.get('geoip') or {}
    country_code = geoip.get('country_code')
    city = geoip.get('city')
    utm_source = request.GET.get('ad_unit_utm_source')
    try:
        max_width = float(request.GET.get('max_width'))
    except (ValueError, TypeError):
        max_width = 10000
    page_view_id = request.GET.get('page_view_id')
    exclude_labels = [l for l in request.GET.getlist('exclude_labels') if l]
    now = timezone.now()
    now_isoformat = now.isoformat()
    line_items = LineItem.objects.filter(disable=False).order_by('-priority')
    if not is_gpt_disabled(request):
        line_items = line_items.exclude(only_when_google_disabled=True)

    # line_items = line_items.filter(
    #     Q(targeting_country__isnull=True) | Q(targeting_country__contains=[country_code], targeting_invert=False)
    # ).exclude(
    #     targeting_country__contains=[country_code], targeting_invert=True
    # ).filter(
    #     Q(targeting_city__isnull=True) | Q(targeting_city__contains=[city], targeting_invert=False)
    # ).exclude(
    #     targeting_city__contains=[country_code], targeting_invert=True
    # )

    if country_code is not None:
        line_items = line_items.exclude(targeting_countries__contains=[country_code], targeting_invert=True).filter(
            Q(targeting_invert=True) | Q(targeting_countries__contains=[country_code]) | Q(targeting_countries__len=0)
        )
    else:
        line_items = line_items.filter(targeting_countries__len=0)
    if city is not None:
        line_items = line_items.exclude(targeting_cities__contains=[city], targeting_invert=True).filter(
            Q(targeting_invert=True) | Q(targeting_cities__contains=[city]) | Q(targeting_cities__len=0)
        )
    else:
        line_items = line_items.filter(targeting_cities__len=0)

    if name:
        line_items = line_items.filter(
            Q(ad_units__contains=[name]) | Q(
                ad_units__len=0
            )
        )
    else:
        line_items = line_items.filter(
            ad_units__len=0
        )
    if placements:
        # line_items = line_items.exclude(placements__code__in=[placements], placements_inverted=True).filter(
        #     Q(placements__code__in=[placements], placements_inverted=False) | Q(placements__isnull=True, placements_inverted=False)
        # )
        line_items = line_items.exclude(placements__code__in=placements, placements_inverted=True)
        line_items = line_items.filter(
            Q(placements_inverted=True) | Q(placements__code__in=placements, placements_inverted=False) | Q(placements__isnull=True)
        )

        line_items = line_items.annotate(placements_and_arr=ArrayAgg('placements_and')).annotate(
            placements_and_len=Func(F('placements_and_arr'), function='CARDINALITY')
        ).exclude(placements_and_arr__contains=placements, placements_and_len=len(placements))

        line_items = line_items.filter(Q(placements_and_inverted=True) | Q(
            placements_and_arr__contains=placements, placements_and_inverted=False, placements_and_len=len(placements)
        ) | Q(placements_and__isnull=True))
    else:
        line_items = line_items.filter(
            Q(placements_inverted=True) | Q(placements__isnull=True)
        ).distinct()

    if request.user.is_authenticated:
        line_items = line_items.exclude(
            do_not_display_to_registered_users=True
        )

        if request.user.donation_set.filter(cancelled=False).exists():
            last_donation_days_ago = (
                        timezone.now() - request.user.donation_set.filter(
                    cancelled=False).order_by(
                    "datetime_creation").last().datetime_creation).days
            line_items = line_items.exclude(
                Q(do_not_display_to_donating_users=True
                  ) | Q(
                    do_not_display_to_donating_users_days_ago__gt=last_donation_days_ago))

        if request.user.has_payed():
            line_items = line_items.exclude(
                do_not_display_to_paying_users=True
            )
        else:
            line_items = line_items.exclude(
                display_to_paying_users=True
            )

    if request.user.is_anonymous:
        line_items = line_items.exclude(
            do_not_display_to_anonymous_users=True
        )

    if line_items.count() == 0:
        return {'empty': True, 'country_code': country_code, 'city': city,
                'name': name, 'placements': placements,
                'is_authenticated': request.user.is_authenticated}

    from le_francais.session_flags import get_was_on_conjugations, get_was_on_pages

    session = request.session
    was_on_pages:dict = get_was_on_pages(request)
    was_on_conjugations = get_was_on_conjugations(request)

    if was_on_pages:
        for page, data in was_on_pages.items():
            last_time = isoparse(data['last_time'] or data['first_time'])
            days_ago = (timezone.now() - last_time).days

            line_items = line_items.exclude(
                less_than_n_days_ago=True, less_than_n_days_ago_value__gt=days_ago, do_not_show_to__contains=[page]
            ).exclude(less_than_n_days_ago=False, do_not_show_to__contains=[page])

    if was_on_conjugations:
        line_items = line_items.exclude(
            do_not_show_if_was_on_conjugations=True)

    line_items_list:List[LineItem] = list(line_items)

    def _select_and_record():
        session_key = getattr(session, 'session_key', None)
        if session_key and hasattr(session, 'decode'):
            using = router.db_for_write(UserSession)
            existing = (
                UserSession.objects.using(using)
                .select_for_update()
                .filter(session_key=session_key)
                .first()
            )
            if existing is not None:
                try:
                    db_data = session.decode(existing.session_data)
                except Exception:
                    db_data = {}
                merge_ads_session_state(session, db_data)

        # cappings filtering
        cappings = session.get('ads_cappings', {})
        if not isinstance(cappings, dict):
            cappings = {}
        if request.user.is_staff:
            eligible_line_items = list(line_items_list)
        else:
            eligible_line_items = list(filter(
                lambda li: li.check_cappings(
                    [isoparse(t) for t in cappings.get(
                        li.name,
                        {
                            'first_time': None,
                            'last_time': None,
                            'times': []
                        }
                    )['times']]
                ),
                line_items_list
            ))

        creatives = Creative.objects.select_related('line_item').filter(
            line_item_id__in=[li.pk for li in eligible_line_items], disable=False
        ).order_by('-line_item__priority')

        sizes = _parse_creative_sizes(raw_sizes, max_width)

        if raw_sizes and not sizes:
            creatives_list = []
        elif sizes:
            heights = [s['height'] for s in sizes if s['height'] is not None]
            heights.sort()
            max_height = heights[-1] if heights else 0
            fixed_pairs = [(s['width'], s['height']) for s in sizes if not s['fluid']]
            has_fluid_slot = any(s['fluid'] for s in sizes)
            creatives_list = list(filter(
                lambda c: (
                    (
                        not c.fluid
                        and _matches_fixed_pairs(c, fixed_pairs)
                        and c.width <= max_width
                    )
                    or (
                        c.fluid
                        and (has_fluid_slot or not c.iframe)
                        and (c.height is None or c.height == 0 or max_height == 0 or c.height <= max_height)
                        and c.width <= max_width
                    )
                ),
                creatives
            ))
        else:
            creatives_list = list(filter(
                lambda c: (c.width is not None and c.width <= max_width),
                creatives
            ))

        # labels filtering
        used_labels: dict = session.get('ads_labels', {})
        if not isinstance(used_labels, dict):
            used_labels = {}
        session_page_labels = (
            used_labels[page_view_id].get('labels', [])
            if (page_view_id and page_view_id in used_labels and isinstance(used_labels[page_view_id], dict))
            else []
        )
        blocked_labels = set(session_page_labels) | set(exclude_labels)
        if blocked_labels:
            creatives_list = list(filter(
                lambda x: not (set(x.labels) & blocked_labels
                               or set(x.line_item.labels) & blocked_labels),
                creatives_list
            ))
        if page_view_id and page_view_id not in used_labels:
            used_labels[page_view_id] = {
                'labels': [],
                'datetime': now_isoformat
            }

        if not creatives_list:
            return None, {
                'empty': True, 'was_on_pages': was_on_pages, 'was_on_conjugations': was_on_conjugations,
                'cappings': cappings, 'sizes': sizes, 'used_labels': used_labels, 'page_view_id': page_view_id
            }

        chosen_line_items = list(set(c.line_item for c in creatives_list))
        chosen_line_items.sort(key=lambda item: item.priority, reverse=True)
        if len(chosen_line_items) > 1:
            chosen_line_item = random.choice(reduce(
                concat, [[l]*l.priority for l in chosen_line_items]
            ))
            creatives_list = [c for c in creatives_list if c.line_item_id == chosen_line_item.pk]

        if sizes:
            pass
        else:
            creatives_list.sort(key=lambda c: c.width, reverse=True)
            max_chosen_width = creatives_list[0].width
            creatives_list = [c for c in creatives_list if c.width == max_chosen_width or c.fluid]

        max_creative_priority = max(c.priority for c in creatives_list)
        creatives_with_max_priority = [c for c in creatives_list if c.priority==max_creative_priority]
        chosen_creative: Creative = random.choice(creatives_with_max_priority)
        # TODO: choosing by random

        # storing labels
        chosen_labels = set(chosen_creative.labels) | set(
            chosen_creative.line_item.labels)
        if page_view_id:
            if chosen_labels:
                used_labels[page_view_id]['labels'] = list(
                    set(used_labels[page_view_id]['labels']) | chosen_labels
                )
                used_labels[page_view_id]['datetime'] = now_isoformat
            session['ads_labels'] = used_labels

        # storing cappings
        existing_cap = cappings.get(chosen_creative.line_item.name)
        if isinstance(existing_cap, dict):
            line_item_capping = {
                'first_time': existing_cap.get('first_time'),
                'last_time': now_isoformat,
                'times': list(existing_cap.get('times') or []) + [now_isoformat],
            }
        else:
            line_item_capping = {
                'first_time': now_isoformat,
                'last_time': now_isoformat,
                'times': [now_isoformat],
            }
        cappings_day, cappings_week, cappings_month = calculate_times(line_item_capping['times'], now)
        if not request.user.is_staff or 'test' in request.GET:
            cappings = dict(cappings)
            cappings[chosen_creative.line_item.name] = line_item_capping
            session['ads_cappings'] = cappings

        clear_session_data(session)
        request.session = session
        if session_key and hasattr(session, 'save'):
            session.save()

        return (chosen_creative, chosen_labels, sizes, cappings_day, cappings_week, cappings_month), None

    if getattr(session, 'session_key', None) and hasattr(session, 'decode'):
        with transaction.atomic(using=router.db_for_write(UserSession)):
            selection, empty_result = _select_and_record()
    else:
        selection, empty_result = _select_and_record()

    if empty_result is not None:
        return empty_result

    chosen_creative, chosen_labels, sizes, cappings_day, cappings_week, cappings_month = selection

    geoip_dict = request.session.get('geoip', None)
    if geoip_dict:
        country = geoip_dict.get('country_name')
        city = geoip_dict.get('city')
    else:
        country = None
        city = None
    log_object = Log.objects.create(
        log_type=LOG_TYPE_VIEW,
        creative=chosen_creative,
        line_item=chosen_creative.line_item,
        user=request.user if request.user.is_authenticated else None,
        ip=session.ip,
        country=country,
        city=city,
        ad_unit_name=name,
        ad_unit_placements=placements,
        utm_data={
            "utm_campaign": chosen_creative.utm_campaign or chosen_creative.line_item.utm_campaign,
            "utm_medium": chosen_creative.utm_medium or chosen_creative.line_item.utm_medium,
            "utm_source": chosen_creative.utm_source or utm_source
        },
        capping_status_day=cappings_day,
        capping_status_week=cappings_week,
        capping_status_month=cappings_month
    )

    return {'empty': False,
            'body_html': chosen_creative.serve_body(request, utm_source, log_object.pk),
            'head_html': chosen_creative.serve_head(request, sizes),
            'utm_source': utm_source, 'log_id': log_object.pk,
            'labels': sorted(chosen_labels),
            }

def get_creative(request):
    creative_dict = get_creative_dict(request)
    if creative_dict['empty']:
        return JsonResponse(data=creative_dict, status=404)
    else:
        return JsonResponse(data=creative_dict)


def image_redirect(request, uuid):
    creative = get_object_or_404(Creative, uuid=uuid)
    return HttpResponseRedirect(creative.get_image_url())

def image_click_through(request, uuid):
    creative = get_object_or_404(Creative, uuid=uuid)
    return HttpResponseRedirect(creative.image_click_through_url)


def creative_get_iframe(request, uuid, log_id):
    creative = get_object_or_404(Creative, uuid=uuid)
    html = creative.get_iframe_content(int(log_id))
    return HttpResponse(html, content_type='text/html')
