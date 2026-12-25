"""AAKAVI Spinning Mills ERP - settings.

All environment-specific values are read from environment variables so the
same code runs on a developer laptop (SQLite) and on a hosted server (PostgreSQL).
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# Load KEY=VALUE lines from .env (kept out of source control) into the environment.
_env = BASE_DIR / ".env"
if _env.exists():
    for _line in _env.read_text(encoding="utf-8").splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

SECRET_KEY = os.environ.get("ERP_SECRET_KEY", "dev-only-insecure-key-change-me")
DEBUG = os.environ.get("ERP_DEBUG", "1") == "1"
ALLOWED_HOSTS = [h for h in os.environ.get("ERP_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h]
CSRF_TRUSTED_ORIGINS = [h for h in os.environ.get("ERP_CSRF_ORIGINS", "").split(",") if h]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "core",
    "conversion",
    "costing",
    "daily_attendance",
    "daily_quality",
    "doubling",
    "electricity",
    "expenses",
    "machine_maintenance",
    "purchase",
    "sales",
    "spinning",
    "stock_transfer",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "core.querycache.QueryCacheMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "core.middleware.KeepSessionMiddleware",
    "core.middleware.CurrentUserMiddleware",
    "core.middleware.LoginRequiredMiddleware",
    "core.middleware.ReasonRequiredMiddleware",
    "core.querycache.AtomicPostMiddleware",     # keep it last
]

try:  # serve static files efficiently in production when whitenoise is installed
    import whitenoise  # noqa: F401
    MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")
except ImportError:
    pass

ROOT_URLCONF = "aakavi_erp.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.erp",
            ],
        },
    },
]

WSGI_APPLICATION = "aakavi_erp.wsgi.application"

# Database: SQLite by default; ERP_DATABASE_URL (e.g. Supabase) or ERP_DB_ENGINE=postgresql for production.
_db_url = os.environ.get("ERP_DATABASE_URL", "")
if _db_url:
    from urllib.parse import unquote, urlparse

    _u = urlparse(_db_url)
    # Opening a connection takes over a second, so on the live server (Railway) each of the 4 waitress threads keeps its
    # own. Supabase's session pooler allows only 15 clients: runserver starts a thread per browser connection and would
    # use them up, so everywhere else connections are closed after each request. ERP_DB_CONN_MAX_AGE overrides this.
    _live = bool(os.environ.get("RAILWAY_ENVIRONMENT_NAME") or os.environ.get("RAILWAY_ENVIRONMENT"))
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": (_u.path or "/postgres").lstrip("/") or "postgres",
            "USER": unquote(_u.username or ""),
            "PASSWORD": unquote(_u.password or ""),
            "HOST": _u.hostname,
            "PORT": str(_u.port or 5432),
            "ATOMIC_REQUESTS": False,     # core.querycache.AtomicPostMiddleware
            "CONN_MAX_AGE": int(os.environ.get("ERP_DB_CONN_MAX_AGE", "600" if _live else "0")),
            "CONN_HEALTH_CHECKS": True,      # a connection the pooler has dropped is opened again
            "DISABLE_SERVER_SIDE_CURSORS": True,     # not possible on the transaction pooler (6543), extra trips on the other
            "OPTIONS": {"sslmode": os.environ.get("ERP_DB_SSLMODE", "require")},
        }
    }
elif os.environ.get("ERP_DB_ENGINE", "sqlite") == "postgresql":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ.get("ERP_DB_NAME", "aakavi_erp"),
            "USER": os.environ.get("ERP_DB_USER", "aakavi"),
            "PASSWORD": os.environ.get("ERP_DB_PASSWORD", ""),
            "HOST": os.environ.get("ERP_DB_HOST", "localhost"),
            "PORT": os.environ.get("ERP_DB_PORT", "5432"),
            "ATOMIC_REQUESTS": False,     # core.querycache.AtomicPostMiddleware
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
            "ATOMIC_REQUESTS": False,     # core.querycache.AtomicPostMiddleware
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]

LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
WHITENOISE_MAX_AGE = 0 if DEBUG else 7 * 24 * 3600     # css and js links carry ?v=, which changes with the files
REPORT_CACHE_SECONDS = int(os.environ.get("ERP_REPORT_CACHE_SECONDS", "0" if DEBUG else "14400"))      # core/cached.py
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "/accounts/login/"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/accounts/login/"

CSRF_FAILURE_VIEW = "core.views.csrf_failure"

# In the memory of the one server process (waitress): logins, and what core/cached.py and core/querycache.py keep
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "OPTIONS": {"MAX_ENTRIES": 2000}}}

# Session controls
SESSION_ENGINE = "django.contrib.sessions.backends.cached_db"
SESSION_COOKIE_AGE = int(os.environ.get("ERP_SESSION_SECONDS", 8 * 3600))
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_SAVE_EVERY_REQUEST = False      # core.middleware.KeepSessionMiddleware renews it every 10 minutes of use
SESSION_COOKIE_HTTPONLY = True
if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = os.environ.get("ERP_SSL_REDIRECT", "1") == "1"
    SECURE_HSTS_SECONDS = 31536000
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

DATA_UPLOAD_MAX_NUMBER_FIELDS = 20000
FILE_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024

EMAIL_BACKEND = os.environ.get("ERP_EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = os.environ.get("ERP_EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("ERP_EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.environ.get("ERP_EMAIL_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("ERP_EMAIL_PASSWORD", "")
EMAIL_USE_TLS = True
DEFAULT_FROM_EMAIL = os.environ.get("ERP_FROM_EMAIL", "erp@localhost")

MESSAGE_TAGS = {40: "danger"}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "WARNING"},
}
