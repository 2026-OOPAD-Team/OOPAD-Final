# Deployment — Railway backend + Cloudflare Pages static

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
                  │ project: <CF_PAGES_…>  │   │ Django + gunicorn      │
                  │                        │   │ + WhiteNoise fallback  │
                  │ build: collectstatic   │   │                        │
                  │ output: staticfiles/   │   │ Postgres add-on        │
                  └────────────────────────┘   └────────────────────────┘
```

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
   | `DJANGO_SECRET_KEY` | `python -c 'import secrets; print(secrets.token_urlsafe(64))'` |
   | `DJANGO_ALLOWED_HOSTS` | `<service>.up.railway.app,yourdomain.com` |
   | `STATIC_URL` | `https://<cf-pages-project>.pages.dev/` (or `https://static.yourdomain.com/`) |
   | `CSRF_TRUSTED_ORIGINS` | `https://yourdomain.com,https://<service>.up.railway.app` |

6. Trigger first deploy. The `Procfile`'s `release:` runs `migrate`, then `web:` starts gunicorn.
7. Seed demo data via the Railway shell:
   ```bash
   uv run python manage.py seed_data
   ```

### 2. Cloudflare Pages

1. Sign in to <https://dash.cloudflare.com>, **Workers & Pages → Create → Pages → Connect to Git** → choose this repo.
2. Project name: `ntnu-coursehub-static` (or whatever you want; the GitHub Action's `CF_PAGES_PROJECT` repo variable overrides the default).
3. **Skip the auto-detected build** — leave build command empty / output empty. The GitHub Action below pushes builds explicitly, which is more reliable than CF Pages running Python (slow, fragile with heavy deps like pandas).
4. Get an API token: **My Profile → API Tokens → Create Token → "Edit Cloudflare Pages"**.
5. Get the account ID from the dashboard's right-hand sidebar.

### 3. GitHub secrets / variables

On the repo's **Settings → Secrets and variables → Actions**:

| Type | Name | Value |
|---|---|---|
| Secret | `CLOUDFLARE_API_TOKEN` | the API token from step 2.4 |
| Secret | `CLOUDFLARE_ACCOUNT_ID` | the account id from step 2.5 |
| Variable | `CF_PAGES_PROJECT` | `ntnu-coursehub-static` (or whatever you used) |

### 4. Custom domain (optional)

In CF DNS for `yourdomain.com`:

| Type | Name | Target | Proxy |
|---|---|---|---|
| CNAME | `@` (root) | `<service>.up.railway.app` | proxied ✅ |
| CNAME | `static` | `<cf-pages-project>.pages.dev` | proxied ✅ |

In **CF SSL/TLS → Overview**: encryption mode `Full (strict)`.
In **Railway → Settings → Networking**: add `yourdomain.com` as a custom domain.
In **CF Pages → Custom domains**: add `static.yourdomain.com`.

## Routine deploys

- **Backend (Railway)**: every push to `main` triggers a Railway build via its GitHub integration.
- **Static (CF Pages)**: every push to `main` triggers `.github/workflows/deploy-static.yml`, which runs `collectstatic` and `wrangler pages deploy staticfiles ...`.

The two halves are independent — a Django code-only change skips the static workflow (no path match); a static-asset-only change skips Railway's rebuild only if Railway detects no Python file changes (its detection is broad, so usually it'll rebuild too, which is fine).

## How the static path actually works

1. `manage.py collectstatic` copies everything under `static/` into `staticfiles/`, content-hashing each file (`compressed-manifest-static-files-storage`) and writing a `staticfiles.json` manifest of original → hashed name.
2. Both Railway and CF Pages have the SAME `staticfiles/` dir from the SAME commit. The manifest matches by construction.
3. At request time, Django reads the manifest. `{% static 'js/planner-app.jsx' %}` resolves to `<STATIC_URL>js/planner-app.<hash>.jsx`.
4. The browser fetches that URL from CF Pages. The `_headers` rules cache it for a year with `immutable` because the hash changes any time the file does.
5. If CF Pages is unavailable, browsers fall back to nothing — they'd need to hit `/static/...` on Railway, which WhiteNoise still answers. To make the fallback automatic you'd write a small reverse-proxy worker; for a school demo this isn't worth the complexity.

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

# 4. Run gunicorn (NOT runserver — runserver doesn't honor STATICFILES_STORAGE)
uv run gunicorn config.wsgi:application --bind 0.0.0.0:8000
```

Visit <http://localhost:8000/>. Inspect a page source — `/static/...` URLs should have a hash like `planner-app.abc123def.jsx`. WhiteNoise will serve them locally; in real prod the same hashed URL points at CF Pages.

## Cost ballpark

- Railway: $5 / month with the included $5 credit usually covers a single web service + small Postgres for a school project. After $5 you pay per second of compute.
- CF Pages: free tier covers 500 builds/month + unlimited bandwidth.
- Custom domain: depends on your registrar; CF DNS itself is free.
