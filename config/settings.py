"""
Project settings: environment-based configuration for local and hosted runs.

WHAT THIS FILE DOES
    Tells Django which apps, middleware, templates, database, authentication,
    timezone, and static-file paths to use.

WHERE IT FITS
    Django loads this module through DJANGO_SETTINGS_MODULE. config/urls.py
    provides the root routes and config/wsgi.py / config/asgi.py use it when
    starting the application.

KEY DECISIONS
    Credentials and deployment-specific values come from the environment so
    local and hosted environments can use separate settings without storing
    secrets in source control.
"""

from pathlib import Path
import os

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent.parent

# Load local development values when a .env file exists; deployment platforms
# normally provide the same settings directly as environment variables.
load_dotenv(BASE_DIR / ".env")


# Environment values are often pasted with a trailing space or newline ("true\n",
# "weekly "). These helpers strip them, so such a paste can never silently turn a
# setting off or crash the site. Use them for every environment variable.
def env_str(name, default=""):
    return os.environ.get(name, default).strip()


def env_bool(name, default=False):
    return env_str(name, str(default)).lower() in {"1", "true", "yes", "on"}


def env_int(name, default):
    value = env_str(name)
    if not value:
        return default  # unset or blank: use the default instead of crashing
    try:
        return int(value)
    except ValueError:
        raise ImproperlyConfigured(
            f"Environment variable {name} must be a whole number, got {value!r}."
        ) from None


# Django requires a private key for signing sessions and other security data.
# If unset, this is None and Django's system check will report an invalid setup.
SECRET_KEY = env_str("DJANGO_SECRET_KEY") or None

# Debug pages are on only for "1", "true", "yes" or "on" (case-insensitive, extra
# spaces ignored); missing or any other value keeps DEBUG off, which avoids
# exposing tracebacks by default.
DEBUG = env_bool("DJANGO_DEBUG", False)

# Hosts are comma-separated. An empty value leaves no allowed production hosts,
# so requests with ordinary host headers will be rejected by Django.
ALLOWED_HOSTS = [
    host.strip()
    for host in env_str("DJANGO_ALLOWED_HOSTS").split(",")
    if host.strip()
]

# Vercel provides its deployment hostname separately; add it to Django's
# allowed host names when present. Supply a hostname, not a URL with a scheme.
vercel_url = env_str("VERCEL_URL")

if vercel_url and vercel_url not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(vercel_url)


# These origins are for trusted cross-site POSTs protected by CSRF middleware.
# With no configured origins, Django accepts only its normal same-origin rules.
CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in env_str("DJANGO_CSRF_TRUSTED_ORIGINS").split(",")
    if origin.strip()
]


# Application definition

# Project apps use the apps.<name> import path because they are grouped under
# the repository's apps/ package; Django's built-in apps provide shared features.
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.humanize',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'apps.accounts',
    'apps.crops',
    'apps.customers',
    'apps.dashboard',
    'apps.harvests',
    'apps.notifications',
    'apps.sales',
    'apps.testing',
]

INTERNAL_IPS = [
    "127.0.0.1",
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        # Search the shared templates/ folder as well as app-level templates
        # enabled by APP_DIRS below.
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                # Make request, signed-in user, and flash messages available
                # to templates; the final processor adds account_role_display.
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'apps.accounts.context_processors.account_role',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'




# Database
# https://docs.djangoproject.com/en/6.0/ref/settings/#databases


import dj_database_url


# Hosted Vercel deployments pass a single DATABASE_URL. SSL is required for
# that connection. Connection lifetime is set to zero; the deployment checklist
# identifies Vercel as the target, but does not explain this specific choice.
# NOTE: Confirm the intended connection-lifetime policy before changing it.
DATABASE_URL = env_str("DATABASE_URL")

if DATABASE_URL:
    # Production: connect to Neon through its connection URL.
    DATABASES = {
        "default": dj_database_url.parse(
            DATABASE_URL,
            conn_max_age=env_int("DB_CONN_MAX_AGE", 60),
            conn_health_checks=True,
            disable_server_side_cursors=True,
            ssl_require=True,
        )
    }
else:
    # Local development: use your existing local PostgreSQL database.
    # Without DATABASE_URL, use the local PostgreSQL settings supplied by
    # DB_NAME, DB_USER, DB_PASSWORD, DB_HOST, and DB_PORT. No SQLite fallback or
    # useful local connection defaults are configured here.
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": env_str("DB_NAME"),
            "USER": env_str("DB_USER"),
            "PASSWORD": env_str("DB_PASSWORD"),
            "HOST": env_str("DB_HOST"),
            "PORT": env_str("DB_PORT"),
        }
    }


# Password validation
# https://docs.djangoproject.com/en/6.0/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

