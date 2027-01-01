import logging
import secrets
from datetime import UTC, datetime

from sqlalchemy import and_

from app import db
from app.models import (
    CircleJoinRequest,
    Conversation,
    Feedback,
    LoanRequest,
    circle_members,
)
from app.services import api_token_service
from app.services.item_service import get_item_delete_blocker, remove_item_records
from app.utils.email import send_account_deletion_email
from app.utils.storage import delete_file

logger = logging.getLogger(__name__)


def delete_user_account(user):
    user_email = user.email
    user_first_name = user.first_name

    LoanRequest.query.filter_by(borrower_id=user.id, status="pending").update(
        {"status": "canceled"}
    )

    item_ids = [item.id for item in user.items]
    if item_ids:
        LoanRequest.query.filter(
            LoanRequest.item_id.in_(item_ids),
            LoanRequest.status == "pending",
        ).update({"status": "denied"}, synchronize_session=False)

    for circle in user.circles:
        if circle.is_admin(user):
            admin_count = (
                db.session.query(circle_members)
                .filter_by(circle_id=circle.id, is_admin=True)
                .count()
            )

            if admin_count == 1 and len(circle.members) > 1:
                next_admin_assoc = (
                    db.session.query(circle_members)
                    .filter(
                        circle_members.c.circle_id == circle.id,
                        circle_members.c.user_id != user.id,
                        circle_members.c.is_admin.is_(False),
                    )
                    .order_by(circle_members.c.joined_at)
                    .first()
                )

                if next_admin_assoc:
                    stmt = (
                        circle_members.update()
                        .where(
                            and_(
                                circle_members.c.circle_id == circle.id,
                                circle_members.c.user_id == next_admin_assoc.user_id,
                            )
                        )
                        .values(is_admin=True)
                    )
                    db.session.execute(stmt)

    user.circles.clear()
    CircleJoinRequest.query.filter_by(user_id=user.id).delete()
    Feedback.query.filter_by(reviewer_id=user.id).delete()

    image_urls = []
    for item in user.items[:]:
        if _others_need_item(item):
            item.available = False
            if item.is_giveaway:
                # Public giveaways are open to everyone, even with no owner to ask.
                item.giveaway_visibility = "default"
        else:
            image_urls.extend(remove_item_records(item))

    if user.profile_image_url:
        image_urls.append(user.profile_image_url)

    user.is_deleted = True
    user.deleted_at = datetime.now(UTC)
    user.email = f"deleted_{user.id}@deleted.meutch"
    _revoke_account_access(user)
    db.session.commit()
    for url in image_urls:
        delete_file(url)

    try:
        send_account_deletion_email(user_email, user_first_name)
    except Exception as exc:  # pragma: no cover - email failure must not block deletion
        logger.error("Failed to send deletion confirmation email: %s", exc)


def _others_need_item(item):
    """Whether deleting the item would erase another member's loan, handoff or messages."""
    blocker_type, _ = get_item_delete_blocker(item)
    return (
        blocker_type is not None
        or LoanRequest.query.filter_by(item_id=item.id, status="completed").first() is not None
        or Conversation.query.filter_by(context_type="item", context_id=item.id).first() is not None
    )


def _revoke_account_access(user):
    """Leave a deleted account with nothing it could sign in or act with."""
    # The column is not nullable, so the password becomes one nobody knows.
    user.set_password(secrets.token_urlsafe(32))
    user.is_admin = False
    user.password_reset_token = None
    user.password_reset_sent_at = None
    user.email_confirmation_token = None
    user.email_confirmation_sent_at = None
    api_token_service.revoke_all_token_families(
        user, reason=api_token_service.REVOKE_REASON_ACCOUNT_DELETED
    )
