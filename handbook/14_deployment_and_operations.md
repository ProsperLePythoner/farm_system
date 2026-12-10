# 14 — Deployment and Operations

## 1. The moving parts

```
 GitHub repo ──push to main──► Vercel (builds & hosts Django, runs Cron)
                                   │  DATABASE_URL (SSL)
                                   ▼
                              Neon PostgreSQL (production data)
                                   ▲
 Your PC ── prod_manage.py ────────┘  (migrations / maintenance, guarded)
 Gmail SMTP ◄── emails sent by the app (cron-driven)
```

| Thing | Value (as documented) |
|---|---|
| Live site | `https://farm-system-phi.vercel.app/` (README) |
| Vercel project | `farm-system`, scope `prosperlepythoners-projects` |
| Database | Neon PostgreSQL, region eu-west-2 (AWS) |
| Python | 3.13.1 (local venv `.venv`) |
| Production branch | `main` |
| Release tool | GitHub Desktop → push → Vercel deploys |

## 2. Concepts

* **Serverless:** your code runs in short-lived functions that start on demand.
  No disk you can rely on, no background threads, connections can't be held
  open. Consequences throughout this app: polling not WebSockets; cron + outbox
  not workers; no uploads (nothing is stored on disk; `media/` is empty).
* **Environment parity:** dev and prod both use PostgreSQL, same settings
  module, different environment variables.
* **Two separate release acts:** (1) deploying **code**, (2) migrating the
  **database**. Vercel does the first automatically; **you must do the second
  deliberately.** Forgetting it caused a real outage (§6).

## 3. Environment files on your PC (all git-ignored)

| File | Purpose |
|---|---|
| `.env` | Local development settings (loaded by `settings.py`) |
| `.env.local` | Created by `vercel link` |
| `.env.vercel.production` | `vercel env pull` output — **secrets appear as `[SENSITIVE]` placeholders** |
| `.env.production.local` | The real Neon `DATABASE_URL` (obtained from Neon console) |
| `.vercel/` | Local link to the Vercel project; never commit |

