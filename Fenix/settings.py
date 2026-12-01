import os
from pathlib import Path

# Build paths inside the project like this: BASE_DIR / "subdir".
BASE_DIR = Path(__file__).resolve().parent.parent

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.environ.get("SECRET_KEY", "django-insecure-+k^lj*-z98x3n_=dmk4$h-7@v3s^&i51cb)z%gs#+yldhkg*gg")

# SECURITY WARNING: don"t run with debug turned on in production!
DEBUG = os.environ.get("DEBUG", "True") == "True"

ALLOWED_HOSTS = ["*"]


# Application definition

INSTALLED_APPS = [
    "daphne",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "tgbot",
    "webtgbot",
    # "tgbot2",  # o'chirilgan: admin'da ko'rinmaydi, startbot2 ishlamaydi (jadvallari bazada qoladi)
    "notifications",
    "channels",
    "maxbot",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "Fenix.urls"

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
            ],
        },
    },
]

WSGI_APPLICATION = "Fenix.wsgi.application"
ASGI_APPLICATION = "Fenix.asgi.application"


# Database
# https://docs.djangoproject.com/en/4.2/ref/settings/#databases

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}


# Password validation
# https://docs.djangoproject.com/en/4.2/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]


# Internationalization
# https://docs.djangoproject.com/en/4.2/topics/i18n/

LANGUAGE_CODE = "ru"

TIME_ZONE = "Asia/Tashkent"

USE_I18N = True

USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/4.2/howto/static-files/

STATIC_URL = "/staticfiles/"
STATICFILES_DIRS = []
STATIC_ROOT = BASE_DIR / "staticfiles"

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"


# Default primary key field type
# https://docs.djangoproject.com/en/4.2/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# Django Channels
CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {
            # socket_timeout channels_redis'ning 5 soniyalik BZPOPMIN kutishidan katta bo'lishi shart:
            # redis-py 8 da standart socket_timeout=5 s, aks holda WebSocket "Timeout reading" bilan uziladi
            "hosts": [{"address": "redis://127.0.0.1:6379", "socket_timeout": 10}],
        },
    },
}


# Celery
CELERY_BROKER_URL = "redis://127.0.0.1:6379/1"
CELERY_RESULT_BACKEND = "redis://127.0.0.1:6379/1"


# Bot configuration
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
WEB_DOMAIN = os.environ.get("WEB_DOMAIN", "https://your-domain.com")


# ─── MAX Messenger Bot ─────────────────────────────
# Token faqat environment variable orqali beriladi (kodga/bazaga yozilmaydi)
MAX_BOT_TOKEN = os.environ.get("MAX_BOT_TOKEN", "")
MAX_API_URL = os.environ.get("MAX_API_URL", "https://platform-api2.max.ru")
# platform-api2.max.ru sertifikati «Russian Trusted Root CA» (Mintsifra) bilan imzolangan:
# u tizimga o'rnatilmagan bo'lsa — .pem fayl yo'lini shu yerga bering
MAX_CA_BUNDLE = os.environ.get("MAX_CA_BUNDLE", "")
# Zayavkalar yuboriladigan MAX guruh chat_id (bo'sh bo'lsa — MAX ID'si bor adminlarga)
MAX_REQUESTS_CHAT_ID = os.environ.get("MAX_REQUESTS_CHAT_ID", "")
