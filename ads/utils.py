import dateutil.parser
from dateutil.parser import isoparse
from django.utils import timezone


def parsed_media_query_to_str(media_query:list) -> str:
    """
    [
    ('wgt', '800px', '320px'),
    ('vlt', '321px', '100%'),
    (None, None, '1px')
    ]
    """
    result = ''
    for type_name, type_details, size in media_query:
        if type_name is not None and type_name != '':
            result += f'({type_name}: {type_details}) {size}, '
        else:
            result += f'{size}, '
    return result[:-2]

LABELS_DAYS_LIMIT = 1
CAPPINGS_DAYS_LIMIT = 31

def clear_session_data(session):
    # clear labels
    ads_labels = session.get('ads_labels', {})
    if isinstance(ads_labels, dict):
        for page_view_id, labels_data in list(ads_labels.items()):
            if (
                not isinstance(labels_data, dict)
                or labels_data.get('datetime') is None
                or (timezone.now() - isoparse(labels_data['datetime'])).days > LABELS_DAYS_LIMIT
            ):
                del session['ads_labels'][page_view_id]

    # clear cappings
    ads_cappings = session.get('ads_cappings', {})
    if isinstance(ads_cappings, dict):
        for line_item_name, cappings_data in list(ads_cappings.items()):
            if not isinstance(cappings_data, dict) or not isinstance(cappings_data.get('times'), list):
                del session['ads_cappings'][line_item_name]
                continue
            for i, time in reversed(list(enumerate(cappings_data['times']))):
                if (timezone.now() - isoparse(time)).days > CAPPINGS_DAYS_LIMIT:
                    del cappings_data['times'][i]
            if len(cappings_data['times']) == 0:
                del session['ads_cappings'][line_item_name]


def merge_ads_session_state(session_data, db_session_data):
    if not db_session_data or not isinstance(db_session_data, dict):
        return

    db_labels = db_session_data.get('ads_labels')
    if isinstance(db_labels, dict) and db_labels:
        cur_labels = session_data.get('ads_labels')
        merged_labels = dict(cur_labels) if isinstance(cur_labels, dict) else {}
        for pv_id, pv_data in db_labels.items():
            if not isinstance(pv_data, dict):
                continue
            if pv_id not in merged_labels or not isinstance(merged_labels[pv_id], dict):
                merged_labels[pv_id] = {
                    'labels': list(pv_data.get('labels') or []),
                    'datetime': pv_data.get('datetime'),
                }
            else:
                cur_pv = merged_labels[pv_id]
                combined = sorted(
                    set(cur_pv.get('labels') or []) | set(pv_data.get('labels') or [])
                )
                dts = [d for d in (cur_pv.get('datetime'), pv_data.get('datetime')) if d]
                merged_labels[pv_id] = {
                    'labels': combined,
                    'datetime': max(dts) if dts else None,
                }
        session_data['ads_labels'] = merged_labels

    db_cappings = db_session_data.get('ads_cappings')
    if isinstance(db_cappings, dict) and db_cappings:
        cur_cappings = session_data.get('ads_cappings')
        merged_cappings = dict(cur_cappings) if isinstance(cur_cappings, dict) else {}
        for li_name, cap_data in db_cappings.items():
            if not isinstance(cap_data, dict):
                continue
            if li_name not in merged_cappings or not isinstance(merged_cappings[li_name], dict):
                merged_cappings[li_name] = {
                    'first_time': cap_data.get('first_time'),
                    'last_time': cap_data.get('last_time'),
                    'times': list(cap_data.get('times') or []),
                }
            else:
                cur_cap = merged_cappings[li_name]
                combined_times = sorted(
                    set(cur_cap.get('times') or []) | set(cap_data.get('times') or [])
                )
                first_candidates = [
                    t for t in (cur_cap.get('first_time'), cap_data.get('first_time')) if t
                ]
                if combined_times:
                    first_candidates.append(combined_times[0])
                last_candidates = [
                    t for t in (cur_cap.get('last_time'), cap_data.get('last_time')) if t
                ]
                if combined_times:
                    last_candidates.append(combined_times[-1])
                merged_cappings[li_name] = {
                    'first_time': min(first_candidates) if first_candidates else None,
                    'last_time': max(last_candidates) if last_candidates else None,
                    'times': combined_times,
                }
        session_data['ads_cappings'] = merged_cappings


def parse_capping_times(times):
    parsed_times = []
    for time in times:
        parsed_times.append(
            dateutil.parser.isoparse(time) if isinstance(time,
                                                         str) else time)
    return parsed_times


def calculate_times(times, now=None):
    if now is None:
        now = timezone.now()
    in_day = 0
    in_week = 0
    in_month = 0
    for time in times:
        if isinstance(time, str):
            time = isoparse(time)
        delta = now - time
        if delta.days < 30:
            in_month += 1
        if delta.days < 7:
            in_week += 1
        if delta.days < 1:
            in_day += 1
    return in_day, in_week, in_month
