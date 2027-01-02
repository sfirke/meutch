"""Push notification registration for API v1."""

from uuid import UUID

from flask_jwt_extended import get_jwt, jwt_required

from app.api.v1 import bp
from app.api.v1.jwt_auth import current_user
from app.api.v1.operational import mutation_limit
from app.api.v1.parsing import load_request_data
from app.api.v1.schemas.push import PushDeviceResponseSchema, PushDeviceSchema
from app.services import push_service

PUSH_DEVICE_SCHEMA = PushDeviceSchema()
PUSH_DEVICE_RESPONSE_SCHEMA = PushDeviceResponseSchema()


@bp.put("/me/push-device")
@jwt_required()
@mutation_limit()
def register_push_device():
    """Send push notifications to this session's device until it signs out."""
    data = load_request_data(PUSH_DEVICE_SCHEMA)
    push_service.register_device(current_user, UUID(get_jwt()["family_id"]), **data)
    return PUSH_DEVICE_RESPONSE_SCHEMA.dump({"registered": True})


@bp.delete("/me/push-device")
@jwt_required()
@mutation_limit()
def unregister_push_device():
    """Stop push notifications to this session's device."""
    push_service.unregister_device(UUID(get_jwt()["family_id"]))
    return PUSH_DEVICE_RESPONSE_SCHEMA.dump({"registered": False})
