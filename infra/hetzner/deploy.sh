#!/usr/bin/env bash
# Run ON the server. Normally triggered by .github/workflows/deploy.yml, which rsyncs the repo here first.
# Builds the image, runs migrations as a release step, swaps the web container, then checks /health/.
# First-time setup: README.md in this folder.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"

if [ ! -f .env ]; then
  echo "Missing infra/hetzner/.env: see infra/hetzner/README.md." >&2
  exit 1
fi

COMPOSE=(docker compose --env-file .env)

docker network inspect edge >/dev/null 2>&1 || docker network create edge

echo "Building image"
"${COMPOSE[@]}" build web

echo "Starting Postgres and Redis"
"${COMPOSE[@]}" up -d --wait db redis

# Migrations run before the new code takes traffic, never on container start (docs/ARCHITECTURE.md).
echo "Running migrations"
"${COMPOSE[@]}" run --rm --no-deps web python manage.py migrate --noinput

echo "Starting web"
"${COMPOSE[@]}" up -d --no-deps web

# Ask the new container for /health/ as Caddy would: the real host name (ALLOWED_HOSTS) and
# X-Forwarded-Proto https (otherwise SECURE_SSL_REDIRECT answers with a redirect).
host="$(grep -E '^DJANGO_ALLOWED_HOSTS=' .env | cut -d= -f2 | cut -d, -f1)"
for attempt in $(seq 1 20); do
  if "${COMPOSE[@]}" exec -T web python -c "
import sys, urllib.request
req = urllib.request.Request('http://127.0.0.1:8000/health/', headers={'Host': '$host', 'X-Forwarded-Proto': 'https'})
sys.exit(0 if urllib.request.urlopen(req, timeout=3).status == 200 else 1)
" 2>/dev/null; then
    echo "Healthy: https://$host/"
    docker image prune -f >/dev/null
    exit 0
  fi
  sleep 3
done

echo "lep-web did not become healthy: docker logs --tail 100 lep-web" >&2
exit 1
