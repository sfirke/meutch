"""Actions admins take on reported content."""

import logging

from app import db
from app.models import AdminAction, Report
from app.services import report_service
from app.services.exceptions import ConflictError, InvalidActionError
from app.services.item_service import delete_item_with_cleanup, get_item_delete_blocker
from app.utils.email import send_post_removed_email

logger = logging.getLogger(__name__)

REMOVABLE_TYPES = (Report.TARGET_ITEM, Report.TARGET_REQUEST)


def can_remove(report, post):
    """Whether this post's state allows removal; items on loan or being handed off must stay."""
    if report.target_type == Report.TARGET_ITEM:
        return get_item_delete_blocker(post)[0] is None
    return report.target_type == Report.TARGET_REQUEST


def remove_reported_post(report, moderator, reason):
    """Remove a reported item or request and resolve every open report about it."""
    if report.target_type not in REMOVABLE_TYPES:
        raise InvalidActionError("Only posts can be removed.")
    # Locked in a fixed order, so two admins removing the same post can't deadlock.
    open_reports = (
        Report.query.filter_by(
            target_type=report.target_type, target_id=report.target_id, status=Report.STATUS_OPEN
        )
        .order_by(Report.id)
        .with_for_update()
        .populate_existing()
        .all()
    )
    report_service.ensure_can_handle(report, moderator)
    post = report_service.get_original(report)
    if post is None:
        raise InvalidActionError("This post has already been deleted.")

    is_item = report.target_type == Report.TARGET_ITEM
    if not can_remove(report, post):
        raise ConflictError("This item is part of a loan or giveaway, so it can't be removed.")

    author = report.reported_user
    title = post.name if is_item else post.title
    resolved_ids = [open_report.id for open_report in open_reports]
    for open_report in open_reports:
        report_service.mark_resolved(
            open_report, moderator, Report.OUTCOME_ACTION_TAKEN, f"Post removed: {reason}"
        )
    db.session.add(
        AdminAction(
            action_type="remove_item" if is_item else "remove_request",
            target_user_id=author.id,
            admin_user_id=moderator.id,
            details={
                "target_name": author.full_name,
                "post_title": title,
                "reason": reason,
                "report_id": str(report.id),
            },
        )
    )

    if is_item:
        # Commits everything above along with the deletion.
        delete_item_with_cleanup(post)
    else:
        post.status = "deleted"
        db.session.commit()

    for resolved_id in resolved_ids:
        report_service.log_resolved(resolved_id, moderator, Report.OUTCOME_ACTION_TAKEN)
    if author.is_deleted:
        return
    try:
        send_post_removed_email(author, title, reason)
    except Exception:
        logger.exception("Failed to email user %s about their removed post", author.id)
