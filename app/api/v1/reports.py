"""Report endpoint for API v1."""

from flask import abort
from flask_jwt_extended import jwt_required

from app.api.v1 import bp
from app.api.v1.jwt_auth import current_user
from app.api.v1.operational import mutation_limit
from app.api.v1.parsing import load_request_data
from app.api.v1.schemas.reports import ReportResponseSchema, ReportWriteSchema
from app.services import report_service

REPORT_WRITE_SCHEMA = ReportWriteSchema()
REPORT_RESPONSE_SCHEMA = ReportResponseSchema()


@bp.post("/reports")
@jwt_required()
@mutation_limit("REPORT_RATE_LIMIT")
def create_report():
    """Report a post, message, circle or person to the admins."""
    data = load_request_data(REPORT_WRITE_SCHEMA)
    target = report_service.get_reportable_target(
        current_user, data["target_type"], data["target_id"], share_token=data["share_token"]
    )
    if target is None:
        abort(404)
    report = report_service.create_report(
        current_user, data["target_type"], target, data["reason"], data["details"]
    )
    return REPORT_RESPONSE_SCHEMA.dump({"report": report}), 201
