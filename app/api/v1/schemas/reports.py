"""Report schemas for API v1."""

from marshmallow import fields, validate

from app.api.v1.schemas.base import ApiDateTime, ApiSchema
from app.models import Report


class ReportWriteSchema(ApiSchema):
    """Write payload for reporting a post, message, circle or person."""

    target_type = fields.String(required=True, validate=validate.OneOf(Report.TARGET_TYPES))
    target_id = fields.UUID(required=True)
    reason = fields.String(required=True, validate=validate.OneOf(list(Report.REASONS)))
    details = fields.String(load_default=None, allow_none=True, validate=validate.Length(max=2000))
    share_token = fields.String(load_default=None, allow_none=True)


class ReportSchema(ApiSchema):
    """What the reporter gets back; the copied content stays with admins."""

    id = fields.UUID(required=True)
    target_type = fields.String(required=True)
    target_id = fields.UUID(required=True)
    reason = fields.String(required=True)
    status = fields.String(required=True)
    created_at = ApiDateTime(required=True)


class ReportResponseSchema(ApiSchema):
    """Wrapper for report responses."""

    report = fields.Nested(ReportSchema(), required=True)
