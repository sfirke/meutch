"""Push notification schemas for API v1."""

from marshmallow import fields, validate

from app.api.v1.schemas.base import ApiSchema
from app.models import PushDevice


class PushDeviceSchema(ApiSchema):
    """Write payload for the current session's device."""

    token = fields.String(
        required=True,
        validate=[
            validate.Length(max=255),
            validate.Regexp(
                r"^Expo(nent)?PushToken\[[^\[\]\s]+\]\Z", error="Not a valid Expo push token."
            ),
        ],
    )
    platform = fields.String(required=True, validate=validate.OneOf(PushDevice.PLATFORM_CHOICES))


class PushDeviceResponseSchema(ApiSchema):
    """Whether the current session's device gets push notifications."""

    registered = fields.Boolean(required=True)
