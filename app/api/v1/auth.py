"""Authentication endpoints for the versioned API surface."""

from flask_jwt_extended import get_jwt, jwt_required
from marshmallow import ValidationError

from app.api.v1 import bp
from app.api.v1.errors import build_error_response
from app.api.v1.jwt_auth import current_user
from app.api.v1.operational import auth_limit, read_limit, session_limit
from app.api.v1.parsing import load_request_data
from app.api.v1.schemas.auth import (
    CurrentUserResponseSchema,
    EmailRequestSchema,
    LoginRequestSchema,
    MessageResponseSchema,
    RegisterRequestSchema,
    RegistrationResponseSchema,
    ResetPasswordRequestSchema,
    TokenBundleSchema,
)
from app.services import api_token_service, auth_service
from app.utils import activity_events
from app.utils.activity_log import log_event
from app.utils.name_plausibility import IMPLAUSIBLE_NAME_MESSAGE, implausible_name_reason

LOGIN_REQUEST_SCHEMA = LoginRequestSchema()
REGISTER_REQUEST_SCHEMA = RegisterRequestSchema()
EMAIL_REQUEST_SCHEMA = EmailRequestSchema()
RESET_PASSWORD_REQUEST_SCHEMA = ResetPasswordRequestSchema()

TOKEN_BUNDLE_SCHEMA = TokenBundleSchema()
MESSAGE_RESPONSE_SCHEMA = MessageResponseSchema()
CURRENT_USER_RESPONSE_SCHEMA = CurrentUserResponseSchema()
REGISTRATION_RESPONSE_SCHEMA = RegistrationResponseSchema()


@bp.post("/auth/login")
@auth_limit("API_V1_AUTH_LOGIN_RATE_LIMIT")
def login():
    """Authenticate credentials and return an access/refresh token pair."""
    data = load_request_data(LOGIN_REQUEST_SCHEMA)
    token_bundle = api_token_service.issue_login_tokens(data["email"], data["password"])
    return TOKEN_BUNDLE_SCHEMA.dump(token_bundle)


@bp.post("/auth/refresh")
@jwt_required(refresh=True)
@session_limit()
def refresh():
    """Rotate a refresh token and return a new token pair."""
    token_bundle = api_token_service.rotate_refresh_token(current_user, get_jwt())
    return TOKEN_BUNDLE_SCHEMA.dump(token_bundle)


@bp.post("/auth/logout")
@jwt_required(verify_type=False)
@session_limit()
def logout():
    """Revoke the current JWT session."""
    # Read the identity before the token is revoked, for the same reason the web route
    # does: afterwards there is nothing left to resolve the actor from.
    signed_out_user_id = current_user.id if current_user else None
    api_token_service.revoke_token_family(get_jwt())
    log_event(
        activity_events.AUTH_LOGOUT,
        actor=signed_out_user_id,
        subject=signed_out_user_id,
    )
    return MESSAGE_RESPONSE_SCHEMA.dump({"message": "You have been logged out."})


@bp.get("/auth/me")
@jwt_required()
@read_limit()
def me():
    """Return the identity of the authenticated API user."""
    return CURRENT_USER_RESPONSE_SCHEMA.dump({"user": current_user})


@bp.post("/auth/register")
@auth_limit("API_V1_AUTH_REGISTER_RATE_LIMIT")
def register():
    """Create a new account while preserving the existing email-confirmation flow."""
    try:
        registration_data = load_request_data(REGISTER_REQUEST_SCHEMA)
    except ValidationError as error:
        _log_implausible_name_registration(error)
        raise
    # The schema has already required an explicit true; account creation has no use for it.
    registration_data.pop("age_confirm")
    registration_result = api_token_service.register_api_user(**registration_data)
    return (
        REGISTRATION_RESPONSE_SCHEMA.dump(
            {
                "user": registration_result.user,
                "email_confirmation_sent": registration_result.email_sent,
                "location_method": registration_result.location_method,
                "geocoding_failed": registration_result.geocoding_failed,
            }
        ),
        201,
    )


def _log_implausible_name_registration(error):
    for field_name in ("first_name", "last_name"):
        if IMPLAUSIBLE_NAME_MESSAGE in error.messages.get(field_name, []):
            # error.data is the raw body; normalize it as the schema did so the
            # values are the ones the validator saw, not a one-item list.
            attempted = REGISTER_REQUEST_SCHEMA.normalize_multidict(error.data)
            log_event(
                activity_events.AUTH_REGISTER_BLOCKED,
                actor=None,
                context={
                    "reason": "implausible_name",
                    "name_check": implausible_name_reason(attempted[field_name]),
                    "attempted_email": attempted.get("email"),
                    "attempted_first_name": attempted.get("first_name"),
                    "attempted_last_name": attempted.get("last_name"),
                },
            )
            return


@bp.post("/auth/resend-confirmation")
@auth_limit("API_V1_AUTH_RECOVERY_RATE_LIMIT")
def resend_confirmation():
    """Re-trigger the existing confirmation-email workflow."""
    data = load_request_data(EMAIL_REQUEST_SCHEMA)
    resend_result = auth_service.resend_confirmation_email_for_user(data["email"])

    if resend_result.status == auth_service.RESEND_CONFIRMATION_STATUS_SEND_FAILED:
        return build_error_response(
            "EMAIL_SEND_FAILED",
            "Unable to send a confirmation email right now.",
            status_code=503,
        )

    return MESSAGE_RESPONSE_SCHEMA.dump(
        {
            "message": (
                "If the account exists and still needs confirmation, a new confirmation email "
                "has been sent."
            )
        }
    )


@bp.post("/auth/forgot-password")
@auth_limit("API_V1_AUTH_RECOVERY_RATE_LIMIT")
def forgot_password():
    """Start the existing password-reset email workflow."""
    data = load_request_data(EMAIL_REQUEST_SCHEMA)
    reset_request = auth_service.request_password_reset(data["email"])

    if reset_request.status == auth_service.PASSWORD_RESET_REQUEST_STATUS_SEND_FAILED:
        return build_error_response(
            "EMAIL_SEND_FAILED",
            "Unable to send password reset instructions right now.",
            status_code=503,
        )

    return MESSAGE_RESPONSE_SCHEMA.dump(
        {
            "message": (
                "If an account with that email exists, password reset instructions have been sent."
            )
        }
    )


@bp.post("/auth/reset-password")
@auth_limit("API_V1_AUTH_RECOVERY_RATE_LIMIT")
def reset_password():
    """Reset a password using the existing web-token flow."""
    data = load_request_data(RESET_PASSWORD_REQUEST_SCHEMA)
    token_status = auth_service.get_password_reset_token_status(data["token"])

    if token_status.status == auth_service.PASSWORD_RESET_TOKEN_STATUS_INVALID:
        return build_error_response(
            "INVALID_RESET_TOKEN",
            "Invalid or expired reset token.",
            status_code=400,
        )

    if token_status.status == auth_service.PASSWORD_RESET_TOKEN_STATUS_EXPIRED:
        return build_error_response(
            "EXPIRED_RESET_TOKEN",
            "Reset token has expired.",
            status_code=400,
        )

    reset_result = auth_service.reset_password(data["token"], data["password"])
    if reset_result.status == auth_service.PASSWORD_RESET_STATUS_SUCCESS:
        return MESSAGE_RESPONSE_SCHEMA.dump(
            {"message": "Your password has been reset successfully."}
        )

    return build_error_response(
        "INVALID_RESET_TOKEN",
        "Invalid or expired reset token.",
        status_code=400,
    )
