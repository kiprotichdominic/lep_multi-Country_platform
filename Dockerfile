FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# INSTALL_DEV=true adds test tooling (used by docker-compose for local dev).
ARG INSTALL_DEV=false
COPY requirements/ requirements/
RUN if [ "$INSTALL_DEV" = "true" ]; then \
        pip install -r requirements/dev.txt; \
    else \
        pip install -r requirements/base.txt; \
    fi

COPY . .

# Static files are collected at build time with the prod storage, which writes the hashed-name manifest that prod
# needs to serve them. collectstatic never touches the database; the placeholders only satisfy prod's start-up checks.
RUN DJANGO_SETTINGS_MODULE=ve_platform.settings.prod \
    DJANGO_SECRET_KEY=collectstatic-build-only \
    DATABASE_URL=postgres://build@localhost/build \
    DJANGO_ALLOWED_HOSTS=localhost \
    python manage.py collectstatic --noinput

RUN useradd --create-home --uid 1000 app && chown -R app:app /app
USER app

# gunicorn reads its worker count from WEB_CONCURRENCY; override it per deployment.
ENV WEB_CONCURRENCY=3

EXPOSE 8000

# Production entrypoint. Migrations run as a separate release step, not here.
CMD ["gunicorn", "ve_platform.wsgi:application", "--bind", "0.0.0.0:8000", "--access-logfile", "-"]
