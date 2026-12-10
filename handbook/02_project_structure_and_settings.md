# 02 — Project Structure and Settings

## 1. Repository map

```
farm_system/
├── manage.py              Django's command-line entry (runserver, migrate, test…)
├── prod_manage.py         SAFE wrapper to run manage.py against PRODUCTION (see 14)
├── vercel.json            Declares the daily cron job
├── requirements.txt       Pinned Python dependencies
├── config/                The "project" package (not a feature app)
│   ├── settings.py        All configuration, driven by environment variables
│   ├── urls.py            Root URL table
│   ├── view_mixins.py     ProtectedDeleteMixin shared by delete views
│   ├── wsgi.py / asgi.py  Entry points servers use to call Django
│   └── tests.py           Tests for 400/403/404/500 pages
├── apps/                  One folder per business area (see 01 §5)
│   └── <app>/
│       ├── models.py      Tables
│       ├── views.py       Request handlers
│       ├── urls.py        App routes (namespaced)
│       ├── forms.py       Validation of user input
│       ├── admin.py       Django admin registration
│       ├── migrations/    Versioned schema changes
│       └── tests*.py      Tests
├── templates/             ALL HTML (one folder per app + base/ shell)
├── static/                css/, js/, fonts/, images/ (hand-written, no build)
├── tools/subset_icons.py  Generates the tiny icon font (see 13)
├── docs/                  Earlier notes, deployment records (history)
└── media/                 Empty; the app has no user uploads
```

**Decision: apps live in `apps/` and are imported as `apps.sales` etc.** Grouping
keeps the root tidy. That is why `INSTALLED_APPS` lists `'apps.sales'` and each
`apps.py` carries the full dotted path.

**Decision: templates are centralised** in the top-level `templates/` folder
(`TEMPLATES['DIRS']`), not inside each app. Easier to find, and the shared
`base/` shell sits next to page templates. (`APP_DIRS=True` is still on, so
app-local templates would also work.)

## 2. What `settings.py` is (concept)

Settings are the knobs that make *one codebase* behave differently on your
laptop and in production. Django reads them from the module named in the
environment variable `DJANGO_SETTINGS_MODULE` (set to `config.settings` in
`manage.py` and `wsgi.py`).

### The "12-factor" idea

Anything that differs per environment, or is secret, comes from **environment
variables**, never from source code. `python-dotenv` loads a local `.env` file
for development; Vercel injects real environment variables in production.
`.gitignore` excludes `.env*` so secrets never reach GitHub.

### The three helper functions (top of `settings.py`)

```python
env_str(name, default="")   # read + .strip()
env_bool(name, default)     # "1/true/yes/on" (any case) → True, else False
env_int(name, default)      # blank → default; garbage → clear ImproperlyConfigured error
```

**Why they exist:** pasted env values often carry a trailing space or newline.
`"true\n"` used to silently become *False*; `"weekly "` crashed scheduled
emails. Stripping everywhere removes that whole class of bug. **Rule: always use
these helpers for new settings.**

## 3. Setting-by-setting tour

| Setting | Behaviour | Why |
|---|---|---|
| `SECRET_KEY` | From `DJANGO_SECRET_KEY`; `None` if missing | Django's system check then fails loudly instead of running insecurely |
| `DEBUG` | `DJANGO_DEBUG`, **default False** | Never leak tracebacks by accident |
| `ALLOWED_HOSTS` | Comma list from `DJANGO_ALLOWED_HOSTS` + `VERCEL_URL` | Blocks Host-header attacks; Vercel's preview URLs work automatically |
| `CSRF_TRUSTED_ORIGINS` | Comma list (with `https://`) | Needed for POSTs behind a proxy/custom domain |
| `INSTALLED_APPS` | Django contrib + 8 project apps | `humanize` enables thousands separators etc. |
| `MIDDLEWARE` | Standard 7 (see §4) | |
| `TEMPLATES` | `templates/` + app dirs; 4 context processors | `accounts.context_processors.account_role` adds the role badge |
| `DATABASES` | See §5 | |
| `AUTH_PASSWORD_VALIDATORS` | Django's 4 standard validators | |
| `LOGIN_URL` etc. | `accounts:login`; success → `dashboard:dashboard` | Named routes survive URL changes |
| `TIME_ZONE` | `Africa/Dar_es_Salaam` (override `DJANGO_TIME_ZONE`) | "Today" must be the farm's today (see §6) |
| `USE_TZ` | `True` | Datetimes stored in UTC |
| `STATIC_*` | `static/` source, `staticfiles/` collected | See `13`, `14` |
| `DASHBOARD_REFRESH_SECONDS` | default 60 | Polling interval |
| `HARVEST_REMINDER_LEAD_DAYS` | default 3 | "Window opens soon" threshold |
| `SITE_URL` | `DJANGO_SITE_URL`, trailing `/` stripped | Absolute links in emails; **no links if unset** |
| `CRON_SECRET` | shared secret | Without it the cron endpoint refuses everything |
| `PAYMENT_DUE_REMINDER_LEAD_DAYS` | 3 | Reminder before due date |
| `PAYMENT_OVERDUE_REMINDER_INTERVAL_DAYS` | 7 | Repeat overdue reminders every N days |
| `SALES_SUMMARY_FREQUENCY` | `weekly` (daily/weekly/monthly) | |
| `NOTIFICATION_MAX_ATTEMPTS` | 5 | Retries before giving up |
| `NOTIFICATION_RETRY_BASE_SECONDS` | 3600 | Exponential backoff base |
| `NOTIFICATION_STALE_ATTEMPT_MINUTES` | 90 | A "sending" row older than this is considered crashed |
| `NOTIFICATION_DELIVERY_BATCH_SIZE` | 200 | Cap per cron run |
| `NOTIFICATION_RETENTION_DAYS` | 90 | Purge finished delivery rows |
| `EMAIL_*`, `DEFAULT_FROM_EMAIL` | SMTP if `EMAIL_HOST` set, else **console backend** | Dev never sends real mail by accident |

