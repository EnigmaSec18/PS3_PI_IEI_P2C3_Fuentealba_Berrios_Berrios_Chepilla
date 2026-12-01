from pathlib import Path
import os

from django.core.exceptions import ImproperlyConfigured
from django.templatetags.static import static

BASE_DIR = Path(__file__).resolve().parent.parent

_DEV_SECRET_KEY = "django-insecure-vilas-motors-sgi-dev-key-cambiar-en-produccion"
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", _DEV_SECRET_KEY)

# Por defecto DEBUG=True para desarrollo local (VS Code). En producción: DJANGO_DEBUG=False
DEBUG = os.environ.get("DJANGO_DEBUG", "False").lower() == "true"

if not DEBUG and SECRET_KEY == _DEV_SECRET_KEY:
    raise ImproperlyConfigured("Define DJANGO_SECRET_KEY cuando DJANGO_DEBUG=False.")

ALLOWED_HOSTS = [
    h.strip()
    for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost").split(",")
    if h.strip()
]

INSTALLED_APPS = [
    "unfold",  # Debe ir SIEMPRE antes de django.contrib.admin
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "flota.apps.FlotaConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "flota.middleware.SGISecurityHeadersMiddleware",
]

ROOT_URLCONF = "vilas_sgi.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "flota.views.rbac_context",
            ],
        },
    },
]

WSGI_APPLICATION = "vilas_sgi.wsgi.application"
ASGI_APPLICATION = "vilas_sgi.asgi.application"

if os.environ.get("USE_POSTGRES", "false").lower() == "true":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ.get("PGDATABASE", "vilas_sgi"),
            "USER": os.environ.get("PGUSER", "postgres"),
            "PASSWORD": os.environ.get("PGPASSWORD", "postgres"),
            "HOST": os.environ.get("PGHOST", "127.0.0.1"),
            "PORT": os.environ.get("PGPORT", "5432"),
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "es-cl"
TIME_ZONE = "America/Santiago"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

STATIC_ROOT = BASE_DIR / "staticfiles"

if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_CONTENT_TYPE_NOSNIFF = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Rutas de autenticación unificada
LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/login/"

# Configuración moderna de Django Unfold (Tema Claro + Rojo Vilas Motors)
UNFOLD = {
    "SITE_TITLE": "Vilas Motors — Administración SGI",
    "SITE_HEADER": "Vilas Motors SGI",
    "SITE_SUBHEADER": "Alto Hospicio · Arica",
    "SITE_URL": "/",
    "SITE_LOGO": lambda request: static("flota/img/logo_vilas_motor.webp"),
    "SITE_ICON": lambda request: static("flota/img/logo_vilas_icon.webp"),
    "SHOW_HISTORY": True,
    "SHOW_VIEW_ON_SITE": True,
    "THEME": "light",
    "COLORS": {
        "primary": {
            "50": "rgb(254 242 242)",
            "100": "rgb(254 226 226)",
            "200": "rgb(254 202 202)",
            "300": "rgb(252 165 165)",
            "400": "rgb(248 113 113)",
            "500": "rgb(239 68 68)",
            "600": "rgb(220 38 38)",
            "700": "rgb(185 28 28)",
            "800": "rgb(153 27 27)",
            "900": "rgb(127 29 29)",
            "950": "rgb(69 10 10)",
        },
    },
}
