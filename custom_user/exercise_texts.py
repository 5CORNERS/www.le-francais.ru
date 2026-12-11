import os
import re
import json
import math
import urllib.parse
from collections import OrderedDict
from django.conf import settings
from custom_user.exercise_proofreader import proofread_text

TABLE_PATH = os.path.join(settings.BASE_DIR, 'home', 'data', 'all_learning_apps_table.txt')
CACHE_APPS_DIR = os.path.join(settings.BASE_DIR, 'home', 'data', 'learning_apps_cache', 'apps')
SUGGESTIONS_PATH = os.path.join(settings.BASE_DIR, 'home', 'data', 'exercise_text_suggestions.json')
REMOTE_BASE = '/var/www/www-root/data/www/files.le-francais.ru/learning-apps'

_ALL_EXERCISES_CACHE = None


def lesson_sort_key(les):
    s = str(les).strip()
    m = re.match(r'^(\d+)(.*)$', s)
    if m:
        num = int(m.group(1))
        suffix = m.group(2)
        return (num, suffix)
    return (999999, s)


def clear_exercises_cache():
    global _ALL_EXERCISES_CACHE
    _ALL_EXERCISES_CACHE = None


def _update_cache_item(app_id, field, value):
    global _ALL_EXERCISES_CACHE
    if _ALL_EXERCISES_CACHE is None:
        return
    for ex in _ALL_EXERCISES_CACHE:
        if ex['app_id'] == app_id:
            ex[field] = value
            # Update suggestion active state if exists
            if 'suggestions' in ex and field in ex['suggestions']:
                sugg = ex['suggestions'][field]
                if value.strip() == sugg.get('suggested', '').strip():
                    del ex['suggestions'][field]
            break


