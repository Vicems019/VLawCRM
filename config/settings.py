"""Configuración. Todo lo que cambia entre entornos llega por variables de entorno."""

import os
from pathlib import Path
from urllib.parse import unquote, urlparse

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def _cargar_env(ruta):
    """Lee un archivo .env sencillo sin pisar las variables ya definidas."""
    if not ruta.exists():
        return
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if linea and not linea.startswith("#") and "=" in linea:
            clave, valor = linea.split("=", 1)
            os.environ.setdefault(clave.strip(), valor.strip())


def _lista(nombre, defecto=""):
    return [v.strip() for v in os.environ.get(nombre, defecto).split(",") if v.strip()]


_cargar_env(BASE_DIR / ".env")

NOMBRE_APP = "VRightsCRM"

DEBUG = os.environ.get("DEBUG") == "1"
SECRET_KEY = os.environ.get("SECRET_KEY") or ("solo-para-desarrollo-local" if DEBUG else "")
if not SECRET_KEY:
    raise ImproperlyConfigured("Falta la variable SECRET_KEY.")

ALLOWED_HOSTS = _lista("ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = _lista("CSRF_TRUSTED_ORIGINS")
# Vercel informa de la dirección de cada despliegue y de la dirección pública del proyecto.
ALLOWED_HOSTS += [os.environ[v] for v in ("VERCEL_URL", "VERCEL_PROJECT_PRODUCTION_URL") if os.environ.get(v)]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "crm",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "crm.contexto.general",
            ]
        },
    }
]

_bd = urlparse(os.environ.get("DATABASE_URL", "postgresql://crm:crm@localhost:5432/crm"))
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": _bd.path.lstrip("/"),
        "USER": unquote(_bd.username or ""),
        "PASSWORD": unquote(_bd.password or ""),
        "HOST": _bd.hostname,
        "PORT": _bd.port or 5432,
        # El agrupador de conexiones de Supabase no admite cursores de servidor.
        "DISABLE_SERVER_SIDE_CURSORS": True,
        "OPTIONS": {"prepare_threshold": None},
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_USER_MODEL = "crm.Usuario"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": f"django.contrib.auth.password_validation.{v}"}
    for v in (
        "UserAttributeSimilarityValidator",
        "MinimumLengthValidator",
        "CommonPasswordValidator",
        "NumericPasswordValidator",
    )
]
LOGIN_URL = "entrar"
LOGIN_REDIRECT_URL = "panel"
LOGOUT_REDIRECT_URL = "entrar"

LANGUAGE_CODE = "es"
TIME_ZONE = "Europe/Madrid"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_ROOT = BASE_DIR / "media"

_archivos = {"BACKEND": "django.core.files.storage.FileSystemStorage"}
ARCHIVOS_EN_S3 = bool(os.environ.get("S3_BUCKET"))
if ARCHIVOS_EN_S3:
    _archivos = {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": {
            "bucket_name": os.environ["S3_BUCKET"],
            "endpoint_url": os.environ["S3_ENDPOINT_URL"],
            "region_name": os.environ["S3_REGION"],
            "access_key": os.environ["S3_ACCESS_KEY_ID"],
            "secret_key": os.environ["S3_SECRET_ACCESS_KEY"],
            "addressing_style": "path",
            "default_acl": None,
            "querystring_auth": True,
            "querystring_expire": 300,
            "file_overwrite": False,
        },
    }
STORAGES = {
    "default": _archivos,
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        if DEBUG
        else "whitenoise.storage.CompressedManifestStaticFilesStorage"
    },
}

# Vercel admite como máximo 4,5 MB por petición; dejamos margen para el formulario.
MAX_SUBIDA_MB = int(os.environ.get("MAX_SUBIDA_MB", "4"))

IA_MODELO = os.environ.get("IA_MODELO") or "claude-opus-5-6"
IA_LIMITE_DIARIO = int(os.environ.get("IA_LIMITE_DIARIO") or 40)
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")

X_FRAME_OPTIONS = "SAMEORIGIN"  # El visor de PDF se muestra dentro de la propia web.
SESSION_COOKIE_AGE = 60 * 60 * 12
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = os.environ.get("SIN_HTTPS") != "1"
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = SECURE_SSL_REDIRECT
    SECURE_HSTS_SECONDS = 60 * 60 * 24 * 30

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"consola": {"class": "logging.StreamHandler"}},
    "loggers": {"crm": {"handlers": ["consola"], "level": "INFO"}},
}
