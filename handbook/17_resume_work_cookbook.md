# 17 — Resume-Work Cookbook ("how do I…")

## A. First day back (do these in order)

1. **Read** `00`, `01`, `05`, `08` of this handbook (about an hour).
2. **Check the toolchain** (versions will have moved on in 5 years):
   * Python: project was on **3.13.1**; Django **6.0.7**; psycopg 3.3.
   * Don't upgrade anything yet. First get the *old* versions running, then upgrade
     deliberately (see §C).
3. **Get the code:** `git clone https://github.com/ProsperLePythoner/farm_system.git`
   (or open `C:\Django_projects\Farm\farm_system`).
4. **Virtual environment**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements.txt
   ```
5. **Local PostgreSQL:** create an empty database and a user.
6. **`.env`** in the repo root (never commit):
   ```
   DJANGO_SECRET_KEY=<any long random string for dev>
   DJANGO_DEBUG=True
   DJANGO_ALLOWED_HOSTS=127.0.0.1,localhost
   DB_NAME=…  DB_USER=…  DB_PASSWORD=…  DB_HOST=localhost  DB_PORT=5432
   # email prints to the console unless EMAIL_HOST is set
   ```
7. **Create tables, roles, a superuser, run:**
   ```powershell
   python manage.py migrate
   python manage.py setup_roles
   python manage.py createsuperuser
   python manage.py runserver
   ```
   Open http://127.0.0.1:8000/ → log in.
8. **Run the tests:** `python manage.py test`. If they pass, your environment
   matches the one the project was developed in.
9. **Create demo data** through the UI in this order: Field → Crop → Planting →
   Harvest (from the planting page) → Customer → Order (pick the harvest) →
   Payment. Then look at the Dashboard, Crop Timeline, Reports, Financial History.
10. **Create one user per role** (User accounts page) and log in as each to see
    the permission differences. New accounts start *inactive*: tick "Active".

## B. Everyday tasks

### Add a field to an existing model
1. Edit `models.py` (add `null=True`/`default=` if rows already exist).
2. `python manage.py makemigrations <app>` → read the file.
3. `python manage.py migrate` locally → run tests.
4. Add it to the form's `fields`, template, admin, audit snapshot (if money).
5. Deploy code, then **migrate production** (`14` §5).

### Add a new page for an existing app
URL name in `urls.py` → view (right permission mixin) → template extending
`base/base.html` → sidebar link guarded by `perms` → test (200 for allowed, 403
for others, redirect for anonymous).

### Add a brand-new app
`python manage.py startapp name apps/name` (create folder first), set
`name = "apps.name"` in its `apps.py`, add `'apps.name'` to `INSTALLED_APPS`, add
`path("name/", include("apps.name.urls"))`, define `app_name` in its urls.

### Add a role or change permissions
`07` §8.

### Change the harvest window length
`HARVEST_WINDOW_EXTRA_DAYS` in `apps/crops/models.py` (2 = three days). Update
labels like "Day N of 3" in `FieldBoardView`, and tests.

### Change minimum payment / currency rounding
`apps/sales/money.py` **and** the DB expression `line_total_expression()`; update
`unit_price` widget `min="50"` in `forms.py`; migration for validator text; tests.

### Add a notification category
`11` §11.

### Add an icon
`13` §9 (run `tools/subset_icons.py`, commit the font).

### Change colours / dark mode
`13` §4 and §11.

### Export data for backup
Sales → Orders/Payment Register/Reports → Export CSV; or Neon branch / `pg_dump`.

### Test emails safely
Leave `EMAIL_HOST` unset (console backend) and run
`python manage.py send_reminders --dry-run`. To really send, set the `EMAIL_*`
variables temporarily in the shell (see `14` §8).

### Look at what the production DB needs
`python prod_manage.py showmigrations` and `migrate --plan` (read-only).

## C. Upgrading in 2031 (Python, Django, packages)

1. Pin the current working state: tag the repo (`git tag last-known-good`).
2. Create a new virtual env; install **the old** `requirements.txt` → tests green.
3. Upgrade **one thing at a time**: Python minor version → `psycopg` →
   `dj-database-url`/`python-dotenv` → Django.
4. For Django: **one release at a time** (6.0 → 6.1 → …), because Django removes
   deprecated features after two releases. Read each release's notes; run with
   `python -W error::DeprecationWarning manage.py test` to surface warnings.
5. Things most likely to need attention: `UniqueConstraint(condition=…)`/
   `CheckConstraint(condition=…)` API names, `login_not_required` / auth
   middleware, `psycopg` options, `DEFAULT_FROM_EMAIL`, template/loader changes,
   Vercel's Python runtime support window (check their docs).
6. Check Vercel's current Django/Python deployment method before touching config
   files (the deployment checklist said exactly this).
7. Re-run `check --deploy`, the full tests, and the smoke test list (`14`).
8. Deploy to a **Preview** first.

## D. Troubleshooting table

| Symptom | Likely cause | First look |
|---|---|---|
| Local: `connection refused` / auth failed | Postgres not running / wrong `DB_*` | `.env` values; `psql` |
| `ImproperlyConfigured: SECRET_KEY` / system-check error | `DJANGO_SECRET_KEY` unset | `.env` |
| `DisallowedHost` / 400 | host not in `DJANGO_ALLOWED_HOSTS` | env var |
| CSRF 403 on login behind a domain | `DJANGO_CSRF_TRUSTED_ORIGINS` missing scheme (`https://…`) | env var |
| Prod: `UndefinedColumn` / `relation does not exist` | code deployed, migration not applied | `prod_manage.py showmigrations` |
| `setup_roles` says permission missing | migrations not applied | `migrate` first |
| User sees 403 on a page they "should" access | missing one of **all** required permissions | view's `permission_required` + role matrix |
| Link missing from sidebar | `perms` check in `sidebar.html` | role permissions |
| Icon shows as a word | new icon name not in subset font | run `tools/subset_icons.py` |
| CSS/JS change not visible | browser cache | bump `?v=` |
| Dashboard "Session expired" | session ended | reload & login |
| No emails | see `11` §10 |
| Cron returns 403 | `CRON_SECRET` unset/mismatch | Vercel env |
| Cron returns 404 | missing trailing slash / wrong path | `vercel.json` vs `dashboard/urls.py` |
| Cron returns 502 | one category failed or sends failed | response JSON + logs |
| "ManagementForm data is missing" | forgot `{{ formset.management_form }}` | template |
| Order edit refuses | stock shortfall or total below paid | message text |
| Can't delete X | PROTECT / blocked-delete (by design) | `is_deletion_blocked` |
| Wrong "today" at night | someone used `date.today()` | use `timezone.localdate()` |
| Unique violation on crop/field name | case-insensitive constraint | rename |

## E. Rules I would follow again (house style)

1. Derived values are never stored.
2. Every view lists *all* permissions it needs.
3. Money/stock writes: lock → re-check → write audit → one transaction.
4. Take parents from the URL, not the form.
5. Normalise in `clean_<field>`; relationships in `clean()`.
6. Raw colours only in `tokens.css`; bump cache versions.
7. Docstrings explain **what / where it fits / key decisions** (see
   `settings.py`, `dashboard/services.py`).
8. Test the allowed path **and** the denied/invalid path.
9. Production changes: plan → backup → migrate through `prod_manage.py` → verify → record.
10. When unsure whether a feature is needed: *"Does this solve a real farm
    problem today?"* If not, defer it.
