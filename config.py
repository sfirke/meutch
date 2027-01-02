import logging
import os
from datetime import timedelta

from dotenv import load_dotenv

basedir = os.path.abspath(os.path.dirname(__file__))
load_dotenv()


def parse_email_allowlist(raw_string):
    """Parse EMAIL_ALLOWLIST from comma-separated string.

    Args:
        raw_string: Raw string from environment variable (may contain leading/trailing whitespace)

    Returns:
        List of lowercase email addresses if raw_string is non-empty after stripping, otherwise None.
        Empty entries (from extra commas or whitespace-only tokens) are filtered out.
        Emails are normalized to lowercase for case-insensitive comparison.
    """
    stripped = raw_string.strip() if raw_string else ""
    if not stripped:
        return None
    return [email.strip().lower() for email in stripped.split(",") if email.strip()]


def parse_server_name(raw_string):
    """Parse SERVER_NAME to extract domain and URL scheme.

    Args:
        raw_string: Raw SERVER_NAME from environment variable (may include scheme)

    Returns:
        Tuple of (server_name, scheme) where:
        - server_name is the domain/host part (or None if empty)
        - scheme is 'http' or 'https' (defaults to 'https' if not specified)

    Examples:
        >>> parse_server_name('https://example.com')
        ('example.com', 'https')
        >>> parse_server_name('http://localhost:5000')
        ('localhost:5000', 'http')
        >>> parse_server_name('example.com')
        ('example.com', 'https')
    """
    if not raw_string:
        return None, "https"

    if raw_string.startswith("http://"):
        return raw_string.replace("http://", ""), "http"
    elif raw_string.startswith("https://"):
        return raw_string.replace("https://", ""), "https"
    else:
        # No scheme provided, assume https for safety
        return raw_string, "https"


def parse_bool_env(raw_value, default=False):
    """Parse a boolean environment variable with a safe default."""
    if raw_value is None:
        return default
    return str(raw_value).strip().lower() in ("1", "true", "yes", "on")


def parse_log_level_env(raw_value, default):
    """Resolve a LOG_LEVEL environment variable to a logging level.

    Accepts a level name ("INFO", "debug") or a numeric level. An unrecognized
    value falls back to *default* rather than raising: a typo in a deploy-time
    environment variable should not stop the app from booting, and the worst
    case is that logs stay at the level they would have had anyway.
    """
    if raw_value is None:
        return default

    candidate = str(raw_value).strip().upper()
    if not candidate:
        return default

    if candidate.isascii() and candidate.isdigit():
        resolved = int(candidate)
    else:
        resolved = logging.getLevelNamesMapping().get(candidate, default)

    # 0 (NOTSET) on the root logger means "log everything", which is never what an
    # operator typing 0 wants, so treat it as unrecognized.
    return resolved if resolved > 0 else default


