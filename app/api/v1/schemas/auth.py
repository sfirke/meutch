"""Authentication API schemas."""

from marshmallow import ValidationError, fields, validate, validates_schema

from app.api.v1.schemas.base import (
    ApiBoolean,
    ApiDateTime,
    ApiSchema,
    validate_location_method_fields,
)
from app.api.v1.schemas.users import UserIdentitySchema
from app.models import User
from app.services.auth_service import (
    AGE_CONFIRM_REQUIRED_MESSAGE,
    PASSWORD_MAX_LENGTH,
    PASSWORD_MIN_LENGTH,
)
from app.utils.name_plausibility import IMPLAUSIBLE_NAME_MESSAGE, implausible_name_reason


def validate_plausible_name(value):
    """Turn away the machine-generated names that spam sign-ups use."""
    if implausible_name_reason(value):
        raise ValidationError(IMPLAUSIBLE_NAME_MESSAGE)


class LoginRequestSchema(ApiSchema):
    """Credential payload for API login."""

    email = fields.Email(required=True, validate=validate.Length(max=120))
    # Login deliberately does not enforce the minimum: accounts created before the
    # minimum was raised must still be able to authenticate. The maximum only bounds
    # how much work an unauthenticated caller can force the password hasher to do.
    password = fields.String(
        required=True, validate=validate.Length(min=1, max=PASSWORD_MAX_LENGTH)
    )


class RegisterRequestSchema(ApiSchema):
    """Registration payload for API account creation."""

    email = fields.Email(required=True, validate=validate.Length(max=120))
    first_name = fields.String(
        required=True, validate=[validate.Length(max=50), validate_plausible_name]
    )
    last_name = fields.String(
        required=True, validate=[validate.Length(max=50), validate_plausible_name]
    )
    password = fields.String(
        required=True,
        validate=validate.Length(min=PASSWORD_MIN_LENGTH, max=PASSWORD_MAX_LENGTH),
    )
    digest_frequency = fields.String(
        load_default=User.DIGEST_FREQUENCY_WEEKLY,
        validate=validate.OneOf(User.DIGEST_FREQUENCY_CHOICES),
    )
    location_method = fields.String(
        required=True,
        validate=validate.OneOf(["address", "coordinates", "skip"]),
    )
    street = fields.String(load_default=None, allow_none=True, validate=validate.Length(max=200))
    city = fields.String(load_default=None, allow_none=True, validate=validate.Length(max=100))
    state = fields.String(load_default=None, allow_none=True, validate=validate.Length(max=100))
    zip_code = fields.String(load_default=None, allow_none=True, validate=validate.Length(max=20))
    country = fields.String(load_default="USA", allow_none=True, validate=validate.Length(max=100))
    latitude = fields.Float(
        load_default=None,
        allow_none=True,
        validate=validate.Range(min=-90, max=90),
    )
    longitude = fields.Float(
        load_default=None,
        allow_none=True,
        validate=validate.Range(min=-180, max=180),
    )

    # Mirrors the web sign-up checkbox: clients must send an explicit true. Missing,
    # null and false all fail on this field with the web form's wording.
    age_confirm = ApiBoolean(
        required=True,
        validate=validate.Equal(True, error=AGE_CONFIRM_REQUIRED_MESSAGE),
        error_messages={
            "required": AGE_CONFIRM_REQUIRED_MESSAGE,
            "null": AGE_CONFIRM_REQUIRED_MESSAGE,
        },
    )

    @validates_schema
    def validate_location_fields(self, data, **kwargs):
        validate_location_method_fields(data)


class EmailRequestSchema(ApiSchema):
    """Single-email payload for confirmation and reset workflows."""

    email = fields.Email(required=True, validate=validate.Length(max=120))


class ResetPasswordRequestSchema(ApiSchema):
    """Password reset payload for API clients."""

    token = fields.String(required=True, validate=validate.Length(min=1, max=128))
    password = fields.String(
        required=True,
        validate=validate.Length(min=PASSWORD_MIN_LENGTH, max=PASSWORD_MAX_LENGTH),
    )


class MessageResponseSchema(ApiSchema):
    """Simple message payload for non-resource auth responses."""

    message = fields.String(required=True)


class CurrentUserResponseSchema(ApiSchema):
    """Current-user wrapper for authenticated identity endpoints."""

    user = fields.Nested(UserIdentitySchema(), required=True)


class RegistrationResponseSchema(ApiSchema):
    """Registration result returned to API clients."""

    user = fields.Nested(UserIdentitySchema(), required=True)
    email_confirmation_sent = fields.Boolean(required=True)
    location_method = fields.String(required=True)
    geocoding_failed = fields.Boolean(required=True)


class TokenBundleSchema(ApiSchema):
    """Access and refresh tokens for a single API session."""

    access_token = fields.String(required=True)
    refresh_token = fields.String(required=True)
    token_type = fields.Constant("Bearer")
    access_token_expires_at = ApiDateTime(required=True)
    refresh_token_expires_at = ApiDateTime(required=True)
    user = fields.Nested(UserIdentitySchema(), required=True)
