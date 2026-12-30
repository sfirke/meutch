import logging
import random
from datetime import UTC, datetime
from uuid import UUID

from app import db
from app.models import Conversation, GiveawayInterest, Message, User
from app.services import impact_service, message_service
from app.services.exceptions import (
    AuthorizationError,
    ConflictError,
    InvalidActionError,
)
from app.utils.messaging_queries import find_context_conversation, get_or_create_conversation

logger = logging.getLogger(__name__)

NOT_A_CANDIDATE_MESSAGE = "You can only select someone who has asked about this giveaway."


def get_giveaway_interest_messaging_info(item_id, owner_id):
    """Return interests and per-user conversation metadata for an item's giveaway pool.

    Returns a (interests, messaging_info) tuple:
        interests: list[GiveawayInterest] — active and selected interests
        messaging_info: dict keyed by user_id (UUID) with:
            conversation_message_id: UUID or None
            unread_count: int
            message_count: int
            has_conversation: bool
            latest_message: Message or None

    Uses a single batched Message query so callers never need N+1 per-user queries.
    """
    from sqlalchemy import and_, or_

    interests = (
        GiveawayInterest.query.filter(
            GiveawayInterest.item_id == item_id,
            GiveawayInterest.status.in_(["active", "selected"]),
        )
        .order_by(GiveawayInterest.created_at)
        .all()
    )

    interest_user_ids = {interest.user_id for interest in interests}
    if not interest_user_ids:
        return interests, {}

    # Find conversations for this item between owner and interested users
    all_messages = (
        Message.query.join(Conversation)
        .filter(
            Conversation.context_type == "item",
            Conversation.context_id == item_id,
            or_(
                and_(
                    Message.sender_id == owner_id,
                    Message.recipient_id.in_(interest_user_ids),
                ),
                and_(
                    Message.sender_id.in_(interest_user_ids),
                    Message.recipient_id == owner_id,
                ),
            ),
        )
        .order_by(Message.timestamp)
        .all()
    )

    messages_by_user = {}
    for message in all_messages:
        counterpart_id = (
            message.recipient_id if message.sender_id == owner_id else message.sender_id
        )
        messages_by_user.setdefault(counterpart_id, []).append(message)

    messaging_info = {}
    for interest in interests:
        conversation_messages = messages_by_user.get(interest.user_id, [])
        latest_message = conversation_messages[-1] if conversation_messages else None
        messaging_info[interest.user_id] = {
            "conversation_message_id": latest_message.id if latest_message else None,
            "unread_count": sum(
                1
                for message in conversation_messages
                if message.recipient_id == owner_id and not message.is_read
            ),
            "message_count": len(conversation_messages),
            "has_conversation": len(conversation_messages) > 0,
            "latest_message": latest_message,
        }

    return interests, messaging_info


def get_giveaway_interest_state(item, user_id):
    """Return the authenticated user's giveaway-interest context for one item.

    Returns a dict with:
        viewer_interest_status: None, "active", or "selected"
        interested_count: int (owner only) or None
    """
    viewer_interest_status = None
    interested_count = None

    if not item.is_giveaway:
        return {
            "viewer_interest_status": viewer_interest_status,
            "interested_count": interested_count,
        }

    viewer_interest = GiveawayInterest.query.filter_by(
        item_id=item.id,
        user_id=user_id,
    ).first()
    if viewer_interest:
        viewer_interest_status = viewer_interest.status

    if item.owner_id == user_id:
        interested_count = GiveawayInterest.query.filter_by(
            item_id=item.id,
            status="active",
        ).count()

    return {
        "viewer_interest_status": viewer_interest_status,
        "interested_count": interested_count,
    }


def _finalize_recipient_selection(item, selected_interest, sender_id):
    item.claim_status = "pending_pickup"
    item.claimed_by_id = selected_interest.user_id
    item.claimed_at = None
    item.available = False
    selected_interest.status = "selected"

    conversation = get_or_create_conversation("item", item.id, sender_id, selected_interest.user_id)
    message_service.create_message(
        sender_id,
        selected_interest.user_id,
        (
            f"Good news! You've been selected for the giveaway '{item.name}'! "
            "Please coordinate pickup with the owner."
        ),
        conversation_id=conversation.id,
    )
    return selected_interest


