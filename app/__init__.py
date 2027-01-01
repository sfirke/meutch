import logging
import os
import sys
from datetime import UTC, datetime
from urllib.parse import urlsplit
from uuid import UUID

from flask import Flask, flash, redirect, render_template, request, url_for
from flask_jwt_extended import JWTManager
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_login import LoginManager
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy
from flask_wtf import CSRFProtect
from flask_wtf.csrf import CSRFError
from werkzeug.middleware.proxy_fix import ProxyFix

from app.context_processors import (
    inject_announcement,
    inject_distance_utils,
    inject_item_upload_limits,
    inject_share_fields,
    inject_static_url_for,
    inject_total_pending,
    inject_unread_messages_count,
)
from config import config

db = SQLAlchemy()
migrate = Migrate()
login_manager = LoginManager()
csrf = CSRFProtect()
jwt = JWTManager()
limiter = Limiter(key_func=get_remote_address, default_limits=[])


def create_app(config_class=None):
    app = Flask(__name__)

    # Auto-detect environment if no config provided
    if config_class is None:
        flask_env = os.environ.get("FLASK_ENV", "development")
        config_class = config.get(flask_env, config["default"])

    app.config.from_object(config_class)
    app.config["SERVER_STARTED_AT"] = datetime.now(UTC)

    # Trust the platform's reverse proxy so request.remote_addr is the client rather
    # than the load balancer. Everything that keys on the caller's address depends on
    # this: the rate limiter buckets by it, and without ProxyFix every request shares
    # one bucket. ProxyFix reads X-Forwarded-For from the right, skipping
    # TRUSTED_PROXY_COUNT hops, so values a client appends itself are ignored.
    trusted_proxy_count = app.config.get("TRUSTED_PROXY_COUNT", 0)
    if trusted_proxy_count:
        app.wsgi_app = ProxyFix(
            app.wsgi_app,
            x_for=trusted_proxy_count,
            x_proto=1,
            x_host=1,
        )

    # Validate storage configuration at startup
    if hasattr(config_class, "validate_storage_config"):
        config_instance = config_class()
        config_instance.validate_storage_config()

    # Initialize extensions
    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)
    jwt.init_app(app)
    limiter.init_app(app)

    from app.api.v1.jwt_auth import register_jwt_callbacks

    register_jwt_callbacks(jwt)

    configure_logging(app)

    # Set the login view for @login_required
    login_manager.login_view = "auth.login"
    login_manager.login_message = "Please log in to access this page."
    login_manager.login_message_category = "info"

    # Register blueprints
    from app.main import bp as main_bp

    app.register_blueprint(main_bp)

    from app.auth import bp as auth_bp

    app.register_blueprint(auth_bp, url_prefix="")

    from app.circles import bp as circles_bp

    app.register_blueprint(circles_bp, url_prefix="/circles")

    from app.admin import bp as admin_bp

    app.register_blueprint(admin_bp, url_prefix="/admin")

    from app.requests import bp as requests_bp

    app.register_blueprint(requests_bp, url_prefix="/requests")

    from app.share import bp as share_bp

    app.register_blueprint(share_bp, url_prefix="/share")

    from app.webhooks import bp as webhooks_bp

    app.register_blueprint(webhooks_bp, url_prefix="/webhooks")
    csrf.exempt(webhooks_bp)

    from app.api import v1_bp as api_v1_bp
    from app.api.v1.errors import build_http_error_response, is_api_request_path

    app.register_blueprint(api_v1_bp, url_prefix="/api/v1")
    csrf.exempt(api_v1_bp)

    # Register CLI commands
    try:
        from app.cli import api, check_loan_reminders, impact, seed, user

        app.cli.add_command(seed)
        app.cli.add_command(user)
        app.cli.add_command(api)
        app.cli.add_command(check_loan_reminders)
        app.cli.add_command(impact)
    except ImportError as e:
        print(f"Warning: Could not import CLI commands: {e}")

    @app.before_request
    def redirect_www_to_server_name():
        # Login cookies belong to a single hostname, so serving pages on both would give
        # people two separate logins.
        server_name = app.config["SERVER_NAME"]
        if (
            not server_name
            or request.host != f"www.{server_name}"
            or is_api_request_path(request.path)
            # Only www can clear a login cookie that was set on www.
            or request.endpoint == "auth.logout"
        ):
            return None

        is_page_visit = request.method in ("GET", "HEAD")
        if not is_page_visit and request.endpoint != "auth.login":
            return None

        url = urlsplit(request.url)._replace(
            scheme=app.config["PREFERRED_URL_SCHEME"], netloc=server_name
        )
        # A login sent to www reloads the login page on the main host, without the password.
        return redirect(url.geturl(), code=301 if is_page_visit else 303)

    # Define the user loader callback
    @login_manager.user_loader
    def load_user(user_id):
        from app.models import User

        try:
            uuid_obj = UUID(user_id, version=4)
        except ValueError:
            return None
        user = db.session.get(User, uuid_obj)
        # A deleted account ends every session it had.
        if user is None or user.is_deleted:
            return None
        return user

    # Register the context processor
    app.context_processor(inject_unread_messages_count)
    app.context_processor(inject_total_pending)
    app.context_processor(inject_distance_utils)
    app.context_processor(inject_static_url_for)
    app.context_processor(inject_item_upload_limits)
    app.context_processor(inject_share_fields)
    app.context_processor(inject_announcement)

    # Register custom Jinja filters
    from app.template_filters import register_filters

    register_filters(app)

    # Register error handlers
    @app.errorhandler(403)
    def forbidden(e):
        if is_api_request_path(request.path):
            return build_http_error_response(e)
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def page_not_found(e):
        if is_api_request_path(request.path):
            return build_http_error_response(e)
        return render_template("errors/404.html"), 404

    @app.errorhandler(405)
    def method_not_allowed(e):
        if is_api_request_path(request.path):
            return build_http_error_response(e)
        return e

    @app.errorhandler(413)
    def request_entity_too_large(e):
        # Raised by Werkzeug when a body exceeds MAX_CONTENT_LENGTH. The body was
        # never parsed, so there is no form state to re-render -- send the user to a
        # page that explains the limit instead.
        if is_api_request_path(request.path):
            return build_http_error_response(e)
        return render_template("errors/413.html"), 413

    @app.errorhandler(429)
    def too_many_requests(e):
        if is_api_request_path(request.path):
            return build_http_error_response(e)
        return render_template("errors/429.html"), 429

    @app.errorhandler(CSRFError)
    def handle_csrf_error(e):
        flash("Your session has expired. Please log in again to continue.", "warning")
        return redirect(url_for("auth.login"))

    # Optional auto-seed for development (disabled by default)
    with app.app_context():
        if app.config.get("FLASK_ENV") == "development" and os.environ.get(
            "AUTO_SEED_ON_STARTUP", ""
        ).lower() in ("1", "true", "yes", "on"):
            try:
                from app.models import User

                # First check if tables exist by trying a simple query
                try:
                    user_count = User.query.count()
                    if user_count == 0:
                        print("🌱 Development database is empty, auto-seeding...")
                        from app.utils.data_seeding import check_and_seed_if_empty

                        check_and_seed_if_empty()
                except Exception as table_error:
                    print(f"Note: Database tables not ready for auto-seeding: {table_error}")
                    print("💡 Run 'flask db upgrade' to create tables, then restart the app.")
            except Exception as e:
                print(f"Note: Could not check/seed database: {e}")

    return app