def parse_int_env(raw_value, default):
    """Parse an integer environment variable with a safe default."""
    if raw_value is None or str(raw_value).strip() == "":
        return default

    return int(raw_value)


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY")
    if not SECRET_KEY:
        if os.environ.get("FLASK_ENV") == "development":
            SECRET_KEY = "dev-key-change-this"
        else:
            raise ValueError(
                "SECRET_KEY environment variable must be set for production. "
                "Please set it in your deployment platform's environment variables. "
                "You can generate one with: python -c 'import secrets; print(secrets.token_hex(32))'"
            )

    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL")
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # File Storage Configuration
    # STORAGE_BACKEND must be set to either "local" or "digitalocean"
    # - "local": Uses local file system (app/static/uploads/)
    # - "digitalocean": Uses DigitalOcean Spaces (requires all DO_SPACES_* variables)
    # Defaults to "local" in development, must be explicitly set in production/staging
    STORAGE_BACKEND = os.environ.get("STORAGE_BACKEND", "").lower()

    # DigitalOcean Spaces configuration (required when STORAGE_BACKEND="digitalocean")
    DO_SPACES_REGION = os.environ.get("DO_SPACES_REGION")
    DO_SPACES_KEY = os.environ.get("DO_SPACES_KEY")
    DO_SPACES_SECRET = os.environ.get("DO_SPACES_SECRET")
    DO_SPACES_BUCKET = os.environ.get("DO_SPACES_BUCKET")

    def validate_storage_config(self):
        """Validate storage backend configuration."""
        flask_env = os.environ.get("FLASK_ENV", "production")

        # In development, default to local storage if not specified
        if flask_env == "development" and not self.STORAGE_BACKEND:
            self.STORAGE_BACKEND = "local"

        # In production/staging, STORAGE_BACKEND must be explicitly set
        if flask_env in ("production", "staging") and not self.STORAGE_BACKEND:
            raise ValueError(
                f"STORAGE_BACKEND must be explicitly set in {flask_env} environment. "
                "Set to 'local' or 'digitalocean'."
            )

        # Validate STORAGE_BACKEND value
        if self.STORAGE_BACKEND not in ("local", "digitalocean"):
            raise ValueError(
                f"Invalid STORAGE_BACKEND: '{self.STORAGE_BACKEND}'. "
                "Must be 'local' or 'digitalocean'."
            )

        # If DigitalOcean is selected, validate all credentials are present
        if self.STORAGE_BACKEND == "digitalocean":
            missing_vars = []
            if not self.DO_SPACES_REGION:
                missing_vars.append("DO_SPACES_REGION")
            if not self.DO_SPACES_KEY:
                missing_vars.append("DO_SPACES_KEY")
            if not self.DO_SPACES_SECRET:
                missing_vars.append("DO_SPACES_SECRET")
            if not self.DO_SPACES_BUCKET:
                missing_vars.append("DO_SPACES_BUCKET")

            if missing_vars:
                raise ValueError(
                    f"STORAGE_BACKEND is set to 'digitalocean' but the following "
                    f"required environment variables are missing: {', '.join(missing_vars)}"
                )

        if flask_env in ("production", "staging") and not os.environ.get("DATABASE_URL"):
            raise ValueError("DATABASE_URL must be set in production and staging environments.")

        if flask_env in ("production", "staging") and not os.environ.get("JWT_SECRET_KEY"):
            raise ValueError(
                "JWT_SECRET_KEY must be explicitly set in production and staging environments "
                "and must be a different value in each. Unlike session cookies, JWTs are bearer "
                "tokens with no domain binding — a shared key lets tokens issued in one "
                "environment authenticate against the other. "
                "Generate with: python -c 'import secrets; print(secrets.token_hex(32))'"
            )

    # Mailgun configuration
    MAILGUN_API_KEY = os.environ.get("MAILGUN_API_KEY")
    MAILGUN_DOMAIN = os.environ.get("MAILGUN_DOMAIN")
    MAILGUN_REPLY_PREFIX = os.environ.get("MAILGUN_REPLY_PREFIX", "")
    MAILGUN_WEBHOOK_SIGNING_KEY = os.environ.get("MAILGUN_WEBHOOK_SIGNING_KEY")
    MAILGUN_API_URL = (
        f"https://api.mailgun.net/v3/{os.environ.get('MAILGUN_DOMAIN')}/messages"
        if os.environ.get("MAILGUN_DOMAIN")
        else None
    )

    # Email allowlist (for staging/testing - restricts who can receive emails)
    # Comma-separated list of email addresses. If set, only these addresses receive emails.
    # Leave empty or unset in production to send to all users.
    _email_allowlist_raw = os.environ.get("EMAIL_ALLOWLIST", "").strip()
    EMAIL_ALLOWLIST = parse_email_allowlist(_email_allowlist_raw)

    # Push notifications to the mobile app, through Expo. Push is off when this is unset.
    EXPO_ACCESS_TOKEN = os.environ.get("EXPO_ACCESS_TOKEN")

    # URL building configuration for url_for() outside request context (CLI, scheduled jobs)
    # SERVER_NAME should include the scheme (http:// or https://) and domain
    # Examples: https://meutch.com or http://localhost:5000
    _server_name_raw = os.environ.get("SERVER_NAME", "")
    SERVER_NAME, PREFERRED_URL_SCHEME = parse_server_name(_server_name_raw)

    # Digest scheduler timezone (single app timezone for cadence boundaries)
    TZ = os.environ.get("TZ")
    DIGEST_TIMEZONE = os.environ.get("DIGEST_TIMEZONE", "UTC")

    # Environment-based configuration
    DEBUG = os.environ.get("FLASK_ENV") == "development"

    # Threshold for every logger in the app, not just app.logger -- see
    # configure_logging() in app/__init__.py. Overridable by environment variable so
    # that turning up the detail during an incident does not require a code deploy.
    LOG_LEVEL = parse_log_level_env(
        os.environ.get("LOG_LEVEL"), logging.DEBUG if DEBUG else logging.INFO
    )

    # Session and persistent-login cookie configuration
    _flask_env = os.environ.get("FLASK_ENV", "production").lower()
    _secure_cookie_default = _flask_env in ("production", "staging")
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SECURE = parse_bool_env(
        os.environ.get("SESSION_COOKIE_SECURE"), _secure_cookie_default
    )
    SESSION_COOKIE_SAMESITE = os.environ.get("SESSION_COOKIE_SAMESITE", "Lax")
    PERMANENT_SESSION_LIFETIME = timedelta(days=31)

    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SECURE = parse_bool_env(
        os.environ.get("REMEMBER_COOKIE_SECURE"), _secure_cookie_default
    )
    REMEMBER_COOKIE_SAMESITE = os.environ.get("REMEMBER_COOKIE_SAMESITE", "Lax")
    REMEMBER_COOKIE_DURATION = timedelta(days=30)
    REMEMBER_COOKIE_REFRESH_EACH_REQUEST = False

    # Ceiling on the size of any request body, enforced by Werkzeug as it reads the
    # stream rather than by trusting the Content-Length header. Gunicorn sets
    # wsgi.input_terminated, so without this a chunked request that declares no
    # Content-Length is handed an unbounded stream and can tie up a worker.
    # A backstop against runaway bodies, not a per-upload quota: it sits above
    # MAX_UPLOAD_FILE_SIZE_BYTES (app/utils/storage.py) so a single max-size photo
    # still fits, but below MAX_ITEM_IMAGE_COUNT files at that size, so a batch of
    # unusually large photos can be rejected here.
    MAX_CONTENT_LENGTH = parse_int_env(os.environ.get("MAX_CONTENT_LENGTH"), 128 * 1024 * 1024)

    # Number of reverse proxies in front of the app whose X-Forwarded-* headers can be
    # trusted. DigitalOcean's App Platform load balancer appends exactly one hop, so 1
    # is the right default there; set it to 2 if another proxy (Cloudflare, nginx) is
    # added in front. Setting it to 0 disables ProxyFix entirely and makes
    # request.remote_addr the direct peer, which is what a local server or the test
    # suite wants. Trusting more hops than actually exist lets a client spoof its own
    # IP address by sending its own X-Forwarded-For header.
    TRUSTED_PROXY_COUNT = parse_int_env(os.environ.get("TRUSTED_PROXY_COUNT"), 1)

    # Sign-up submissions that arrive sooner than this after the form was served are
    # turned away as automated. People take far longer to fill in the form; set to 0
    # to switch the check off.
    REGISTRATION_MIN_FILL_SECONDS = parse_int_env(
        os.environ.get("REGISTRATION_MIN_FILL_SECONDS"), 3
    )

    # Kill switch, so the activity log can be turned off without a code deploy.
    ACTIVITY_LOG_ENABLED = parse_bool_env(os.environ.get("ACTIVITY_LOG_ENABLED"), True)

    # How long an activity log entry is kept. Enforced by the prune job, not by this
    # setting; the admin Activity page warns when the oldest row is well past it.
    ACTIVITY_LOG_RETENTION_DAYS = parse_int_env(os.environ.get("ACTIVITY_LOG_RETENTION_DAYS"), 90)

    # Shown on the admin panel. On DigitalOcean, set on the web service component to
    # ${_self.COMMIT_HASH}.
    GIT_COMMIT_SHA = os.environ.get("GIT_COMMIT_SHA")

    # Let the mobile app open share links (app/main/views/app_links.py). The iOS value
    # is "<Apple team ID>.com.meutch.app"; the Android one is a comma-separated list of
    # signing certificate SHA-256 fingerprints. Neither is secret.
    IOS_APP_ID = os.environ.get("IOS_APP_ID", "").strip()
    ANDROID_CERT_FINGERPRINTS = [
        fingerprint.strip()
        for fingerprint in os.environ.get("ANDROID_CERT_FINGERPRINTS", "").split(",")
        if fingerprint.strip()
    ]

    API_V1_ENABLED = parse_bool_env(os.environ.get("API_V1_ENABLED"), True)
    API_V1_WRITE_ENABLED = parse_bool_env(os.environ.get("API_V1_WRITE_ENABLED"), True)
    API_V1_RATE_LIMITS_ENABLED = parse_bool_env(os.environ.get("API_V1_RATE_LIMITS_ENABLED"), True)

    # Tighter ceiling for API request bodies that are not file uploads (JSON,
    # form-encoded), which have no reason to approach the app-wide MAX_CONTENT_LENGTH.
    # Checked against the Content-Length header in the API blueprint's before_request,
    # so it rejects an oversized body early with a PAYLOAD_TOO_LARGE envelope; the
    # header-independent bound is MAX_CONTENT_LENGTH above. Upload endpoints are
    # exempt: they are bounded by MAX_UPLOAD_FILE_SIZE_BYTES in app/utils/storage.py,
    # which allows the high-resolution photos phones produce.
    API_V1_MAX_CONTENT_LENGTH = parse_int_env(
        os.environ.get("API_V1_MAX_CONTENT_LENGTH"), 1 * 1024 * 1024
    )

    RATELIMIT_ENABLED = parse_bool_env(os.environ.get("RATELIMIT_ENABLED"), True)
    RATELIMIT_HEADERS_ENABLED = True
    RATELIMIT_STORAGE_URI = os.environ.get("RATELIMIT_STORAGE_URI", "memory://")

    API_V1_AUTH_LOGIN_RATE_LIMIT = os.environ.get("API_V1_AUTH_LOGIN_RATE_LIMIT", "10 per minute")
    API_V1_AUTH_REGISTER_RATE_LIMIT = os.environ.get(
        "API_V1_AUTH_REGISTER_RATE_LIMIT", "5 per hour"
    )
    API_V1_AUTH_RECOVERY_RATE_LIMIT = os.environ.get(
        "API_V1_AUTH_RECOVERY_RATE_LIMIT", "5 per hour"
    )
    API_V1_AUTH_SESSION_RATE_LIMIT = os.environ.get(
        "API_V1_AUTH_SESSION_RATE_LIMIT", "60 per minute"
    )
    API_V1_WRITE_RATE_LIMIT = os.environ.get("API_V1_WRITE_RATE_LIMIT", "30 per minute")
    API_V1_IMAGE_WRITE_RATE_LIMIT = os.environ.get("API_V1_IMAGE_WRITE_RATE_LIMIT", "10 per minute")
    API_V1_READ_RATE_LIMIT = os.environ.get("API_V1_READ_RATE_LIMIT", "60 per minute")

    # Web sign-up form, counted per client address on every submission, so it also
    # slows anyone probing which email addresses already have accounts. A group
    # signing up together on shared Wi-Fi can hit this; raise it by environment
    # variable if that happens.
    AUTH_REGISTER_RATE_LIMIT = os.environ.get("AUTH_REGISTER_RATE_LIMIT", "10 per hour")

    # Web password reset and resend confirmation, counted per client address on every
    # submission. Both send an email to whatever address they are given, so without a
    # limit either one can be used to mail somebody repeatedly. Resend confirmation also
    # says whether an address has an account. Matches the API's recovery limit.
    AUTH_RECOVERY_RATE_LIMIT = os.environ.get("AUTH_RECOVERY_RATE_LIMIT", "5 per hour")

    JWT_SECRET_KEY = os.environ.get("JWT_SECRET_KEY") or SECRET_KEY
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(
        minutes=parse_int_env(os.environ.get("JWT_ACCESS_TOKEN_EXPIRES_MINUTES"), 15)
    )
    JWT_REFRESH_TOKEN_EXPIRES = timedelta(
        days=parse_int_env(os.environ.get("JWT_REFRESH_TOKEN_EXPIRES_DAYS"), 30)
    )
    JWT_TOKEN_LOCATION = ["headers"]
    JWT_HEADER_NAME = "Authorization"
    JWT_HEADER_TYPE = "Bearer"
    JWT_ERROR_MESSAGE_KEY = "message"

    # Impact estimates (item-appraiser). Keys are only needed by the scheduled
    # appraisal job, never by the web app or tests.
    IMPACT_APPRAISER_PROVIDER = os.environ.get("IMPACT_APPRAISER_PROVIDER", "claude")
    ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY")
    DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY")
    # None means the item-appraiser library's default model for the provider.
    IMPACT_APPRAISER_MODEL = os.environ.get("IMPACT_APPRAISER_MODEL")


