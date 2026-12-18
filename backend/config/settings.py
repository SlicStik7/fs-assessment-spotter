"""
Django settings for the Weather-Aware Truck Routing API.

Environment-specific values come from environment variables. In local
development they are loaded from backend/.env (see .env.example); real
environment variables always take precedence over the file.
"""

import os
import tempfile
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")


def env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


SECRET_KEY = os.environ.get("SECRET_KEY", "")
if not SECRET_KEY:
    raise ImproperlyConfigured("SECRET_KEY is not set. Copy backend/.env.example to backend/.env.")

DEBUG = env_bool("DEBUG", default=False)

ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1")
# Render sets this to the service's own host name (for example truck-routing.onrender.com).
RENDER_EXTERNAL_HOSTNAME = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "").strip()
if RENDER_EXTERNAL_HOSTNAME and RENDER_EXTERNAL_HOSTNAME not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)

CORS_ALLOWED_ORIGINS = env_list(
    "CORS_ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
)

# Render terminates HTTPS at its proxy and forwards plain HTTP with X-Forwarded-Proto.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Used only for server-side calls to Mapbox. Never include it in a response.
MAPBOX_TOKEN = os.environ.get("MAPBOX_TOKEN", "")

# Wind value the risk rules use: "gusts" (conservative, the default) or "sustained".
RISK_WIND_METRIC = "gusts"

# Geocoding is limited to these ISO 3166 alpha-2 countries (comma-separated).
GEOCODE_COUNTRIES = "us,ca"

# Empty tractor-trailer weight. Gross weight = load + tare, sent to Mapbox as max_weight.
TRUCK_TARE_LB = 35_000

# Add US hours-of-service breaks (30 min after 8 h driving, 10 h reset after 11 h) to ETAs.
# Default for plan requests, which can override it.
APPLY_HOS_BREAKS = True


# A stateless JSON API: no admin, auth, sessions or models.
INSTALLED_APPS = [
    "django.contrib.staticfiles",
    "corsheaders",
    "rest_framework",
    "routing",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    # Compress JSON responses (plan and heatmap shrink about 5-10x). Before anything that
    # reads or writes the response body.
    "django.middleware.gzip.GZipMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# Unused by the app (no models); configured only because Django expects a database.
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

# External API responses (geocoding, directions, forecasts) are cached here.
# Development: per-process memory. Production: files in the temp folder (/tmp on Render),
# so every gunicorn worker shares the geocoding, route and weather caches. Room for
# thousands of weather cells.
_CACHE_OPTIONS = {"MAX_ENTRIES": 20_000}
if DEBUG:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "routing",
            "OPTIONS": _CACHE_OPTIONS,
        }
    }
else:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
            "LOCATION": os.path.join(tempfile.gettempdir(), "truck-routing-cache"),
            "OPTIONS": _CACHE_OPTIONS,
        }
    }

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "UNAUTHENTICATED_USER": None,
    "EXCEPTION_HANDLER": "routing.api_errors.exception_handler",
}


LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