# Marks the handler this app installs on the root logger, so a second create_app()
# call in the same process (the test suite does this) replaces it instead of stacking
# another copy and emitting every record twice.
LOG_HANDLER_NAME = "meutch"

# Third-party libraries that are unreadable below WARNING -- botocore alone logs every
# request it signs. Now that the root logger has a handler, their records would reach
# it too, so pin them and keep the app's own lines visible.
NOISY_LIBRARY_LOGGERS = ("boto3", "botocore", "s3transfer", "urllib3", "PIL")


def configure_logging(app):
    """Send every logger in the process to one handler on stdout.

    The handler goes on the **root** logger, not on ``app.logger``. Modules across
    the app use ``logging.getLogger(__name__)``, and those loggers propagate to the
    root rather than to ``app.logger`` -- so with a handler only on ``app.logger``
    they reached nothing at all, falling through to Python's ``lastResort`` handler,
    which is fixed at WARNING and has no formatter. Every ``logger.info`` call
    outside a view was silently discarded, in production and in local development
    alike, and warnings printed bare with no timestamp.
    """
    level = app.config["LOG_LEVEL"]

    # Flask installs its own handler on app.logger. Remove it and let those records
    # propagate to the root handler like everyone else's, so they are formatted the
    # same way and are not emitted twice.
    del app.logger.handlers[:]
    app.logger.setLevel(level)

    root_logger = logging.getLogger()
    for existing in list(root_logger.handlers):
        if existing.name == LOG_HANDLER_NAME:
            root_logger.removeHandler(existing)

    # The threshold lives on the loggers, not the handler, so a single logger can be
    # turned up (say, botocore to DEBUG) without the handler dropping its records.
    handler = logging.StreamHandler(stream=sys.stdout)
    handler.name = LOG_HANDLER_NAME
    # %(name)s identifies module loggers by their dotted path. Every app.logger call
    # shares the one name "app", so %(module)s is what says which file those came from.
    handler.setFormatter(
        logging.Formatter("[%(asctime)s] %(levelname)s %(name)s [%(module)s]: %(message)s")
    )

    root_logger.addHandler(handler)
    root_logger.setLevel(level)

    for noisy_logger_name in NOISY_LIBRARY_LOGGERS:
        logging.getLogger(noisy_logger_name).setLevel(logging.WARNING)
