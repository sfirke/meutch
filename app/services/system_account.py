"""The account that speaks for Meutch when no member should be named as the sender."""

import secrets
from uuid import UUID

from sqlalchemy.dialects.postgresql import insert
from werkzeug.security import generate_password_hash

from app import db
from app.models import User
from app.services import message_service
from app.utils.messaging_queries import get_or_create_conversation

SYSTEM_USER_ID = UUID("6d657574-6368-4000-8000-000000000001")
# .invalid is reserved, so nobody can own this address.
SYSTEM_USER_EMAIL = "system@meutch.invalid"


def get_system_user():
    """Return the system account, creating it the first time it is needed."""
    user = db.session.get(User, SYSTEM_USER_ID)
    if user is not None:
        return user

    db.session.execute(
        insert(User)
        .values(
            id=SYSTEM_USER_ID,
            email=SYSTEM_USER_EMAIL,
            password_hash=generate_password_hash(secrets.token_urlsafe(32)),
            first_name="Meutch",
            last_name="Team",
            is_system=True,
            digest_frequency=User.DIGEST_FREQUENCY_NONE,
        )
        .on_conflict_do_nothing(index_elements=[User.id])
    )
    return db.session.get(User, SYSTEM_USER_ID)


def open_system_conversation(recipient_id, context_type, context_id):
    """Find or create the recipient's thread with the system account.

    This commits, so call it before making changes that must be saved with the message.
    """
    return get_or_create_conversation(context_type, context_id, get_system_user().id, recipient_id)


def send_system_message(conversation, recipient_id, body, *, notify=True):
    return message_service.create_message(
        SYSTEM_USER_ID,
        recipient_id,
        body,
        conversation_id=conversation.id,
        notify=notify,
    )
