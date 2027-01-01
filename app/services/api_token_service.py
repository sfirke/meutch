"""JWT session management for API authentication."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from flask_jwt_extended import create_access_token, create_refresh_token, decode_token

from app import db
from app.models import ApiTokenBlocklist, ApiTokenFamily, User
from app.services import auth_service
from app.services.exceptions import AuthenticationError, AuthorizationError, ConflictError
from app.utils import activity_events
from app.utils.activity_log import log_event

TOKEN_TYPE_ACCESS = "access"
TOKEN_TYPE_REFRESH = "refresh"

REVOKE_REASON_LOGOUT = "logout"
REVOKE_REASON_ACCOUNT_DELETED = "account_deleted"
REVOKE_REASON_PASSWORD_RESET = "password_reset"
REVOKE_REASON_ROTATED = "refresh_rotated"
REVOKE_REASON_REUSED = "refresh_reused"


@dataclass
class TokenBundle:
    """Issued API tokens for a single authenticated session."""

    user: User
    access_token: str
    refresh_token: str
    access_token_expires_at: datetime
    refresh_token_expires_at: datetime


def _timestamp_to_utc(timestamp):
    return datetime.fromtimestamp(timestamp, tz=UTC)


def _parse_family_id(token_payload):
    family_id = token_payload.get("family_id")
    if not family_id:
        return None

    try:
        return UUID(family_id)
    except ValueError:
        return None


def _get_token_family(token_payload):
    family_id = _parse_family_id(token_payload)
    if family_id is None:
        return None

    return db.session.get(ApiTokenFamily, family_id)


def _get_user_id(token_payload):
    try:
        return UUID(token_payload["sub"])
    except (KeyError, ValueError) as exc:
        raise AuthenticationError("The supplied token is invalid.") from exc


def _add_blocklist_entry(token_payload, *, reason):
    existing_entry = ApiTokenBlocklist.query.filter_by(jti=token_payload["jti"]).first()
    if existing_entry is not None:
        return existing_entry

    family_id = _parse_family_id(token_payload)
    blocked_token = ApiTokenBlocklist(
        jti=token_payload["jti"],
        user_id=_get_user_id(token_payload),
        family_id=family_id,
        token_type=token_payload["type"],
        expires_at=_timestamp_to_utc(token_payload["exp"]),
        reason=reason,
    )
    db.session.add(blocked_token)
    return blocked_token


def _build_tokens_for_family(user, family_id):
    claims = {"family_id": str(family_id)}
    access_token = create_access_token(identity=str(user.id), additional_claims=claims)
    refresh_token = create_refresh_token(identity=str(user.id), additional_claims=claims)
    access_token_payload = decode_token(access_token)
    refresh_token_payload = decode_token(refresh_token)
    return access_token, refresh_token, access_token_payload, refresh_token_payload


def issue_token_bundle(user):
    """Create a new JWT session for a confirmed user."""
    family_id = uuid.uuid4()
    access_token, refresh_token, access_payload, refresh_payload = _build_tokens_for_family(
        user, family_id
    )

    token_family = ApiTokenFamily(
        id=family_id,
        user_id=user.id,
        current_refresh_jti=refresh_payload["jti"],
        current_refresh_expires_at=_timestamp_to_utc(refresh_payload["exp"]),
    )
    db.session.add(token_family)
    db.session.commit()

    return TokenBundle(
        user=user,
        access_token=access_token,
        refresh_token=refresh_token,
        access_token_expires_at=_timestamp_to_utc(access_payload["exp"]),
        refresh_token_expires_at=_timestamp_to_utc(refresh_payload["exp"]),
    )


def issue_login_tokens(email, password):
    """Authenticate API credentials and start a JWT session."""
    authentication_result = auth_service.authenticate_user(email, password)

    if authentication_result.status == auth_service.LOGIN_STATUS_INVALID_CREDENTIALS:
        raise AuthenticationError("Invalid email or password.")

    if authentication_result.status == auth_service.LOGIN_STATUS_LOCKED:
        minutes = authentication_result.retry_after_minutes
        raise AuthenticationError(
            "Your account is temporarily locked due to too many failed login attempts. "
            f"Please try again in about {minutes} minute{'s' if minutes != 1 else ''}.",
            details={"retry_after_minutes": minutes},
        )

    if authentication_result.status == auth_service.LOGIN_STATUS_UNCONFIRMED:
        raise AuthorizationError("Please confirm your email address before logging in.")

    return issue_token_bundle(authentication_result.user)


def rotate_refresh_token(user, refresh_token_payload):
    """Rotate a refresh token and issue a fresh access/refresh pair."""
    token_family = _get_token_family(refresh_token_payload)
    if user.is_deleted or token_family is None or token_family.revoked_at is not None:
        raise AuthenticationError("The supplied token is invalid.")

    _add_blocklist_entry(refresh_token_payload, reason=REVOKE_REASON_ROTATED)
    access_token, refresh_token, access_payload, new_refresh_payload = _build_tokens_for_family(
        user, token_family.id
    )
    token_family.current_refresh_jti = new_refresh_payload["jti"]
    token_family.current_refresh_expires_at = _timestamp_to_utc(new_refresh_payload["exp"])
    db.session.commit()

    return TokenBundle(
        user=user,
        access_token=access_token,
        refresh_token=refresh_token,
        access_token_expires_at=_timestamp_to_utc(access_payload["exp"]),
        refresh_token_expires_at=_timestamp_to_utc(new_refresh_payload["exp"]),
    )


def revoke_token_family(token_payload, *, reason=REVOKE_REASON_LOGOUT):
    """Revoke the current token and its session family."""
    token_family = _get_token_family(token_payload)
    if token_family is not None:
        token_family.revoke(reason)

    _add_blocklist_entry(token_payload, reason=reason)
    db.session.commit()


def revoke_all_token_families(user, *, reason):
    """Revoke every live API session a user has. The caller commits."""
    for token_family in ApiTokenFamily.query.filter_by(user_id=user.id, revoked_at=None):
        token_family.revoke(reason)


def _revoke_family_for_reuse(token_family, *, reason):
    """Kill a live family whose superseded refresh token was presented, and log it.

    A family that is already revoked (logout, account deletion, an earlier reuse)
    is left alone and nothing is logged: a stale token after that point is a client
    retrying, not evidence that a token was stolen. The actor is passed explicitly
    because this runs inside the JWT blocklist callback, before flask_jwt_extended
    has an authenticated user to resolve.
    """
    if token_family.revoked_at is not None:
        return

    token_family.revoke(REVOKE_REASON_REUSED)
    db.session.commit()
    log_event(
        activity_events.AUTH_TOKEN_REUSE_DETECTED,
        actor=token_family.user_id,
        subject=token_family.user_id,
        context={"reason": reason},
    )


def is_token_revoked(token_payload):
    """Return True when a JWT should no longer be honored."""
    blocked_token = ApiTokenBlocklist.query.filter_by(jti=token_payload["jti"]).first()
    token_family = _get_token_family(token_payload)

    if blocked_token is not None:
        if token_payload["type"] == TOKEN_TYPE_REFRESH and token_family is not None:
            _revoke_family_for_reuse(token_family, reason=blocked_token.reason)
        return True

    if token_family is None:
        return True

    if token_family.revoked_at is not None:
        return True

    if (
        token_payload["type"] == TOKEN_TYPE_REFRESH
        and token_payload["jti"] != token_family.current_refresh_jti
    ):
        _revoke_family_for_reuse(token_family, reason="superseded")
        return True

    return False


def register_api_user(**user_data):
    """Register a new API user while preserving web-auth workflow behavior."""
    existing = auth_service.check_existing_email(user_data["email"])
    if existing.exists:
        if existing.is_confirmed:
            raise ConflictError(
                "An account with this email is already registered. "
                "Use the forgot-password flow to regain access.",
                details={"email_status": "confirmed"},
            )
        else:
            raise ConflictError(
                "An account with this email exists but hasn't been confirmed. "
                "Check your email or request a new confirmation.",
                details={"email_status": "unconfirmed"},
            )

    return auth_service.register_user(**user_data)
