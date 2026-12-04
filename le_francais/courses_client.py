import jwt
import datetime
import logging
import requests
from django.conf import settings

logger = logging.getLogger(__name__)

def get_signed_token(aud, tld=None):
    from le_francais.domains import get_portal_domain, get_request_tld
    active_tld = tld or get_request_tld()
    with open('le_francais.pem', 'r') as key_file:
        private_key = key_file.read()
    payload = {
        'iss': get_portal_domain(active_tld),
        'aud': aud,
        'exp': datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=5)
    }
    token = jwt.encode(payload, private_key, algorithm='RS256')
    return token


def get_courses_packets(user_id, cross_site_name, tld=None):
    from le_francais.domains import get_courses_domain, get_request_tld
    if not user_id or not cross_site_name:
        return []
    try:
        active_tld = tld or get_request_tld()
        effective_aud = get_courses_domain(active_tld) if active_tld == 'online' else cross_site_name
        base_url = 'https://' + get_courses_domain(active_tld) if active_tld == 'online' else settings.COURSES_BASE_URL
        token = get_signed_token(effective_aud, tld=active_tld)
        headers = {'Authorization': 'Bearer {}'.format(token)}
        url = '{}{}'.format(base_url, settings.COURSES_FETCH_PACKETS_PATH.format(user_id))
        response = requests.get(url, headers=headers, timeout=5)
        if not response.ok:
            logger.warning(f"Failed to fetch courses packets for user {user_id}: HTTP {response.status_code}")
            return []
        data = response.json()
        if data.get('success', False):
            return data.get('packets', [])
        else:
            return []
    except (requests.RequestException, ValueError, Exception) as e:
        logger.warning(f"Error fetching courses packets for user {user_id}: {e}")
        return []
