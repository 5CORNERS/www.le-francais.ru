# "v4-" stacks use our new, more rigorous buildpacks management system. They
# allow you to use multiple buildpacks in a single application, as well as to
# use custom buildpacks.
#
# - `v2-` images work with heroku-import v3.x.
# - `v4-` images work with heroku-import v4.x. (We synced the tags.)

ARG IMPORT_VERSION=v4
ARG HEROKU_STACK=${IMPORT_VERSION}-heroku-20
FROM ghcr.io/renderinc/heroku-app-builder:${HEROKU_STACK} AS builder

# Maxmind Database Update

USER root

RUN apt-get update && \
    apt-get install -y software-properties-common && \
    (for i in 1 2 3; do add-apt-repository -y ppa:maxmind/ppa && break || sleep 15; done) && \
    apt-get update && \
    apt-get install -y libmaxminddb0 libmaxminddb-dev mmdb-bin geoipupdate && \
    mkdir -p /app/geoip

ENV MAXMIND_ACCOUNT_ID ${GEOIPUPDATE_ACCOUNT_ID}
ENV MAXMIND_LICENSE_KEY ${GEOIPUPDATE_LICENSE_KEY}

COPY GeoIP.conf /etc/GeoIP.conf
RUN geoipupdate -v -f /etc/GeoIP.conf -d /app/geoip

# Download ffmpeg

# The "latest" release is re-published daily and GitHub occasionally returns an
# error page; --fail + archive test + retry loop keep that from breaking deploys.
RUN mkdir -p /tmp/ffmpeg && mkdir -p /app/ffmpeg && \
    for i in 1 2 3 4 5; do \
      rm -f /tmp/ffmpeg.tar.xz; \
      curl -fsSL --retry 3 --retry-delay 5 \
        'https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-linux64-gpl.tar.xz' \
        -o /tmp/ffmpeg.tar.xz && xz -t /tmp/ffmpeg.tar.xz && break; \
      echo "ffmpeg download attempt $i failed, retrying in 30s" >&2; sleep 30; \
    done && \
    xz -t /tmp/ffmpeg.tar.xz && \
    tar -xf /tmp/ffmpeg.tar.xz -C /tmp/ffmpeg --strip-components=1 && \
    chmod +x /tmp/ffmpeg/bin/ffmpeg

# Below, please specify any build-time environment variables that you need to
# reference in your build (as called by your buildpacks). If you don't specify
# the arg below, you won't be able to access it in your build. You can also
# specify a default value, as with any Docker `ARG`, if appropriate for your
# use case.

# ARG MY_BUILD_TIME_ENV_VAR
ARG DATABASE_URL
ARG EMAIL_URL

# The FROM statement above refers to an image with the base buildpacks already
# in place. We then run the apply-buildpacks.py script here because, unlike our
# `v2` image, this allows us to expose build-time env vars to your app.
RUN /render/build-scripts/apply-buildpacks.py ${HEROKU_STACK}

# Generate the combined CA bundle at build time using only verified PEM-formatted Russian root/sub certificates
RUN python -c "exec('''import os, sys, traceback\n\
try:\n\
    try:\n\
        import certifi\n\
        ca_path = certifi.where()\n\
    except ImportError:\n\
        ca_path = '/etc/ssl/certs/ca-certificates.crt'\n\
    d = '/app/tinkoff_merchant/certs'\n\
    if not os.path.exists(d):\n\
        d = os.path.abspath('tinkoff_merchant/certs')\n\
    f_out = os.path.join(d, 'combined_ca.pem')\n\
    default_certs = open(ca_path, 'r', encoding='utf-8').read()\n\
    custom_certs = []\n\
    if os.path.exists(d):\n\
        for f in os.listdir(d):\n\
            if (f.endswith('.pem') or f.endswith('.crt')) and f != 'combined_ca.pem':\n\
                with open(os.path.join(d, f), 'r', encoding='utf-8', errors='ignore') as file:\n\
                    content = file.read()\n\
                    if '-----BEGIN CERTIFICATE-----' in content:\n\
                        custom_certs.append(content.strip())\n\
    open(f_out, 'w', encoding='utf-8').write(default_certs + (chr(10)*2) + (chr(10)*2).join(custom_certs))\n\
    print('Generated Docker CA bundle successfully at:', f_out)\n\
except Exception as e:\n\
    traceback.print_exc()\n\
    sys.exit(1)''')"

# We strongly recommend that you package a Procfile with your application, but
# if you don't, we'll try to guess one for you. If this is incorrect, please
# add a Procfile that tells us what you need us to run.
RUN if [[ -f /app/Procfile ]]; then \
  /render/build-scripts/create-process-types "/app/Procfile"; \
fi;

# For running the app, we use a clean base image and also one without Ubuntu development packages
# https://devcenter.heroku.com/articles/heroku-20-stack#heroku-20-docker-image
FROM ghcr.io/renderinc/heroku-app-runner:${HEROKU_STACK} AS runner

USER root
RUN apt-get update && \
    apt-get install -y --no-install-recommends rsync openssh-client && \
    rm -rf /var/lib/apt/lists/*

# Here we copy your build artifacts from the build image to the runner so that
# the image that we deploy to Render is smaller and, therefore, can start up
# faster.
COPY --from=builder --chown=1000:1000 /render /render/
COPY --from=builder --chown=1000:1000 /app /app/
COPY --from=builder --chown=1000:1000 /tmp/ffmpeg/bin /app/ffmpeg/
ENV PATH="$PATH:/app/ffmpeg"

# Here we're switching to a non-root user in the container to remove some categories
# of container-escape attack.
USER 1000:1000
WORKDIR /app

# This sources all /app/.profile.d/*.sh files before process start.
# These are created by buildpacks, and you probably don't have to worry about this.
# https://devcenter.heroku.com/articles/buildpack-api#profile-d-scripts
ENTRYPOINT [ "/render/setup-env" ]

# 3. By default, we run the 'web' process type defined in the app's Procfile
# You may override the process type that is run by replacing 'web' with another
# process type name in the CMD line below. That process type must have been
# defined in the app's Procfile during build.
CMD [ "/render/process/web" ]
