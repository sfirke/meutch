"""Members' reports of posts, messages, circles and people."""

import logging
from datetime import UTC, datetime

from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from app import db
from app.models import (
    ActivityLog,
    Circle,
    ConversationParticipant,
    Item,
    ItemRequest,
    Message,
    Report,
    User,
)
from app.services.exceptions import AuthorizationError, ConflictError, InvalidActionError
from app.utils import activity_events
from app.utils.activity_log import log_event
from app.utils.email import send_report_notification_email
from app.utils.item_visibility import build_item_access_state
from app.utils.profile_visibility import can_view_profile
from app.utils.request_queries import can_view_request

logger = logging.getLogger(__name__)

MESSAGES_EITHER_SIDE = 5

_TARGET_MODELS = {
    Report.TARGET_ITEM: Item,
    Report.TARGET_REQUEST: ItemRequest,
    Report.TARGET_MESSAGE: Message,
    Report.TARGET_CIRCLE: Circle,
    Report.TARGET_USER: User,
}


def _author(target_type, target):
    """The member responsible for the content, or None for a circle."""
    if target_type == Report.TARGET_ITEM:
        return target.owner
    if target_type == Report.TARGET_REQUEST:
        return target.user
    if target_type == Report.TARGET_MESSAGE:
        return target.sender
    if target_type == Report.TARGET_USER:
        return target
    return None


def _can_see(reporter, target_type, target, share_token):
    if target_type == Report.TARGET_ITEM:
        return build_item_access_state(target, reporter, share_token=share_token)["can_view"]
    if target_type == Report.TARGET_REQUEST:
        return can_view_request(target, reporter)
    if target_type == Report.TARGET_MESSAGE:
        return (
            ConversationParticipant.query.filter_by(
                conversation_id=target.conversation_id, user_id=reporter.id
            ).first()
            is not None
        )
    if target_type == Report.TARGET_USER:
        return can_view_profile(reporter, target)
    # Circle pages are open to every signed-in member.
    return True


def get_reportable_target(reporter, target_type, target_id, *, share_token=None):
    """Load what is being reported, or None if it doesn't exist.

    Raises:
        InvalidActionError: for the reporter's own content, or an automated message.
        AuthorizationError: if the reporter can't see it.
    """
    target = db.session.get(_TARGET_MODELS[target_type], target_id)
    if target is None:
        return None
    if target_type == Report.TARGET_REQUEST and target.status == "deleted":
        return None
    if target_type == Report.TARGET_USER and target.is_deleted:
        return None

    author = _author(target_type, target)
    if author is not None and author.id == reporter.id:
        raise InvalidActionError("You can't report yourself or something you posted.")
    if author is not None and author.is_system:
        raise InvalidActionError("This is an automated message from Meutch.")

    if not _can_see(reporter, target_type, target, share_token):
        raise AuthorizationError("You do not have permission to view this.")
    return target


def _message_snapshot(message):
    thread = (
        Message.query.filter_by(conversation_id=message.conversation_id)
        .order_by(Message.timestamp, Message.id)
        .all()
    )
    position = thread.index(message)
    nearby = thread[max(0, position - MESSAGES_EITHER_SIDE) : position + MESSAGES_EITHER_SIDE + 1]
    return {
        "messages": [
            {
                "sender_id": str(nearby_message.sender_id),
                "sender_name": nearby_message.sender.full_name,
                "sent_at": nearby_message.timestamp.isoformat(),
                "body": nearby_message.body,
                "reported": nearby_message.id == message.id,
            }
            for nearby_message in nearby
        ]
    }


def _snapshot(target_type, target):
    """Copy the content as it is now, so later edits and deletions don't erase it."""
    if target_type == Report.TARGET_ITEM:
        return {
            "name": target.name,
            "description": target.description,
            "tags": [tag.name for tag in target.tags],
            "photos": [image.url for image in target.images],
            "is_giveaway": target.is_giveaway,
        }
    if target_type == Report.TARGET_REQUEST:
        return {"title": target.title, "description": target.description}
    if target_type == Report.TARGET_CIRCLE:
        return {
            "name": target.name,
            "description": target.description,
            "photos": [target.image_url] if target.image_url else [],
        }
    if target_type == Report.TARGET_USER:
        return {
            "name": target.full_name,
            "about_me": target.about_me,
            "links": [link.url for link in target.web_links],
            "photos": [target.profile_image_url] if target.profile_image_url else [],
        }
    return _message_snapshot(target)


def create_report(reporter, target_type, target, reason, details=None):
    """Save a report of something returned by get_reportable_target, and email admins."""
    report = Report(
        reporter=reporter,
        reported_user=_author(target_type, target),
        target_type=target_type,
        target_id=target.id,
        reason=reason,
        details=(details or "").strip() or None,
        snapshot=_snapshot(target_type, target),
    )
    db.session.add(report)
    try:
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        raise ConflictError("You've already reported this. An admin will take a look.") from exc

    try:
        send_report_notification_email(report)
    except Exception:
        logger.exception("Failed to email admins about report %s", report.id)

    # No subject: the Activity page would show it to a reported admin.
    log_event(
        activity_events.REPORT_CREATED,
        actor=reporter,
        target_type=ActivityLog.TARGET_TYPE_REPORT,
        target_id=report.id,
        context={"target_type": target_type, "reason": reason},
    )
    return report


def reports_visible_to(moderator):
    """Query for the reports a moderator may see: all but those about them."""
    return Report.query.filter(
        or_(Report.reported_user_id.is_(None), Report.reported_user_id != moderator.id)
    )


def count_open_reports(moderator):
    return reports_visible_to(moderator).filter_by(status=Report.STATUS_OPEN).count()


def get_original(report):
    """Return what was reported, or None if it has since been deleted."""
    original = db.session.get(_TARGET_MODELS[report.target_type], report.target_id)
    if report.target_type == Report.TARGET_REQUEST and original is not None:
        return None if original.status == "deleted" else original
    return original


def can_open_original(report, original, moderator):
    """Whether the moderator's ordinary access lets them open the original's page."""
    return report.target_type != Report.TARGET_MESSAGE and _can_see(
        moderator, report.target_type, original, None
    )


def ensure_can_handle(report, moderator):
    """Lock an open report for a moderator to act on."""
    if report.reported_user_id == moderator.id:
        raise AuthorizationError("You can't handle a report about yourself.")
    db.session.refresh(report, with_for_update=True)
    if report.status != Report.STATUS_OPEN:
        raise ConflictError("This report has already been resolved.")


def mark_resolved(report, moderator, outcome, note=None):
    """Set the resolution without committing."""
    report.status = Report.STATUS_RESOLVED
    report.outcome = outcome
    report.resolution_note = (note or "").strip() or None
    report.resolved_by_id = moderator.id
    report.resolved_at = datetime.now(UTC)


def log_resolved(report_id, moderator, outcome):
    log_event(
        activity_events.REPORT_RESOLVED,
        actor=moderator,
        target_type=ActivityLog.TARGET_TYPE_REPORT,
        target_id=report_id,
        context={"outcome": outcome},
    )


def resolve_report(report, moderator, outcome, note=None):
    """Close an open report, recording the outcome."""
    ensure_can_handle(report, moderator)
    mark_resolved(report, moderator, outcome, note)
    db.session.commit()
    log_resolved(report.id, moderator, outcome)
    return report