# Protected views send anonymous users here. A successful login goes to the
# dashboard unless a safe `next` destination was requested. Logout returns to
# login after its POST clears the session.
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "dashboard:dashboard"
LOGOUT_REDIRECT_URL = "accounts:login"


# Internationalization
# https://docs.djangoproject.com/en/6.0/topics/i18n/

LANGUAGE_CODE = 'en-us'

# Aware datetimes are always stored as UTC in the database. TIME_ZONE controls
# what "today" means and how times are displayed. Harvest windows, reminders and
# the dashboard all compare calendar dates, so this must be the farm's own zone.
# Override with DJANGO_TIME_ZONE if needed.
TIME_ZONE = env_str("DJANGO_TIME_ZONE", "Africa/Dar_es_Salaam")

USE_I18N = True

USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/6.0/howto/static-files/

# 1. The URL prefix used to access static files in the browser (e.g., /static/css/style.css)
# Django finds static files under STATICFILES_DIRS; collectstatic copies them
# to STATIC_ROOT for deployment.
STATIC_URL = 'static/'

# 2. Additional root-level directories where Django looks for static files during development
STATICFILES_DIRS = [
    BASE_DIR / 'static',
]

# Destination for collected static files during deployment.
STATIC_ROOT = BASE_DIR / "staticfiles"

# Dashboard and reminders
# --------------------------------------------------------------------------

# How often (seconds) an open dashboard tab quietly re-checks for changes. The
# tab pauses while hidden. This is polling rather than WebSockets because the
# site runs on serverless functions that cannot keep a connection open.
DASHBOARD_REFRESH_SECONDS = env_int("DASHBOARD_REFRESH_SECONDS", 60)

# A harvest window counts as "coming up" this many days ahead in the daily
# email digest.
HARVEST_REMINDER_LEAD_DAYS = env_int("HARVEST_REMINDER_LEAD_DAYS", 3)

# Public base URL used for links inside reminder emails, e.g.
# "https://your-domain.example". Emails omit links when it is not set.
SITE_URL = env_str("DJANGO_SITE_URL").rstrip("/")

# Shared secret that authorises the scheduled digest endpoint. Vercel Cron sends
# it as "Authorization: Bearer <CRON_SECRET>". When unset the endpoint refuses
# every request.
CRON_SECRET = env_str("CRON_SECRET")

# The existing daily Vercel Cron runs all scheduled notification categories.
PAYMENT_DUE_REMINDER_LEAD_DAYS = env_int("PAYMENT_DUE_REMINDER_LEAD_DAYS", 3)
PAYMENT_OVERDUE_REMINDER_INTERVAL_DAYS = env_int(
    "PAYMENT_OVERDUE_REMINDER_INTERVAL_DAYS", 7
)
SALES_SUMMARY_FREQUENCY = env_str("SALES_SUMMARY_FREQUENCY", "weekly").lower()
NOTIFICATION_MAX_ATTEMPTS = env_int("NOTIFICATION_MAX_ATTEMPTS", 5)
NOTIFICATION_RETRY_BASE_SECONDS = env_int("NOTIFICATION_RETRY_BASE_SECONDS", 3600)
NOTIFICATION_STALE_ATTEMPT_MINUTES = env_int("NOTIFICATION_STALE_ATTEMPT_MINUTES", 90)
NOTIFICATION_DELIVERY_BATCH_SIZE = env_int("NOTIFICATION_DELIVERY_BATCH_SIZE", 200)
# Finished delivery records (they hold customer names and amounts) are deleted
# after this many days.
NOTIFICATION_RETENTION_DAYS = env_int("NOTIFICATION_RETENTION_DAYS", 90)

# Explicit backend selection supports SMTP and other Django email providers.
# Without either an explicit backend or SMTP host, development prints emails
# to the console instead of sending them unexpectedly.
EMAIL_HOST = env_str("EMAIL_HOST")
EMAIL_BACKEND = env_str(
    "EMAIL_BACKEND",
    (
        "django.core.mail.backends.smtp.EmailBackend"
        if EMAIL_HOST
        else "django.core.mail.backends.console.EmailBackend"
    ),
)
EMAIL_PORT = env_int("EMAIL_PORT", 587)
EMAIL_HOST_USER = env_str("EMAIL_HOST_USER")
EMAIL_HOST_PASSWORD = env_str("EMAIL_HOST_PASSWORD")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
EMAIL_USE_SSL = env_bool("EMAIL_USE_SSL", False)
EMAIL_TIMEOUT = env_int("EMAIL_TIMEOUT", 8)
DEFAULT_FROM_EMAIL = env_str("DEFAULT_FROM_EMAIL", "Farm System <no-reply@localhost>")