def express_interest(item, user_id, message_text, send_notification=True):
    """Record a user's interest in claiming a giveaway item.

    Args:
        item: The giveaway Item.
        user_id: UUID of the interested user.
        message_text: Optional message from the user.
        send_notification: If True (default), auto-sends a notification message
            to the owner. Set to False when the caller has already sent a message
            (e.g. from the item detail message form) to avoid duplicates.

    Returns:
        The GiveawayInterest record (new or existing).

    Raises:
        InvalidActionError: If the item is not a giveaway.
        ConflictError: If the item is no longer available or the user is the owner.
    """
    if not item.is_giveaway:
        raise InvalidActionError("This item is not a giveaway.")

    if item.claim_status not in [None, "unclaimed"]:
        raise ConflictError("This giveaway is no longer available.")

    if item.owner_id == user_id:
        raise ConflictError("You cannot express interest in your own giveaway.")

    cleaned_message = message_text.strip() if message_text else None

    existing = GiveawayInterest.query.filter_by(item_id=item.id, user_id=user_id).first()
    if existing:
        # Already expressed interest — update message if provided.
        # Never downgrade a "selected" status; that would undo the owner's choice.
        if cleaned_message:
            existing.message = cleaned_message
        db.session.commit()
        return existing

    interest = GiveawayInterest(
        item_id=item.id,
        user_id=user_id,
        message=cleaned_message,
        status="active",
    )
    db.session.add(interest)

    if send_notification:
        notification_body = cleaned_message or f"Hi! I'm interested in your giveaway '{item.name}'."
        conversation = get_or_create_conversation("item", item.id, user_id, item.owner_id)
        message_service.create_message(
            user_id,
            item.owner_id,
            notification_body,
            conversation_id=conversation.id,
        )

    db.session.commit()
    return interest


def _manual_selection_interest(item, owner_id, selected_user_id):
    """Return the interest record for a recipient the owner picked by hand.

    Only someone who has asked about the giveaway can be picked: they have an
    active interest, or already share a conversation about it with the owner.
    Every other id gets the same error, whether or not it belongs to a member.
    """
    try:
        user_id = (
            selected_user_id
            if isinstance(selected_user_id, UUID)
            else UUID(str(selected_user_id).strip())
        )
    except ValueError:
        raise InvalidActionError(NOT_A_CANDIDATE_MESSAGE) from None

    candidate = db.session.get(User, user_id)
    if candidate is None or candidate.is_deleted or candidate.id == owner_id:
        raise InvalidActionError(NOT_A_CANDIDATE_MESSAGE)

    selected_interest = GiveawayInterest.query.filter_by(
        item_id=item.id,
        user_id=user_id,
        status="active",
    ).first()
    if selected_interest:
        return selected_interest

    if find_context_conversation("item", item.id, owner_id, user_id) is None:
        raise InvalidActionError(NOT_A_CANDIDATE_MESSAGE)

    # Conversations that predate automatic interest records have no interest
    # row, so create one for the person the owner is already talking to.
    return express_interest(item, user_id, None, send_notification=False)


def select_recipient(item, owner_id, selection_method, selected_user_id=None):
    if item.owner_id != owner_id:
        raise AuthorizationError("You do not have permission to manage this giveaway.")

    if not item.is_giveaway:
        raise InvalidActionError("This item is not a giveaway.")

    # change_recipient handles this case, and puts the first person back in line.
    if item.claim_status == "pending_pickup":
        raise ConflictError("Someone has already been chosen for this giveaway.")

    if item.claim_status not in [None, "unclaimed"]:
        raise ConflictError("This giveaway has already been claimed.")

    active_interests = (
        GiveawayInterest.query.filter_by(item_id=item.id, status="active")
        .order_by(GiveawayInterest.created_at)
        .all()
    )

    # These empty-interest checks are vestigial in practice —
    # express_interest() is now called automatically when someone messages
    # about a giveaway (see message_service.py). Every new conversation has
    # an active GiveawayInterest record by the time the owner selects.
    # TODO: Remove these guards once there are no legacy items (same
    #       timeline as messaging.py's giveaway_selection_direct removal;
    #       see TODO in app/main/views/messaging.py).
    if selection_method == "first":
        if not active_interests:
            raise ConflictError("No interested users found.")
        selected_interest = active_interests[0]
    elif selection_method == "random":
        if not active_interests:
            raise ConflictError("No interested users found.")
        selected_interest = random.choice(active_interests)
    elif selection_method == "manual":
        if not selected_user_id:
            raise InvalidActionError("A user must be specified for manual selection.")
        selected_interest = _manual_selection_interest(item, owner_id, selected_user_id)
    else:
        raise InvalidActionError("Invalid selection. Please try again.")

    if not selected_interest:
        raise InvalidActionError("Invalid selection. Please try again.")

    return _finalize_recipient_selection(item, selected_interest, owner_id)


