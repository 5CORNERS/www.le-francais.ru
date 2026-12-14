from __future__ import absolute_import, unicode_literals

from whitenoise.compress import Compressor

from .base import *

DEBUG = False

STATICFILES_STORAGE = 'le_francais.storage.GzipManifestStaticFilesStorage'

WHITENOISE_SKIP_COMPRESS_EXTENSIONS = Compressor.SKIP_COMPRESS_EXTENSIONS + (
    'map',
    'mp3',
    'ogg',
    'm4a',
    'wav',
    'mp4',
    'webm',
    'pdf',
    'bcmap',
)

WHITENOISE_MAX_AGE = 31557600

WHITENOISE_KEEP_ONLY_HASHED_FILES = False

def add_header_service_worker_allowed(headers, path, url):
    if path.endswith('.js'):
        headers['Service-Worker-Allowed'] = '/'

WHITENOISE_ADD_HEADERS_FUNCTION = add_header_service_worker_allowed

ALLOWED_HOSTS = [
    'hidden-refuge-27954.onrender.com',
    'www.le-francais.ru',
    'le-francais.ru',
    'www.le-francais.online',
    'le-francais.online',
]

USE_X_FORWARDED_HOST = True
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

RENDER_EXTERNAL_HOSTNAME = os.environ.get('RENDER_EXTERNAL_HOSTNAME', None)
if RENDER_EXTERNAL_HOSTNAME:
    ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)

SESSION_COOKIE_DOMAIN = '.le-francais.ru'

try:
    from .local import *
except ImportError:
    pass

