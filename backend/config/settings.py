import os
import mimetypes
import secrets
import sys
import warnings
from datetime import timedelta
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv
import dj_database_url

# 🚨 Force Render's environment to recognize Flutter's JavaScript and JSON files
mimetypes.add_type("application/javascript", ".js", True)
mimetypes.add_type("application/json", ".json", True)
mimetypes.add_type("application/manifest+json", ".webmanifest", True)

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

def env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}

def env_list(name: str, default: str = "") -> list[str]:
    value = os.getenv(name, default)
    return [item.strip() for item in value.split(",") if item.strip()]

DEBUG = env_bool("DJANGO_DEBUG", False)
DJANGO_TESTING = os.getenv("DJANGO_TESTING", "").strip().lower() in {"1", "true", "yes", "on"} or (
    len(sys.argv) > 1 and sys.argv[1] in {"test", "pytest"}
)

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "").strip()
if not SECRET_KEY:
    # Never ship a hardcoded production signing key. Local development and the
    # test runner get a random per-process key; production fails loudly.
    if DEBUG or DJANGO_TESTING:
        SECRET_KEY = secrets.token_urlsafe(64)
        warnings.warn(
            "DJANGO_SECRET_KEY is not set. Using an ephemeral development key. "
            "Set DJANGO_SECRET_KEY before deploying.",
            RuntimeWarning,
            stacklevel=2,
        )
    else:
        raise ImproperlyConfigured(
            "DJANGO_SECRET_KEY must be set when DJANGO_DEBUG is False. "
            "Copy backend/.env.example to backend/.env and set a long random value."
        )

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,0.0.0.0,192.168.56.1")
CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173,http://127.0.0.1:5173")
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS")

# Office Wi-Fi enforcement. Keep this configurable because office public IPs
# change. Leave empty to disable IP pinning for office punch-in/punch-out.
OFFICE_ALLOWED_IPS = env_list("OFFICE_ALLOWED_IPS", "223.181.57.171")
TRUST_X_FORWARDED_FOR = env_bool("TRUST_X_FORWARDED_FOR", True)

# Scheduled automatic punch-out authentication. The shared secret is read from
# the environment and is never stored in source control.
AUTO_PUNCH_OUT_SECRET = os.getenv("AUTO_PUNCH_OUT_SECRET", "").strip()

INSTALLED_APPS = [
    'jazzmin',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    
    
    'django.contrib.staticfiles', 
    'cloudinary_storage',         
    'cloudinary',
    
    'corsheaders',
    'rest_framework',
    'rest_framework_simplejwt',
    'accounts',
    'attendance',
]

JAZZMIN_SETTINGS = {
    "site_title": "KAS HR Admin",
    "site_header": "KAS Attendance",
    "site_brand": "HR Dashboard",
    "welcome_sign": "Welcome to the KAS HR Portal",
    "copyright": "KAS",

    # Add icons to your sidebar menus (using FontAwesome class names)
    "icons": {
        "accounts.Employee": "fas fa-users",
        "attendance.Attendance": "fas fa-clock",
        "attendance.SiteVisit": "fas fa-handshake",
        "auth.Group": "fas fa-shield-alt",
    },

    "order_with_respect_to": [
        "accounts",
        "accounts.Employee",
        "attendance",
        "attendance.Attendance",
        "attendance.SiteVisit",
        "attendance-reports",
    ],

    "custom_links": {
        "attendance": [
            {
                "name": "Attendance Reports",
                "url": "/admin/attendance-report/",
                "icon": "fas fa-file-excel",
                "permissions": ["attendance.view_attendance"],
            }
        ],
    },

    # Make the UI slightly more compact for data viewing
    "ui_tweaks": {
        "theme": "lumen",  # A clean, professional theme
        "navbar": "navbar-dark",
        "sidebar": "sidebar-dark-primary",
    },
}

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'corsheaders.middleware.CorsMiddleware',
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
        # 🚨 FIX 1: Removed 'frontend' from here. Django no longer interferes with Flutter.
        'DIRS': [], 
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

if os.getenv("DATABASE_URL"):
    DATABASES = {
        'default': dj_database_url.config(
            default=os.getenv('DATABASE_URL'),
            conn_max_age=600
        )
    }
else:
    sqlite_db_path = os.getenv("SQLITE_DB_PATH", "").strip()
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': Path(sqlite_db_path) if sqlite_db_path else BASE_DIR / 'db.sqlite3',
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

AUTH_USER_MODEL = 'accounts.Employee'
LANGUAGE_CODE = 'en-us'
TIME_ZONE = os.getenv("DJANGO_TIME_ZONE", "Asia/Kolkata")
USE_I18N = True
USE_TZ = True

# --- Security settings (safe defaults, overridable by environment) ---
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", False)
SESSION_COOKIE_SECURE = env_bool("DJANGO_SESSION_COOKIE_SECURE", not DEBUG)
CSRF_COOKIE_SECURE = env_bool("DJANGO_CSRF_COOKIE_SECURE", not DEBUG)
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = False
SECURE_HSTS_SECONDS = int(os.getenv("DJANGO_SECURE_HSTS_SECONDS", "0"))
SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS", False)
SECURE_HSTS_PRELOAD = env_bool("DJANGO_SECURE_HSTS_PRELOAD", False)
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024

REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': ('rest_framework_simplejwt.authentication.JWTAuthentication',),
    'DEFAULT_PERMISSION_CLASSES': ('rest_framework.permissions.IsAuthenticated',),
    'DEFAULT_RENDERER_CLASSES': ('rest_framework.renderers.JSONRenderer',),
}

SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(hours=8),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=7),
    'AUTH_HEADER_TYPES': ('Bearer',),
    'USER_ID_FIELD': 'id',
    'USER_ID_CLAIM': 'user_id',
}

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024

# --- 🚨 THE PERMANENT STATIC FILES CONFIGURATION ---

STATIC_URL = '/static/'
import os
STATIC_ROOT = os.path.join(BASE_DIR, 'staticfiles')
STATIC_ROOT = BASE_DIR / 'staticfiles'
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

STATICFILES_DIRS = [
    os.path.join(BASE_DIR, 'frontend'),
]

# Tell WhiteNoise to serve the Flutter folder natively at the root URL
WHITENOISE_ROOT = str(BASE_DIR / 'frontend')
WHITENOISE_INDEX_FILE = True
WHITENOISE_MANIFEST_STRICT = False

# 🚨 ADD THIS LINE BACK: Cloudinary's older code strictly requires this variable to exist
STATICFILES_STORAGE = 'django.contrib.staticfiles.storage.StaticFilesStorage'

# Cloudinary is optional. Only enable it when credentials are configured;
# otherwise use local filesystem storage so development and tests are reliable.
CLOUDINARY_URL = os.getenv("CLOUDINARY_URL", "").strip()
CLOUDINARY_CLOUD_NAME = os.getenv("CLOUDINARY_CLOUD_NAME", "").strip()

if CLOUDINARY_URL or CLOUDINARY_CLOUD_NAME:
    STORAGES = {
        "default": {
            "BACKEND": "cloudinary_storage.storage.MediaCloudinaryStorage",
        },
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
        },
    }
else:
    STORAGES = {
        "default": {
            "BACKEND": "django.core.files.storage.FileSystemStorage",
        },
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
        },
    }