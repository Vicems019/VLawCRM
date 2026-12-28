"""Configuración. Todo lo que cambia entre entornos llega por variables de entorno."""

import os
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

from django.core.exceptions import ImproperlyConfigured
from django.utils.csp import CSP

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

NOMBRE_APP = "VLawCRM"

# Vercel lee este archivo antes de nada: se avisa de una vez de todo lo que falta.
NECESARIAS_EN_VERCEL = (
    "SECRET_KEY", "DATABASE_URL", "DEMO_PASSWORD",
    "S3_ENDPOINT_URL", "S3_REGION", "S3_BUCKET", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY",
)
if os.environ.get("VERCEL"):
    _faltan = [v for v in NECESARIAS_EN_VERCEL if not os.environ.get(v, "").strip()]
    if _faltan:
        sys.tracebacklimit = 0  # Sin la traza, el registro muestra solo el mensaje útil.
        raise ImproperlyConfigured(f"Faltan estas variables en Vercel: {', '.join(_faltan)}.")

# En la web publicada nunca: enseñaría el código y la configuración en cada error.
DEBUG = os.environ.get("DEBUG") == "1" and not os.environ.get("VERCEL")
SECRET_KEY = os.environ.get("SECRET_KEY") or ("solo-para-desarrollo-local" if DEBUG else "")
if not SECRET_KEY:
    raise ImproperlyConfigured("Falta la variable SECRET_KEY.")

ALLOWED_HOSTS = _lista("ALLOWED_HOSTS", "localhost,127.0.0.1,.vercel.app")
CSRF_TRUSTED_ORIGINS = _lista("CSRF_TRUSTED_ORIGINS")
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",
    "crm",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "crm.seguridad.CabecerasMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "crm.idioma.IdiomaMiddleware",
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

# Se lee a mano, y no con urlparse, para admitir contraseñas con #, / o ? tal como las da Supabase.
_bd = re.fullmatch(
    r"postgres(?:ql)?://(?P<usuario>[^:]+):(?P<clave>.*)@(?P<equipo>[^@/:]+)(?::(?P<puerto>\d+))?/(?P<base>[^?]+)(?:\?.*)?",
    (os.environ.get("DATABASE_URL") or "postgresql://crm:crm@localhost:5432/crm").strip(),
)
if not _bd:
    raise ImproperlyConfigured("DATABASE_URL no tiene la forma postgresql://usuario:contraseña@equipo:puerto/base.")
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": _bd["base"],
        "USER": unquote(_bd["usuario"]),
        "PASSWORD": unquote(_bd["clave"]),
        "HOST": _bd["equipo"],
        "PORT": _bd["puerto"] or 5432,
        # El agrupador de conexiones de Supabase no admite cursores de servidor.
        "DISABLE_SERVER_SIDE_CURSORS": True,
        "OPTIONS": {
            "prepare_threshold": None,
            "sslmode": "require" if os.environ.get("VERCEL") else "prefer",
            # Abrir una conexión cifrada cuesta más que las consultas de una pantalla: se reutilizan.
            "pool": {"min_size": 0, "max_size": 4, "timeout": 10, "max_idle": 300},
        },
        "CONN_HEALTH_CHECKS": True,  # Descarta las que el servidor haya cerrado mientras tanto.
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
LANGUAGES = [("es", "Español"), ("en", "English")]
TIME_ZONE = "Europe/Madrid"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_ROOT = BASE_DIR / "media"

_archivos = {"BACKEND": "django.core.files.storage.FileSystemStorage"}
ERRORES_ALMACEN = (OSError,)
ARCHIVOS_EN_S3 = bool(os.environ.get("S3_BUCKET"))
if ARCHIVOS_EN_S3:
    from botocore.config import Config
    from botocore.exceptions import BotoCoreError, ClientError

    ERRORES_ALMACEN = (OSError, BotoCoreError, ClientError)
    _archivos = {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": {
            "bucket_name": os.environ["S3_BUCKET"],
            "endpoint_url": os.environ["S3_ENDPOINT_URL"],
            "region_name": os.environ["S3_REGION"],
            "access_key": os.environ["S3_ACCESS_KEY_ID"],
            "secret_key": os.environ["S3_SECRET_ACCESS_KEY"],
            # Supabase no admite todas las comprobaciones que boto3 añade por defecto para Amazon.
            "client_config": Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
            ),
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

IA_MODELO = os.environ.get("IA_MODELO") or "claude-sonnet-5-6"
IA_LIMITE_DIARIO = int(os.environ.get("IA_LIMITE_DIARIO") or 40)
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")

# La tarea diaria puede llegar por otra dirección: los enlaces de los correos usan siempre la principal.
_principal = os.environ.get("VERCEL_PROJECT_PRODUCTION_URL", "")
URL_PUBLICA = f"https://{_principal}" if _principal else ""
# Sin servidor de correo, los avisos se ven solo en la campanita.
CORREO_ACTIVO = bool(os.environ.get("CORREO_USUARIO") and os.environ.get("CORREO_CLAVE"))
CORREO_REMITENTE = f"{NOMBRE_APP} <{os.environ.get('CORREO_REMITENTE') or os.environ.get('CORREO_USUARIO', '').strip()}>"
MAILERS = {
    "default": {
        "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
        "OPTIONS": {
            "host": os.environ.get("CORREO_SERVIDOR") or "smtp.gmail.com",
            "port": int(os.environ.get("CORREO_PUERTO") or 587),
            "username": os.environ.get("CORREO_USUARIO", "").strip(),
            # Google enseña su contraseña de aplicación en grupos separados por espacios.
            "password": "".join(os.environ.get("CORREO_CLAVE", "").split()),
            "use_tls": True,
            "timeout": 10,
        },
    } if CORREO_ACTIVO else {"BACKEND": "django.core.mail.backends.dummy.EmailBackend"}
}

X_FRAME_OPTIONS = "SAMEORIGIN"  # El visor de PDF se muestra dentro de la propia web.
SESSION_COOKIE_AGE = 60 * 60 * 12

# Qué puede cargar el navegador. Aunque alguien colara un script en un dato, no se ejecutaría.
_almacen = "{0.scheme}://{0.netloc}".format(urlsplit(os.environ["S3_ENDPOINT_URL"])) if ARCHIVOS_EN_S3 else ""
_con_archivos = [CSP.SELF, *filter(None, [_almacen])]  # Los originales se abren desde el almacén.
SECURE_CSP = {
    "default-src": [CSP.SELF],
    "script-src": [CSP.SELF],
    "worker-src": [CSP.SELF, "data:", "blob:"],  # El captcha calcula en segundo plano.
    "style-src": [CSP.SELF, CSP.UNSAFE_INLINE],
    "img-src": [*_con_archivos, "data:"],
    "frame-src": _con_archivos,
    "frame-ancestors": [CSP.SELF],
    "form-action": [CSP.SELF],
    "base-uri": [CSP.NONE],
    "object-src": [CSP.NONE],
}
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
