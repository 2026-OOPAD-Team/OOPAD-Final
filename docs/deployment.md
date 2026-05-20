# Deployment — Railway backend + Cloudflare Pages static

Live deployment:

- Railway origin: `https://web-production-523e9.up.railway.app`
- Custom domain: `https://ntnu-class.aioproduction.com` (CF DNS → Railway)
- Static assets (CF Workers): `https://oopad-final.kg-cheng777.workers.dev/`

Production split (matches `期末Project規格.md` Slide 3, Django MTV):

```
                        ┌─────────────────────────────────────┐
                        │ Cloudflare DNS (yourdomain.com)     │
                        │   ├─ static.<…>  → CF Pages         │
                        │   └─ <root>      → Railway origin   │
                        └─────────────────────────────────────┘
                                       │            │
                            <static.*> │            │ <root>
                                       ▼            ▼
                  ┌────────────────────────┐   ┌────────────────────────┐
                  │ Cloudflare Pages       │   │ Railway service        │
                  │ (git-integrated)       │   │ Django + gunicorn      │
                  │                        │   │ + WhiteNoise fallback  │
                  │ build: collectstatic   │   │                        │
                  │ output: staticfiles/   │   │ Postgres add-on        │
                  └────────────────────────┘   └────────────────────────┘
```

Both halves pull from the same GitHub repo. Cloudflare Pages and
Railway each run their own build on every push to `main`; no GitHub
Actions involved.

## One-time setup

### 1. Railway

1. Sign in to <https://railway.app> with GitHub.
2. **New Project → Deploy from GitHub repo** → pick `OOPAD-Final`.
3. Railway auto-detects Python via `nixpacks.toml`. The build runs:
   - `pip install uv && uv sync --frozen --no-dev`
   - `uv run python manage.py collectstatic --noinput`
4. **+ Add → Database → PostgreSQL**. Railway injects `DATABASE_URL`.
5. **Settings → Variables**, add:

   | Variable | Value |
   |---|---|
   | `DJANGO_SETTINGS_MODULE` | `config.settings.prod` |
   | `DJANGO_SECRET_KEY` | output of `python -c 'import secrets; print(secrets.token_urlsafe(64))'` |
   | `DJANGO_ALLOWED_HOSTS` | `<service>.up.railway.app,yourdomain.com` |
   | `STATIC_URL` | `https://<cf-pages-project>.pages.dev/` (or `https://static.yourdomain.com/`) |
   | `CSRF_TRUSTED_ORIGINS` | `https://yourdomain.com,https://<service>.up.railway.app` |

6. Trigger first deploy. The `Procfile`'s `release:` runs `migrate`, then `web:` starts gunicorn.
7. Seed demo data via the Railway shell:
   ```bash
   uv run python manage.py seed_data
   ```

### 2. Cloudflare Workers / Pages (git-integrated)

Cloudflare's new project wizard routes static-site git deploys through
the **Workers Builds** UI rather than classic Pages. The mechanics are
the same; the difference is that the deploy step runs `wrangler deploy`
against the `wrangler.toml` checked into this repo.

1. Sign in to <https://dash.cloudflare.com>.
2. **Workers & Pages → Create → Connect to Git** → authorize and pick this repo.
3. Worker name: `oopad-final` (matches `name` in
   [`wrangler.toml`](../wrangler.toml) — change one if you change the
   other).
4. Production branch: `main`. Non-production branches deploy as
   versioned previews on each push.
5. **Build settings**:

   | Field | Value |
   |---|---|
   | Build command | `pip install django>=5.0 'whitenoise[brotli]>=6.6' dj-database-url>=2.1 && python manage.py collectstatic --noinput --settings=config.settings.prod` |
   | Deploy command | `npx wrangler deploy` (default — leave as-is) |
   | Non-production branch deploy command | `npx wrangler versions upload` (default) |
   | Path | `/` (default) |
   | Builds for non-production branches | ✅ (gives you preview deploys on PRs) |

   The slim build command intentionally **skips** `uv sync` and the
   heavy deps (`pandas`, `keybert`/`torch`, `playwright`).
   `collectstatic` only needs Django + WhiteNoise + dj-database-url;
   views aren't imported during the staticfile scan, so the search /
   scraper / ML deps never load. This keeps each build under a minute
   instead of 5–7 minutes for a full `uv sync`.

   `wrangler.toml` handles the deploy half:

   ```toml
   name = "oopad-final"
   compatibility_date = "2025-01-01"

   [assets]
   directory = "./staticfiles"
   not_found_handling = "404-page"
   ```

