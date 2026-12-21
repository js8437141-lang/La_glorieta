import os
from pathlib import Path
BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "cambiar-esto-en-produccion")
DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
ALLOWED_HOSTS = os.environ.get("DJANGO_HOSTS", "*").split(",")
INSTALLED_APPS = ["django.contrib.sessions", "django.contrib.messages",
                  "django.contrib.staticfiles", "core"]
MIDDLEWARE = ["django.middleware.security.SecurityMiddleware",
              "whitenoise.middleware.WhiteNoiseMiddleware",
              "django.contrib.sessions.middleware.SessionMiddleware",
              "django.middleware.common.CommonMiddleware",
              "django.middleware.csrf.CsrfViewMiddleware",
              "django.contrib.messages.middleware.MessageMiddleware"]
ROOT_URLCONF = "config.urls"
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates",
    "APP_DIRS": True, "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.messages.context_processors.messages",
        "core.context.global_ctx"]}}]
WSGI_APPLICATION = "config.wsgi.application"
# Sin base SQL: los datos viven en Google Sheets y la sesión en una cookie firmada.
DATABASES = {}
SESSION_ENGINE = "django.contrib.sessions.backends.signed_cookies"
MESSAGE_STORAGE = "django.contrib.messages.storage.cookie.CookieStorage"
LANGUAGE_CODE = "es-ar"
TIME_ZONE = "America/Argentina/San_Juan"
USE_TZ = True
STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
# Google Sheets
GOOGLE_SHEET_ID = os.environ.get("GOOGLE_SHEET_ID", "")
GOOGLE_CREDENTIALS_FILE = os.environ.get("GOOGLE_CREDENTIALS_FILE", str(BASE_DIR / "credenciales.json"))
SHEETS_CACHE_SECONDS = 20

STATIC_ROOT = BASE_DIR / "staticfiles"
GOOGLE_CREDENTIALS_JSON = os.environ.get("GOOGLE_CREDENTIALS_JSON", "")
CSRF_TRUSTED_ORIGINS = [o for o in os.environ.get("CSRF_ORIGINS", "").split(",") if o]

# --- Vercel ---
WHITENOISE_USE_FINDERS = True  # sirve los estáticos sin collectstatic
for _v in (os.environ.get("VERCEL_URL"), os.environ.get("VERCEL_PROJECT_PRODUCTION_URL")):
    if _v:
        CSRF_TRUSTED_ORIGINS.append("https://" + _v)

DATA_UPLOAD_MAX_MEMORY_SIZE = 4_000_000  # fotos ya achicadas viajan en el formulario (Vercel admite ~4,5 MB)

# Con DEBUG=0 Django no muestra los errores: así quedan en los Logs de Vercel
LOGGING = {"version": 1, "disable_existing_loggers": False,
           "handlers": {"consola": {"class": "logging.StreamHandler"}},
           "loggers": {"django.request": {"handlers": ["consola"], "level": "ERROR"}}}