def load_suggestions():
    if os.path.exists(SUGGESTIONS_PATH):
        try:
            with open(SUGGESTIONS_PATH, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def _extract_text_param(initparams, param_name):
    for pair in initparams.split('&'):
        idx = pair.find('=')
        if idx != -1 and pair[:idx] == param_name:
            val = urllib.parse.unquote(pair[idx+1:])
            if val.startswith('text|'):
                val = val[5:]
            if val.endswith('|'):
                val = val[:-1]
            return val
    return ''


def get_all_lessons_summary():
    """
    Returns a sorted list of dicts: [{'lesson': 1, 'count': 5, 'sugg_count': 3}, ...]
    based on home/data/all_learning_apps_table.txt and exercise_text_suggestions.json
    """
    if not os.path.exists(TABLE_PATH):
        return []

    suggs = load_suggestions()
    lesson_sugg_counts = {}
    for aid, s_data in suggs.items():
        les = s_data.get('lesson')
        field_count = len(s_data.get('suggestions', {}))
        if les is not None and field_count > 0:
            lesson_sugg_counts[les] = lesson_sugg_counts.get(les, 0) + field_count

    counts = OrderedDict()
    with open(TABLE_PATH, 'r', encoding='utf-8') as f:
        for line in f:
            parts = line.strip().split('\t')
            if len(parts) >= 3 and parts[0]:
                raw_les = parts[0].strip()
                if re.match(r'^\d+', raw_les):
                    les = int(raw_les) if raw_les.isdigit() else raw_les
                    counts[les] = counts.get(les, 0) + 1

    sorted_counts = sorted(counts.items(), key=lambda item: lesson_sort_key(item[0]))
    return [{
        'lesson': k,
        'count': v,
        'sugg_count': lesson_sugg_counts.get(k, 0)
    } for k, v in sorted_counts]


def get_all_exercises_data(force_reload=False):
    """
    Loads all exercise objects across all lessons, cached in-memory.
    """
    global _ALL_EXERCISES_CACHE
    if _ALL_EXERCISES_CACHE is not None and not force_reload:
        return _ALL_EXERCISES_CACHE

    if not os.path.exists(TABLE_PATH):
        return []

    matched = []
    with open(TABLE_PATH, 'r', encoding='utf-8') as f:
        for line in f:
            parts = line.strip().split('\t')
            if len(parts) >= 3 and parts[0]:
                raw_les = parts[0].strip()
                if re.match(r'^\d+', raw_les):
                    les = int(raw_les) if raw_les.isdigit() else raw_les
                    try:
                        num = int(parts[1])
                    except ValueError:
                        num = parts[1].strip()
                    matched.append((les, num, parts[2].strip()))

    matched.sort(key=lambda x: (lesson_sort_key(x[0]), x[1] if isinstance(x[1], int) else 999))
    suggestions_data = load_suggestions()

    exercises = []
    for les, num, app_id in matched:
        index_path = os.path.join(CACHE_APPS_DIR, app_id, 'index.html')
        tasktext = ''
        helptext = ''
        feedback = ''
        titel = ''
        untertitel = ''
        title = f"{les}.{num}."
        tool = ''

        if os.path.exists(index_path):
            try:
                with open(index_path, 'r', encoding='utf-8') as f:
                    content = f.read()

                m = re.search(r'var AppClientAppData\s*=\s*(\{.*?\});', content, re.DOTALL)
                if m:
                    data = json.loads(m.group(1))
                    tasktext = data.get('tasktext') or ''
                    helptext = data.get('helptext') or ''
                    title = data.get('title') or title
                    tool = data.get('tool') or ''

                    # Extract feedback from initparameters or top-level key
                    initparams = data.get('initparameters') or ''
                    fb_match = re.search(r'(?:^|&)feedback=([^&]*)', initparams)
                    if fb_match:
                        feedback = urllib.parse.unquote(fb_match.group(1))
                    elif data.get('feedback'):
                        feedback = data.get('feedback') or ''

                    titel = _extract_text_param(initparams, 'titel')
                    untertitel = _extract_text_param(initparams, 'untertitel')
            except Exception as e:
                tasktext = f"[Ошибка чтения данных: {e}]"

        app_suggs = suggestions_data.get(app_id, {}).get('suggestions', {})
        active_suggs = {}
        curr_map = {'tasktext': tasktext, 'helptext': helptext, 'feedback': feedback, 'titel': titel, 'untertitel': untertitel}
        for f, s_info in app_suggs.items():
            c_val = curr_map.get(f, '')
            if c_val.strip() == s_info.get('suggested', '').strip():
                continue
            if c_val != s_info.get('original'):
                _, fresh_reasons = proofread_text(c_val, field=f)
                if not fresh_reasons:
                    continue
            active_suggs[f] = s_info

        exercises.append({
            'id': app_id,
            'lesson': les,
            'number': num,
            'num_display': f"{les}.{num}",
            'app_id': app_id,
            'title': title,
            'tool': tool,
            'tasktext': tasktext,
            'helptext': helptext,
            'feedback': feedback,
            'titel': titel,
            'untertitel': untertitel,
            'suggestions': active_suggs,
        })

    _ALL_EXERCISES_CACHE = exercises
    return _ALL_EXERCISES_CACHE


def get_lesson_exercises_data(lesson_num):
    """
    Returns list of exercise objects for a given lesson number or identifier.
    """
    all_ex = get_all_exercises_data()
    return [e for e in all_ex if str(e['lesson']) == str(lesson_num)]


def get_filtered_exercises_page(field=None, non_empty=True, page=1, page_size=20, lesson=None, query=None):
    """
    Returns paginated and filtered list of exercises.
    Supports filtering by field (empty vs non-empty), lesson, and text query.
    """
    all_ex = get_all_exercises_data()
    filtered = all_ex

    if lesson is not None and str(lesson).strip():
        filtered = [e for e in filtered if str(e['lesson']) == str(lesson).strip()]

    if field:
        if field == 'all_suggestions':
            filtered = [e for e in filtered if e.get('suggestions')]
        elif non_empty:
            filtered = [e for e in filtered if bool(e.get(field, '').strip())]

    if query and query.strip():
        q = query.strip().lower()
        if field and field != 'all_suggestions':
            filtered = [e for e in filtered if q in e.get(field, '').lower()]
        else:
            filtered = [e for e in filtered if (
                q in e.get('app_id', '').lower() or
                q in e.get('num_display', '').lower() or
                q in e.get('tasktext', '').lower() or
                q in e.get('titel', '').lower() or
                q in e.get('helptext', '').lower() or
                q in e.get('feedback', '').lower()
            )]

    total_items = len(filtered)
    try:
        page_size = max(5, min(100, int(page_size)))
    except (ValueError, TypeError):
        page_size = 20

    total_pages = max(1, int(math.ceil(total_items / float(page_size))))
    try:
        page = max(1, min(total_pages, int(page)))
    except (ValueError, TypeError):
        page = 1

    start = (page - 1) * page_size
    end = start + page_size

    return {
        'page': page,
        'page_size': page_size,
        'total_items': total_items,
        'total_pages': total_pages,
        'exercises': filtered[start:end]
    }


def save_exercise_text(app_id, field, value):
    """
    Updates local index.html and uploads it to files.le-francais.ru via SFTP.
    field must be one of: 'tasktext', 'helptext', 'feedback', 'titel', 'untertitel'
    """
    if field not in ('tasktext', 'helptext', 'feedback', 'titel', 'untertitel'):
        raise ValueError(f"Unknown field: {field}")

    index_path = os.path.join(CACHE_APPS_DIR, app_id, 'index.html')
    if not os.path.exists(index_path):
        raise FileNotFoundError(f"Local exercise file not found: {index_path}")

    with open(index_path, 'r', encoding='utf-8') as f:
        content = f.read()

    m = re.search(r'(var AppClientAppData\s*=\s*)(\{.*?\})(;)', content, re.DOTALL)
    if not m:
        raise ValueError("AppClientAppData JSON block not found in index.html")

    prefix, json_str, suffix = m.group(1), m.group(2), m.group(3)
    data = json.loads(json_str)

    if field == 'tasktext':
        data['tasktext'] = value
    elif field == 'helptext':
        data['helptext'] = value
    elif field == 'feedback':
        data['feedback'] = value
        # Also update initparameters
        initparams = data.get('initparameters') or ''
        quoted_val = urllib.parse.quote(value)
        if re.search(r'(?:^|&)feedback=[^&]*', initparams):
            new_init = re.sub(r'((?:^|&)feedback=)[^&]*', r'\g<1>' + quoted_val, initparams)
        else:
            sep = '&' if initparams and not initparams.endswith('&') else ''
            new_init = initparams + f"{sep}feedback={quoted_val}"
        data['initparameters'] = new_init
    elif field in ('titel', 'untertitel'):
        initparams = data.get('initparameters') or ''
        pairs = initparams.split('&')
        found = False
        new_pairs = []
        encoded_val = f"text|{urllib.parse.quote(value)}|"
        for pair in pairs:
            if not pair:
                continue
            idx = pair.find('=')
            if idx != -1 and pair[:idx] == field:
                new_pairs.append(f"{field}={encoded_val}")
                found = True
            else:
                new_pairs.append(pair)
        if not found:
            new_pairs.append(f"{field}={encoded_val}")
        data['initparameters'] = '&'.join(new_pairs)

    new_json_str = json.dumps(data, ensure_ascii=False)
    new_content = content[:m.start(2)] + new_json_str + content[m.end(2):]

    with open(index_path, 'w', encoding='utf-8') as f:
        f.write(new_content)

    _update_cache_item(app_id, field, value)

    # Now upload to SFTP
    sftp_synced = False
    sftp_error = None
    try:
        host = os.environ.get('SFTP_FILES_LE_FRANCAIS_HOSTNAME')
        user = os.environ.get('SFTP_FILES_LE_FRANCAIS_USERNAME')
        passwd = os.environ.get('SFTP_FILES_LE_FRANCAIS_PASSWORD')

        if host and user and passwd:
            import pysftp
            cnopts = pysftp.CnOpts()
            cnopts.hostkeys = None
            with pysftp.Connection(host=host, username=user, password=passwd, cnopts=cnopts) as sftp:
                remote_dest = f"{REMOTE_BASE}/{app_id}/index.html"
                sftp.put(index_path, remote_dest)
                sftp_synced = True
    except Exception as e:
        sftp_error = str(e)

    return {
        'status': 'ok',
        'app_id': app_id,
        'field': field,
        'sftp_synced': sftp_synced,
        'sftp_error': sftp_error
    }


def save_exercise_texts_batch(items):
    """
    items: list of dicts [{'app_id': ..., 'field': ..., 'value': ...}]
    Groups changes by app_id so each local index.html is updated once,
    then uploads all changed files to SFTP in a single connection session.
    """
    if not items:
        return {'status': 'ok', 'saved_count': 0, 'sftp_synced': False}

    apps_updates = {}
    for it in items:
        app_id = it.get('app_id')
        field = it.get('field')
        value = it.get('value', '')
        if not app_id or field not in ('tasktext', 'helptext', 'feedback', 'titel', 'untertitel'):
            continue
        apps_updates.setdefault(app_id, {})[field] = value

    saved_app_ids = []
    for app_id, field_dict in apps_updates.items():
        index_path = os.path.join(CACHE_APPS_DIR, app_id, 'index.html')
        if not os.path.exists(index_path):
            continue

        with open(index_path, 'r', encoding='utf-8') as f:
            content = f.read()

        m = re.search(r'(var AppClientAppData\s*=\s*)(\{.*?\})(;)', content, re.DOTALL)
        if not m:
            continue

        prefix, json_str, suffix = m.group(1), m.group(2), m.group(3)
        data = json.loads(json_str)

        for field, value in field_dict.items():
            if field == 'tasktext':
                data['tasktext'] = value
            elif field == 'helptext':
                data['helptext'] = value
            elif field == 'feedback':
                data['feedback'] = value
                initparams = data.get('initparameters') or ''
                quoted_val = urllib.parse.quote(value)
                if re.search(r'(?:^|&)feedback=[^&]*', initparams):
                    new_init = re.sub(r'((?:^|&)feedback=)[^&]*', r'\g<1>' + quoted_val, initparams)
                else:
                    sep = '&' if initparams and not initparams.endswith('&') else ''
                    new_init = initparams + f"{sep}feedback={quoted_val}"
                data['initparameters'] = new_init
            elif field in ('titel', 'untertitel'):
                initparams = data.get('initparameters') or ''
                pairs = initparams.split('&')
                found = False
                new_pairs = []
                encoded_val = f"text|{urllib.parse.quote(value)}|"
                for pair in pairs:
                    if not pair:
                        continue
                    idx = pair.find('=')
                    if idx != -1 and pair[:idx] == field:
                        new_pairs.append(f"{field}={encoded_val}")
                        found = True
                    else:
                        new_pairs.append(pair)
                if not found:
                    new_pairs.append(f"{field}={encoded_val}")
                data['initparameters'] = '&'.join(new_pairs)

        new_json_str = json.dumps(data, ensure_ascii=False)
        new_content = content[:m.start(2)] + new_json_str + content[m.end(2):]

        with open(index_path, 'w', encoding='utf-8') as f:
            f.write(new_content)

        for f_name, f_val in field_dict.items():
            _update_cache_item(app_id, f_name, f_val)

        saved_app_ids.append(app_id)

    # Update suggestions database: remove suggestions for saved fields that are now clean
    try:
        suggs = load_suggestions()
        modified_suggs = False
        for app_id, field_dict in apps_updates.items():
            if app_id in suggs and 'suggestions' in suggs[app_id]:
                for f, val in field_dict.items():
                    if f in suggs[app_id]['suggestions']:
                        _, reasons = proofread_text(val, field=f)
                        if not reasons:
                            del suggs[app_id]['suggestions'][f]
                            modified_suggs = True
                if not suggs[app_id]['suggestions']:
                    del suggs[app_id]
                    modified_suggs = True
        if modified_suggs:
            with open(SUGGESTIONS_PATH, 'w', encoding='utf-8') as sf:
                json.dump(suggs, sf, ensure_ascii=False, indent=2)
    except Exception:
        pass

    # SFTP upload all modified files in a single connection
    sftp_synced = False
    sftp_error = None
    try:
        host = os.environ.get('SFTP_FILES_LE_FRANCAIS_HOSTNAME')
        user = os.environ.get('SFTP_FILES_LE_FRANCAIS_USERNAME')
        passwd = os.environ.get('SFTP_FILES_LE_FRANCAIS_PASSWORD')

        if host and user and passwd and saved_app_ids:
            import pysftp
            cnopts = pysftp.CnOpts()
            cnopts.hostkeys = None
            with pysftp.Connection(host=host, username=user, password=passwd, cnopts=cnopts) as sftp:
                for app_id in saved_app_ids:
                    remote_dest = f"{REMOTE_BASE}/{app_id}/index.html"
                    local_path = os.path.join(CACHE_APPS_DIR, app_id, 'index.html')
                    sftp.put(local_path, remote_dest)
            sftp_synced = True
    except Exception as e:
        sftp_error = str(e)

    return {
        'status': 'ok',
        'saved_count': len(saved_app_ids),
        'saved_app_ids': saved_app_ids,
        'sftp_synced': sftp_synced,
        'sftp_error': sftp_error
    }