`.gitignore` has `.env`, `.env.*` (allowing `.env.example`) and `.vercel`.
**Never paste secrets into chat, commits, screenshots or docs.** If a secret ever
reached a public repo, **rotate it** (deleting the commit doesn't undo exposure).

## 4. `prod_manage.py` — the safety wrapper

Runs any manage.py command against production with guard rails:

1. Loads `.env.vercel.production`, then `.env.production.local` (later wins);
   ignores blank values and `[SENSITIVE]` placeholders.
2. **Refuses** unless `DATABASE_URL` exists, is PostgreSQL, and its host ends in
   `.neon.tech` (prevents silently falling back to your local DB).
3. **Refuses** unless `DJANGO_DEBUG` is explicitly false/0/no/off.
4. Prints the target host and the command and requires you to type
   **`PRODUCTION`**.
5. Runs `manage.py` with that environment.

```powershell
python prod_manage.py showmigrations
python prod_manage.py migrate --plan
python prod_manage.py sqlmigrate crops 0005_planting_abandoned_crop_crop_name_ci_unique_and_more
python prod_manage.py migrate
python prod_manage.py setup_roles
```

Why it exists: `vercel env run` didn't work reliably in the PowerShell setup, and
a normal `manage.py` call would silently use `.env` (local DB).
Related older helper scripts: `docs/maintenance/production-role-permissions/`.

## 5. Safe production migration procedure (condensed from the Dec 9, 2026 record)

> A successful **local** migration proves nothing about **production**.

1. **Local readiness:** clean tree, full test run, review migration files,
   apply locally, push the exact commit.
2. **Verify release:** Vercel deployment READY *for that commit SHA*.
3. **Prepare DB:** confirm host; `migrate --plan`; `sqlmigrate` each schema
   migration; **read** any `RunPython` source yourself; check data conflicts
   before adding constraints (e.g. case-duplicates before a `Lower()` unique
   index); take a backup: a **Neon branch** from production *or*
   `pg_dump -Fc` + `pg_restore --list`. (Listing ≠ proven restore; occasionally
   test-restore into a scratch DB; keep a copy off your PC.)
4. **Execute:** `python prod_manage.py migrate`; keep the **full output**.
5. **Verify:** `showmigrations`, `migrate --check`, permissions via
   `verify_production_roles.py`, click through key workflows, read Vercel logs.
6. **Record:** commit SHA, deployment id, backup details, outputs.

**Failure rules:** never delete rows from `django_migrations` or drop tables to
"force" progress; don't blindly migrate backwards; code rollback ≠ database
rollback (older code may not match newer schema; restoring discards newer data).

## 6. Incident worth remembering (harvest_complete)

Symptom: production errors `UndefinedColumn: crops_planting.harvest_complete`.
Cause: code with the new field deployed; migration `crops.0003` **not applied** in
production. Fix: Neon recovery branch → `migrate --plan` → `migrate` → verify.
Lesson: **after every deploy that includes migrations, run the production
migration and verify.**

## 7. Vercel specifics

* **Cron:** `vercel.json` → `"crons": [{"path": "/dashboard/cron/daily-digest/", "schedule": "0 4 * * *"}]`.
  Vercel sends `GET` with `Authorization: Bearer <CRON_SECRET>` **if** the env var
  `CRON_SECRET` exists. Path must match the Django route exactly (trailing
  slash; cron doesn't follow redirects). Times are **UTC**. Hobby plans may
  skip/delay runs — the reminder logic is built to catch up (`11`).
* **Env vars** are set in the dashboard per environment (Production/Preview/
  Development); mark secrets Sensitive; **redeploy** after changes.
* `.vercelignore` excludes `tools/` (large source font).
* `VERCEL_URL` is read in settings so preview deployments pass `ALLOWED_HOSTS`.
* ⚠️ Not visible in the repo: build command, Python runtime entry, and **how
  `/static/` files are served** (see §9).

## 8. Gmail SMTP setup (summary)

1. Dedicated Gmail account (not personal) + 2-Step Verification.
2. Generate an **App Password** (16 chars, remove spaces).
3. Test locally with temporary `$env:EMAIL_*` variables and
   `python manage.py shell -c "from django.core.mail import send_mail; print(send_mail('t','It works.',None,['you@…']))"` → prints `1`.
4. Set in Vercel (Production): `EMAIL_HOST=smtp.gmail.com`, `EMAIL_PORT=587`,
   `EMAIL_USE_TLS=true`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`,
   `DEFAULT_FROM_EMAIL="Farm System <same-address>"`, `DJANGO_SITE_URL`,
   `CRON_SECRET`. Redeploy.
Errors: 534 (needs App Password), 535 (bad credentials/spaces), timeouts (port 587 blocked).

## 9. Open questions about the hosting setup ⚠️

These can't be settled from the repository alone; **check the Vercel dashboard
and a live page** when you return:

1. **Static files.** `settings.py` has `STATIC_URL`, `STATIC_ROOT` and
   `STATICFILES_DIRS`, but **no WhiteNoise** or other static middleware, and
   `collectstatic` isn't in `vercel.json`. Since the live site renders CSS, Vercel
   must be serving `/static` through its own mechanism (build step / framework
   preset / `public` output). Find out *how* (Vercel project → Settings → Build &
   Development; latest deployment's build log) and write it down.
2. **Security settings.** No `SECURE_PROXY_SSL_HEADER`, `SESSION_COOKIE_SECURE`,
   `CSRF_COOKIE_SECURE`, `SECURE_HSTS_SECONDS`, `SECURE_SSL_REDIRECT`. Run
   `python manage.py check --deploy` with production env and decide (`16`).
3. **Backups:** Neon's own point-in-time/branch features plus the manual `pg_dump`
   — no scheduled backup is documented.
4. **Monitoring:** only Vercel logs + the cron's 502-on-failure behaviour.

## 10. Routine operations

| Task | How |
|---|---|
| Ship a code change | local tests → commit (GitHub Desktop) → push `main` → check Vercel READY |
| Ship a schema change | + §5 procedure |
| Add a user | app UI (Administrator) or `createsuperuser` via `prod_manage.py` |
| Fix role permissions | edit `roles.py`, `python prod_manage.py setup_roles`, verify |
| Preview emails | local `send_reminders --dry-run` (uses local DB!) or via `prod_manage.py` |
| Rotate `DJANGO_SECRET_KEY` | change in Vercel + redeploy; **logs everyone out and invalidates unsubscribe links** |
| Rotate `CRON_SECRET` | change in Vercel; redeploy |
| Rotate Gmail App Password | new password → Vercel → redeploy |
| Tune polling cost | set `DASHBOARD_REFRESH_SECONDS` higher |
| Data export / backup | CSV exports in the app; Neon branch; `pg_dump` |

## 11. Local development quick start (details in `17`)

```powershell
cd C:\Django_projects\Farm\farm_system
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
# .env with DJANGO_SECRET_KEY, DJANGO_DEBUG=True, DB_NAME/USER/PASSWORD/HOST/PORT
python manage.py migrate
python manage.py setup_roles
python manage.py createsuperuser
python manage.py runserver
```
