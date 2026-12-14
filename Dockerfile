# Multi-stage native Python 3.9 (Debian 12 Bookworm) build for Render (le-francais.ru / le-francais.online)
# Stage 1: geoip   - cached MaxMind GeoLite2 database download (official pinned .deb)
# Stage 2: builder - cached /opt/venv + DB-free CA bundle & Gzip-only collectstatic
# Stage 3: runner  - slim runtime image compatible with web service, preDeployCommand, and Cron Jobs

FROM python:3.9.25-slim-bookworm AS geoip

ARG GEOIPUPDATE_VERSION=7.1.1

RUN apt-get update && \
    apt-get install -y --no-install-recommends ca-certificates curl && \
    rm -rf /var/lib/apt/lists/* && \
    for i in 1 2 3; do \
      rm -f /tmp/geoipupdate.deb; \
      curl -fsSL --retry 3 --retry-delay 5 \
        "https://github.com/maxmind/geoipupdate/releases/download/v${GEOIPUPDATE_VERSION}/geoipupdate_${GEOIPUPDATE_VERSION}_linux_amd64.deb" \
        -o /tmp/geoipupdate.deb && break; \
      echo "geoipupdate download attempt $i failed, retrying in 15s" >&2; sleep 15; \
    done && \
    dpkg -i /tmp/geoipupdate.deb && \
    rm -f /tmp/geoipupdate.deb

COPY GeoIP.conf /etc/GeoIP.conf
RUN mkdir -p /geoip && \
    geoipupdate -v -f /etc/GeoIP.conf -d /geoip && \
    rm -f /etc/GeoIP.conf && \
    test -s /geoip/GeoLite2-City.mmdb

# -----------------------------------------------------------------------------

FROM python:3.9.25-slim-bookworm AS builder

RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        ca-certificates \
        git \
        gcc \
        libc6-dev \
        pkg-config \
        libpq-dev \
        zlib1g-dev \
        libjpeg62-turbo-dev \
        libfreetype-dev \
        libwebp-dev \
        libtiff-dev && \
    rm -rf /var/lib/apt/lists/*

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Match Heroku Python 3.9 buildpack installer pins (required by unidecode 0.04.21 & setup.py sdists)
RUN pip install --no-cache-dir "pip==23.0.1" "setuptools==57.5.0" "wheel==0.38.4"

# Install and patch Python dependencies BEFORE copying app source so this layer stays cached
COPY requirements.txt bin/wagtail_nbsp.patch /tmp/build/
RUN pip install --no-cache-dir -r /tmp/build/requirements.txt && \
    pip install --no-cache-dir --no-dependencies django-session-header && \
    pip install --no-cache-dir "Pillow~=6.2.2" && \
    python -m pypatch.command apply /tmp/build/wagtail_nbsp.patch wagtail && \
    grep -q "form-feeds" /opt/venv/lib/python3.9/site-packages/wagtail/admin/rich_text/converters/html_to_contentstate.py && \
    python -m compileall -q /opt/venv/src /opt/venv/lib/python3.9/site-packages/wagtail && \
    rm -rf /tmp/build

ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY . /app
COPY --from=geoip /geoip /app/geoip

# Strip MaxMind credentials, build combined Russian + Mozilla CA bundle, and Gzip-only staticfiles (100% DB-free)
RUN rm -f /app/GeoIP.conf && \
    python tools/generate_certs.py && \
    test -s /app/tinkoff_merchant/certs/combined_ca.pem && \
    DJANGO_SETTINGS_MODULE=le_francais.settings.production python manage.py collectstatic --noinput --ignore "*.map"

# -----------------------------------------------------------------------------

FROM python:3.9.25-slim-bookworm AS runner

USER root
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        ca-certificates \
        rsync \
        openssh-client \
        ffmpeg \
        libpq5 \
        libjpeg62-turbo \
        libfreetype6 \
        libwebp7 \
        libwebpmux3 \
        libwebpdemux2 \
        libtiff6 && \
    rm -rf /var/lib/apt/lists/* && \
    groupadd -g 1000 appuser && \
    useradd -m -u 1000 -g 1000 -s /bin/bash appuser

COPY --from=builder --chown=1000:1000 /opt/venv /opt/venv
COPY --from=builder --chown=1000:1000 /app /app

ENV PATH="/opt/venv/bin:/app/.heroku/python/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=10000 \
    WEB_CONCURRENCY=4 \
    FORWARDED_ALLOW_IPS="*"

# Preserve /app/.heroku/python/bin/python3 for Render preDeployCommand, 5 Cron Jobs, and bin/*.sh
RUN mkdir -p /app/.heroku && \
    ln -s /opt/venv /app/.heroku/python && \
    chown -hR 1000:1000 /app/.heroku && \
    /app/.heroku/python/bin/python3 -c "import sys, psycopg2, maxminddb, lxml, cryptography, bcrypt, nacl, grpc; assert 'site-packages' in ' '.join(sys.path); from PIL import Image, ImageFont, features; missing = [f for f in ('freetype2', 'webp', 'jpg', 'zlib', 'libtiff') if not features.check(f)]; assert not missing, missing" && \
    ffmpeg -version >/dev/null && \
    ffprobe -version >/dev/null

USER 1000:1000
WORKDIR /app

CMD ["gunicorn", "le_francais.wsgi", "--log-file", "-"]