### Complete environment-variable checklist

| Variable | Needed in prod? | Notes |
|---|---|---|
| `DJANGO_SECRET_KEY` | **Yes** | Long random string, different from dev |
| `DJANGO_DEBUG` | Yes (`False`) | `prod_manage.py` refuses to run unless explicitly false |
| `DJANGO_ALLOWED_HOSTS` | Yes | Your domain(s) |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Usually | e.g. `https://your-domain` |
| `DATABASE_URL` | **Yes** | Neon connection string |
| `DB_CONN_MAX_AGE` | No | default 60 |
| `DJANGO_TIME_ZONE` | No | default Dar es Salaam |
| `DJANGO_SITE_URL` | For email links | |
| `CRON_SECRET` | **Yes** for emails | `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USE_TLS`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL` | For real email | Gmail SMTP + App Password (see `14`) |
| `DB_NAME/USER/PASSWORD/HOST/PORT` | Local only | Used when `DATABASE_URL` is absent |
| the notification/dashboard tunables above | No | Defaults are sensible |

## 4. Middleware: the onion around every request

Middleware are layers each request passes through on the way in, and the
response passes back out. Order matters.

| Middleware | What it does |
|---|---|
| `SecurityMiddleware` | Security headers/redirect features (HSTS etc. if configured) |
| `SessionMiddleware` | Loads the session (the "who am I" cookie → server data) |
| `CommonMiddleware` | Normalises URLs (e.g. adds trailing slash) |
| `CsrfViewMiddleware` | Rejects forged POSTs |
| `AuthenticationMiddleware` | Attaches `request.user` |
| `MessageMiddleware` | Flash messages storage |
| `XFrameOptionsMiddleware` | Stops other sites framing your pages (clickjacking) |

⚠️ **There is no static-file middleware** (e.g. WhiteNoise) and **no**
`LoginRequiredMiddleware`. See `16` for what that implies.

## 5. Database configuration (and why it looks odd)

```python
if DATABASE_URL:     # production (Neon)
    dj_database_url.parse(DATABASE_URL,
        conn_max_age=env_int("DB_CONN_MAX_AGE", 60),
        conn_health_checks=True,
        disable_server_side_cursors=True,
        ssl_require=True)
else:                # local PostgreSQL
    uses DB_NAME, DB_USER, DB_PASSWORD, DB_HOST, DB_PORT
```

* **One URL string** (`DATABASE_URL`) is the hosting industry's standard;
  `dj-database-url` converts it to Django's dict.
* `ssl_require=True`: Neon only accepts encrypted connections.
* `conn_max_age=60`: reuse a connection for up to a minute, saving the cost of
  reconnecting to a remote database on every request. `conn_health_checks`
  re-tests a reused connection before use (serverless freezes connections).
* `disable_server_side_cursors=True`: needed when a connection **pooler**
  (like Neon's pooled endpoint / PgBouncer in transaction mode) sits between
  Django and PostgreSQL; server-side cursors break there. It is a *quiet*
  but important setting. ⚠️ The comment above it in `settings.py` still says
  "connection lifetime is set to zero"; that is stale, the default is 60.
* **No SQLite fallback.** Local development also uses PostgreSQL so local and
  production behave the same (case-insensitive unique indexes, row locks and
  `select_for_update` don't work properly on SQLite).

## 6. Time zones: the quiet source of bugs

* Django stores aware datetimes in **UTC** (`USE_TZ=True`).
* "Today" is calculated with `django.utils.timezone.localdate()`, which uses
  `TIME_ZONE` (Dar es Salaam, UTC+3). **Never use `date.today()` or
  `timezone.now().date()`**: that is the UTC date, wrong for ~3 hours every
  night. The code consistently uses `localdate()`.
* Because Vercel Cron runs in UTC, `0 4 * * *` is 07:00 farm time.

## 7. The context processor

`apps/accounts/context_processors.py` adds `account_role_display` to every
template so the navbar can show "Sales Manager" under the user's name. It reuses
`get_role_names(user)`, which caches roles on the request's user object so the
navbar and the permission mixins do not each hit the database (each query is a
network round trip to Neon).

## 8. Entry points: `wsgi.py` and `asgi.py`

**WSGI/ASGI** are the standard Python interfaces between a web server and a web
application. `config/wsgi.py` exposes a callable named `application`;
a server (Vercel's Python runtime, gunicorn, …) calls it for every request. The
project uses WSGI (synchronous). ⚠️ How Vercel locates it is a dashboard/runtime
detail not visible in the repo (see `14`, `16`).

## 9. Dependencies (`requirements.txt`)

Actually used: `Django`, `psycopg` + `psycopg-binary` (PostgreSQL driver v3),
`dj-database-url`, `python-dotenv`, `asgiref`, `sqlparse`, `tzdata`.
**Leftovers from an abandoned Tailwind experiment:** `django-tailwind`,
`pytailwindcss`, `cookiecutter`, `Jinja2`, `rich`, `click`, … They are not
registered in `INSTALLED_APPS`. Safe to prune after testing, but not urgent.
