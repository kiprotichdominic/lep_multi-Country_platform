# Deploying to Hetzner

| | |
|---|---|
| **Live at** | https://lep.kiprotichdominic.com |
| **AI assistance** | Written with AI assistance (Claude), from the author's deployment decisions. The author owns and maintains it. |

The app runs on a shared Hetzner VPS (`49.12.18.8`) next to other apps. TLS and routing are handled by one shared
Caddy that lives in the separate `hetzner-infra` repo (`caddy/sites/lep.caddy`).

```
internet ─▶ edge-caddy (:443, hetzner-infra) ─▶ lep-web:8000 (gunicorn, 2 workers)
                                                   ├─▶ lep-db     PostgreSQL 16  (private network, volume db-data)
                                                   └─▶ lep-redis  Redis 7        (private network, cache + rate limits)
```

- **PostgreSQL, not SQLite.** The prod settings refuse to start without `DATABASE_URL`, and the composite foreign
  keys and row locks only work on Postgres.
- **Redis** holds the rate-limit counters so they are shared by both gunicorn workers.
- Only `lep-web` joins the `edge` network. The database and Redis have no published ports.

## How a deploy works

A push to `main` runs CI. When CI passes, [`deploy.yml`](../../.github/workflows/deploy.yml) rsyncs that commit to
`/home/apps/lep` and runs [`deploy.sh`](deploy.sh), which:

1. builds the image,
2. starts Postgres and Redis and waits until they're healthy,
3. runs `migrate` as a release step (never on container start),
4. replaces `lep-web`,
5. checks `/health/` and fails the deploy if it doesn't answer.

Manual deploy: `gh workflow run deploy.yml`.

## First-time setup

1. **On the server (as root):**

   ```bash
   mkdir -p /home/apps/lep/infra/hetzner /home/apps/lep-backups
   cp .env.example /home/apps/lep/infra/hetzner/.env   # or paste it; then fill in the secrets
   chown -R deploy:deploy /home/apps/lep /home/apps/lep-backups
   chmod 600 /home/apps/lep/infra/hetzner/.env
   ```

2. **DNS:** an `A` record for `lep.kiprotichdominic.com` → `49.12.18.8` (DNS only if on Cloudflare).

3. **GitHub secrets** on this repo:

   ```bash
   gh secret set HETZNER_SSH_KEY < <private key of a key in /home/deploy/.ssh/authorized_keys>
   gh secret set HETZNER_HOST --body "49.12.18.8"
   gh secret set HETZNER_USER --body "deploy"
   gh secret set HETZNER_DEPLOY_PATH --body "/home/apps/lep"
   ```

4. **Deploy this repo** (merge to `main` or `gh workflow run deploy.yml`), **then** push `hetzner-infra` with
   `caddy/sites/lep.caddy`, so Caddy has a container to route to.

5. **Demo data**, once, with a private password (the README's public one must not be used here):

   ```bash
   cd /home/apps/lep/infra/hetzner
   docker compose --env-file .env exec web python manage.py seed_demo --force --password '<private password>'
   ```

6. **Backups:** add the cron line from the top of [`backup.sh`](backup.sh) to the `deploy` user's crontab.

## Day to day

| Task | Command (in `/home/apps/lep/infra/hetzner`) |
|---|---|
| Logs | `docker logs --tail 100 -f lep-web` |
| Django shell | `docker compose --env-file .env exec web python manage.py shell` |
| Create an admin | `docker compose --env-file .env exec web python manage.py createsuperuser` |
| Back up now | `./backup.sh` |
| Restore | `docker exec -i lep-db pg_restore -U lep -d lep --clean --if-exists < /home/apps/lep-backups/<file>.dump` |