class TestingConfig(Config):
    """Configuration for testing environment"""

    TESTING = True
    WTF_CSRF_ENABLED = False  # Disable CSRF for testing
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SECRET_KEY = "test-secret-key"
    EXPO_ACCESS_TOKEN = None
    STORAGE_BACKEND = "local"  # Tests always use local storage
    # Keep host and scheme in sync with TestConfig in conftest.py, which is what pytest uses.
    SERVER_NAME = "localhost:5000"
    PREFERRED_URL_SCHEME = "https"
    SESSION_COOKIE_SECURE = False
    REMEMBER_COOKIE_SECURE = False
    REGISTRATION_MIN_FILL_SECONDS = 0
    API_V1_RATE_LIMITS_ENABLED = True
    API_V1_AUTH_LOGIN_RATE_LIMIT = "1000 per minute"
    API_V1_AUTH_REGISTER_RATE_LIMIT = "1000 per minute"
    API_V1_AUTH_RECOVERY_RATE_LIMIT = "1000 per minute"
    API_V1_AUTH_SESSION_RATE_LIMIT = "1000 per minute"
    API_V1_WRITE_RATE_LIMIT = "1000 per minute"
    API_V1_IMAGE_WRITE_RATE_LIMIT = "1000 per minute"
    API_V1_READ_RATE_LIMIT = "1000 per minute"
    AUTH_REGISTER_RATE_LIMIT = "1000 per minute"
    AUTH_RECOVERY_RATE_LIMIT = "1000 per minute"