6. **Variables and Secrets** (Build):

   | Name | Value |
   |---|---|
   | `DJANGO_SETTINGS_MODULE` | `config.settings.prod` |
   | `DJANGO_SECRET_KEY` | `cf-pages-build-key-not-used-at-runtime` |
   | `DJANGO_ALLOWED_HOSTS` | `example.com` |
   | `DATABASE_URL` | `postgres://x:x@127.0.0.1:5432/x` |
   | `PYTHON_VERSION` | `3.12` |

   These are placeholders — `collectstatic` reads settings at import
   time but never connects to the DB or honors the host list. The
   real values live in Railway, not here.

7. **Save and Deploy**. First build takes about a minute; afterwards
   you get a public URL like
   `https://oopad-final.<your-subdomain>.workers.dev/`. Use
   that as the `STATIC_URL` env var on Railway (step 1.5). The URL
   must end in `/`.

### 3. Custom domain (optional)

In CF DNS for `yourdomain.com`:

| Type | Name | Target | Proxy |
|---|---|---|---|
| CNAME | `@` (root) | `<service>.up.railway.app` | proxied ✅ |
| CNAME | `static` | `<cf-pages-project>.pages.dev` | proxied ✅ |

In **CF SSL/TLS → Overview**: encryption mode `Full (strict)`.
In **Railway → Settings → Networking**: add `yourdomain.com` as a custom domain.
In **CF Pages → Custom domains**: add `static.yourdomain.com`.

## Routine deploys

- **Backend (Railway)**: every push to `main` triggers a Railway build
  via its GitHub integration.
- **Static (Cloudflare Pages)**: every push to `main` triggers a CF
  Pages build via its git integration. Preview deploys also fire on
  PRs / non-main branches.

Both pipelines run independently from the same commit; no shared state.

## Troubleshooting

- **Build dies at `nix-env -if` with `No space left on device`**: the
  Metal build worker's local Nix store filled up (usually after a
  Railway platform incident leaves stale builds behind). Retry the
  deploy — Railway round-robins onto a fresh worker. If 2-3 retries
  in the same region all fail, switch region in
  Settings → Networking or wait 15-30 min for the pool to recover.
- **Health check returns 301 / service never goes Active**: Django
  is HTTPS-redirecting the internal HTTP probe. Make sure
  `DJANGO_SECURE_SSL_REDIRECT` is unset or `false`; the edge already
  upgrades HTTP → HTTPS for real user traffic.
- **`No DATABASE_URL environment variable set`** during preDeploy:
  the Postgres reference variable is not linked. In the web service
  Variables tab, ensure `DATABASE_URL = ${{Postgres.DATABASE_URL}}`
  exists as a reference, not a hardcoded string.

## How the static path actually works

1. `manage.py collectstatic` copies everything under `static/` into
   `staticfiles/`, content-hashing each file
   (`whitenoise.storage.CompressedManifestStaticFilesStorage`) and
   writing a `staticfiles.json` manifest of original → hashed name.
2. Railway and Cloudflare Pages both run their own `collectstatic` on
   the same commit. Hashed names are content-derived, so the manifests
   match by construction.
3. At request time, Django on Railway reads its local manifest.
   `{% static 'js/planner-app.jsx' %}` resolves to
   `<STATIC_URL>js/planner-app.<hash>.jsx`.
4. The browser fetches that URL from CF Pages. The `_headers` rules
   cache it for a year with `immutable` because the hash changes any
   time the file does.
5. If CF Pages is unavailable, browsers fall back to nothing — they'd
   need to hit `/static/...` on Railway, which WhiteNoise still
   answers. For a school demo, automatic fallback isn't worth a Worker
   in front.

## Local prod-mode smoke test

```bash
# 1. Start postgres
docker compose up -d db

# 2. Export prod env vars
export DJANGO_SETTINGS_MODULE=config.settings.prod
export DJANGO_SECRET_KEY=$(python -c 'import secrets; print(secrets.token_urlsafe(64))')
export DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1
export CSRF_TRUSTED_ORIGINS=http://localhost:8000,http://127.0.0.1:8000
export DATABASE_URL=postgres://oopad:oopad@localhost:5432/oopad

# 3. Build static
uv run python manage.py collectstatic --noinput
uv run python manage.py migrate

# 4. Run gunicorn (NOT runserver — runserver doesn't honor STORAGES)
uv run gunicorn config.wsgi:application --bind 0.0.0.0:8000
```

Visit <http://localhost:8000/>. Inspect a page source — `/static/...`
URLs should have a hash like `planner-app.abc123def.jsx`. WhiteNoise
serves them locally; in real prod the same hashed URL points at CF
Pages.

## Cost ballpark

- Railway: $5 / month with the included $5 credit usually covers a
  single web service + small Postgres for a school project. After $5
  you pay per second of compute.
- CF Pages: free tier covers 500 builds/month + unlimited bandwidth.
- Custom domain: depends on your registrar; CF DNS itself is free.