def change_recipient(item, owner_id, selection_method, selected_user_id=None):
    if item.owner_id != owner_id:
        raise AuthorizationError("You do not have permission to manage this giveaway.")

    if not item.is_giveaway:
        raise InvalidActionError("This item is not a giveaway.")

    if item.claim_status != "pending_pickup":
        raise ConflictError("This giveaway is not pending pickup.")

    previous_claimed_by_id = item.claimed_by_id
    active_interests = (
        GiveawayInterest.query.filter(
            GiveawayInterest.item_id == item.id,
            GiveawayInterest.status == "active",
            GiveawayInterest.user_id != previous_claimed_by_id,
        )
        .order_by(GiveawayInterest.created_at)
        .all()
    )
    if not active_interests:
        raise ConflictError("No other interested users available to select.")

    if selection_method == "next":
        selected_interest = active_interests[0]
    elif selection_method == "random":
        selected_interest = random.choice(active_interests)
    elif selection_method == "manual":
        if str(selected_user_id) == str(previous_claimed_by_id):
            raise ConflictError("That recipient is currently selected.")
        selected_interest = GiveawayInterest.query.filter(
            GiveawayInterest.item_id == item.id,
            GiveawayInterest.user_id == selected_user_id,
            GiveawayInterest.status == "active",
            GiveawayInterest.user_id != previous_claimed_by_id,
        ).first()
    else:
        raise InvalidActionError("Invalid selection. Please try again.")

    if not selected_interest:
        raise InvalidActionError("Invalid selection. Please try again.")

    # Finalize the new selection first (commits via create_message internally)
    _finalize_recipient_selection(item, selected_interest, owner_id)

    # Then revert the previous recipient's state and notify them
    if previous_claimed_by_id:
        previous_interest = GiveawayInterest.query.filter_by(
            item_id=item.id,
            user_id=previous_claimed_by_id,
        ).first()
        if previous_interest:
            previous_interest.status = "active"

        previous_recipient = db.session.get(User, previous_claimed_by_id)
        if previous_recipient:
            prev_conversation = get_or_create_conversation(
                "item", item.id, owner_id, previous_recipient.id
            )
            message_service.create_message(
                owner_id,
                previous_recipient.id,
                (
                    f"The owner has selected a different recipient for the giveaway '{item.name}'. "
                    "Your interest remains active and you may still be selected in the future."
                ),
                conversation_id=prev_conversation.id,
            )

    return selected_interest


def release_to_all(item, owner_id):
    if item.owner_id != owner_id:
        raise AuthorizationError("You do not have permission to manage this giveaway.")

    if not item.is_giveaway:
        raise InvalidActionError("This item is not a giveaway.")

    if item.claim_status != "pending_pickup":
        raise ConflictError("This giveaway is not pending pickup.")

    previous_recipient_id = item.claimed_by_id
    if previous_recipient_id:
        previous_interest = GiveawayInterest.query.filter_by(
            item_id=item.id,
            user_id=previous_recipient_id,
        ).first()
        if previous_interest:
            previous_interest.status = "active"

        conversation = get_or_create_conversation("item", item.id, owner_id, previous_recipient_id)
        message_service.create_message(
            owner_id,
            previous_recipient_id,
            (
                f"The owner has released the giveaway '{item.name}' back to everyone. "
                "Your interest remains active and you may still be selected."
            ),
            conversation_id=conversation.id,
        )

    item.claim_status = "unclaimed"
    item.claimed_by_id = None
    item.available = True

    db.session.commit()


def confirm_handoff(item, owner_id):
    if item.owner_id != owner_id:
        raise AuthorizationError("You do not have permission to manage this giveaway.")

    if not item.is_giveaway:
        raise InvalidActionError("This item is not a giveaway.")

    if item.claim_status != "pending_pickup":
        raise ConflictError("This giveaway is not pending pickup.")

    item.claim_status = "claimed"
    item.claimed_at = datetime.now(UTC)
    item.available = False
    impact_service.record_giveaway_completed(item, item.claimed_by_id)
    db.session.commit()


def mark_given_away(item, owner_id):
    if item.owner_id != owner_id:
        raise AuthorizationError("You do not have permission to manage this giveaway.")

    if not item.is_giveaway:
        raise InvalidActionError("This item is not a giveaway.")

    if item.claim_status not in [None, "unclaimed"]:
        raise ConflictError("This giveaway is no longer available.")

    item.claim_status = "claimed"
    item.claimed_at = datetime.now(UTC)
    item.claimed_by_id = None
    item.available = False
    impact_service.record_giveaway_completed(item, None)
    db.session.commit()