# Each gunicorn worker keeps its own connection pool, so the app can hold up to
# workers x (pool_size + max_overflow) connections at once.
DATABASE_POOL_OPTIONS = {
    "pool_size": parse_int_env(os.environ.get("DB_POOL_SIZE"), 3),
    "max_overflow": parse_int_env(os.environ.get("DB_MAX_OVERFLOW"), 2),
}


class StagingConfig(Config):
    """Configuration for staging environment"""

    # Staging runs on a copy of production, including members' devices, so push stays
    # off unless an allowlist limits who can be reached.
    if Config.EMAIL_ALLOWLIST is None:
        EXPO_ACCESS_TOKEN = None

    DEBUG = False
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL")
    SQLALCHEMY_ENGINE_OPTIONS = DATABASE_POOL_OPTIONS
    # LOG_LEVEL inherited from base Config: INFO, overridable by the LOG_LEVEL env var
    # SERVER_NAME and PREFERRED_URL_SCHEME inherited from base Config (parsed from SERVER_NAME env var)


class ProductionConfig(Config):
    """Configuration for production environment"""

    DEBUG = False
    # LOG_LEVEL inherited from base Config: INFO, overridable by the LOG_LEVEL env var

    # Production should always use specific environment variables
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL")
    SQLALCHEMY_ENGINE_OPTIONS = DATABASE_POOL_OPTIONS

    # SERVER_NAME and PREFERRED_URL_SCHEME inherited from base Config (parsed from SERVER_NAME env var)


# Configuration mapping
config = {
    "development": Config,
    "testing": TestingConfig,
    "staging": StagingConfig,
    "production": ProductionConfig,
    "default": Config,
}
