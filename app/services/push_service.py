"""Push notifications to the mobile app, sent through Expo's push service.

Push is off unless EXPO_ACCESS_TOKEN is set. Notification text is shown on lock
screens and passes through Expo and Apple or Google, so it names the sender and
the item but never includes what someone wrote.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import requests
from flask import current_app
from sqlalchemy.dialects.postgresql import insert

from app import db
from app.models import ApiTokenFamily, PushDevice, PushTicket
from app.utils.email import describe_message_notification

logger = logging.getLogger(__name__)

EXPO_SEND_URL = "https://exp.host/--/api/v2/push/send"
EXPO_RECEIPTS_URL = "https://exp.host/--/api/v2/push/getReceipts"
# Sending happens inside web requests, so give up quickly.
SEND_TIMEOUT_SECONDS = (2, 4)
RECEIPTS_TIMEOUT_SECONDS = (5, 20)
MAX_MESSAGES_PER_REQUEST = 100
MAX_RECEIPTS_PER_REQUEST = 1000
# Expo suggests waiting 15 minutes, and drops receipts after 24 hours.
RECEIPT_DELAY = timedelta(minutes=15)
RECEIPT_LIFETIME = timedelta(hours=24)
DEVICE_NOT_REGISTERED = "DeviceNotRegistered"


@dataclass(frozen=True)
class PushNotification:
    """What to show, and the ids the app uses to open the right screen."""

    title: str
    body: str
    data: dict


def register_device(user, family_id, token, platform):
    """Send this login session's notifications to *token*."""
    # A phone has one token whoever is signed in, so the newest sign-in takes it over.
    PushDevice.query.filter(PushDevice.token == token, PushDevice.family_id != family_id).delete(
        synchronize_session=False
    )
    values = {
        "user_id": user.id,
        "token": token,
        "platform": platform,
        # Registering again shows the app is back, so older receipts no longer apply.
        "created_at": db.func.now(),
    }
    db.session.execute(
        insert(PushDevice)
        .values(family_id=family_id, **values)
        .on_conflict_do_update(index_elements=[PushDevice.family_id], set_=values)
    )
    db.session.commit()


def unregister_device(family_id):
    """Stop notifications for this login session."""
    PushDevice.query.filter_by(family_id=family_id).delete(synchronize_session=False)
    db.session.commit()


def push_then_email(user, build_notification, send_email):
    """Push to the user's devices, then email unless the push was sent and replaces it.

    Returns whether either one was sent.
    """
    pushed = send_push(user, build_notification)
    if pushed and user.push_replaces_email:
        return True
    return send_email() or pushed


def message_notification(message):
    """Describe a message for push, or return None when its subject no longer exists."""
    details = describe_message_notification(message)
    if details is None:
        return None

    if details.email_type == "message":
        body = f"New message about {details.context_label}"
    else:
        body = f"{details.email_type.capitalize()}: {details.context_label}"
    return PushNotification(
        title=message.sender.full_name,
        body=body,
        data={"type": "message", "message_id": str(message.id)},
    )


def join_request_notification(join_request):
    return PushNotification(
        title=join_request.circle.name,
        body=f"{join_request.user.full_name} asked to join",
        data={"type": "circle", "circle_id": str(join_request.circle_id)},
    )


def join_decision_notification(join_request, message):
    return PushNotification(
        title=join_request.circle.name,
        body=(
            "Your request to join was approved"
            if join_request.status == "approved"
            else "Your request to join was denied"
        ),
        data={"type": "message", "message_id": str(message.id)},
    )


def loan_notification(loan, body):
    return PushNotification(
        title=loan.item.name,
        body=body,
        data={"type": "loan", "loan_id": str(loan.id)},
    )


def check_receipts(now=None):
    """Remove devices that Expo reports as gone, and clear finished tickets."""
    now = now or datetime.now(UTC)
    stats = {"checked": 0, "devices_removed": 0, "errors": 0}

    expired_cutoff = (now - RECEIPT_LIFETIME).replace(tzinfo=None)
    PushTicket.query.filter(PushTicket.created_at < expired_cutoff).delete(
        synchronize_session=False
    )
    ended_sessions = db.select(ApiTokenFamily.id).where(~_session_is_live(now))
    PushDevice.query.filter(PushDevice.family_id.in_(ended_sessions)).delete(
        synchronize_session=False
    )
    db.session.commit()

    ready_cutoff = (now - RECEIPT_DELAY).replace(tzinfo=None)
    tickets = PushTicket.query.filter(PushTicket.created_at <= ready_cutoff).all()
    for start in range(0, len(tickets), MAX_RECEIPTS_PER_REQUEST):
        batch = {
            ticket.id: (ticket.token, ticket.created_at)
            for ticket in tickets[start : start + MAX_RECEIPTS_PER_REQUEST]
        }
        receipts = _post_to_expo(EXPO_RECEIPTS_URL, {"ids": list(batch)}, RECEIPTS_TIMEOUT_SECONDS)
        for ticket_id, receipt in receipts.items():
            stats["checked"] += 1
            if receipt["status"] == "error":
                stats["errors"] += 1
                stats["devices_removed"] += _handle_expo_error(receipt, *batch[ticket_id])
        PushTicket.query.filter(PushTicket.id.in_(list(receipts))).delete(synchronize_session=False)
        db.session.commit()

    return stats


def _session_is_live(now):
    return db.and_(
        ApiTokenFamily.revoked_at.is_(None),
        ApiTokenFamily.current_refresh_expires_at > now.replace(tzinfo=None),
    )


def send_push(user, build_notification):
    """Return True when Expo accepted the notification for at least one device.

    Never raises, so a push problem cannot stop the email. *build_notification* is
    only called when push is on for this user.
    """
    if not current_app.config["EXPO_ACCESS_TOKEN"]:
        return False

    allowlist = current_app.config["EMAIL_ALLOWLIST"]
    if allowlist is not None and user.email.lower() not in allowlist:
        return False

    try:
        notification = build_notification()
        return notification is not None and _send_to_devices(user, notification)
    except Exception as exc:
        db.session.rollback()
        # Only the type: request errors can carry the payload.
        logger.error("Push notification failed: %s", type(exc).__name__)
        return False


def _send_to_devices(user, notification):
    tokens = [
        device.token
        for device in PushDevice.query.join(
            ApiTokenFamily, PushDevice.family_id == ApiTokenFamily.id
        )
        .filter(PushDevice.user_id == user.id, _session_is_live(datetime.now(UTC)))
        .order_by(PushDevice.created_at.desc())
        .limit(MAX_MESSAGES_PER_REQUEST)
    ]
    if not tokens:
        return False

    tickets = _post_to_expo(
        EXPO_SEND_URL,
        [
            {
                "to": token,
                "title": notification.title,
                "body": notification.body,
                "data": notification.data,
                "sound": "default",
                "channelId": "default",
                "priority": "high",
            }
            for token in tokens
        ],
        SEND_TIMEOUT_SECONDS,
    )

    accepted = False
    # Expo returns one ticket per message, in the order they were sent.
    for token, ticket in zip(tokens, tickets, strict=True):
        if ticket["status"] == "ok":
            accepted = True
            db.session.add(PushTicket(id=ticket["id"], token=token))
        else:
            _handle_expo_error(ticket, token)
    db.session.commit()
    return accepted


def _post_to_expo(url, payload, timeout):
    response = requests.post(
        url,
        json=payload,
        headers={"Authorization": f"Bearer {current_app.config['EXPO_ACCESS_TOKEN']}"},
        timeout=timeout,
    )
    response.raise_for_status()
    return response.json()["data"]


def _handle_expo_error(result, token, sent_at=None):
    """Log a failed ticket or receipt. Returns how many devices it removed.

    Receipts pass *sent_at*, so that one cannot remove a device registered since.
    """
    error = (result.get("details") or {}).get("error")
    if error == DEVICE_NOT_REGISTERED:
        devices = PushDevice.query.filter_by(token=token)
        if sent_at is not None:
            devices = devices.filter(PushDevice.created_at <= sent_at)
        return devices.delete(synchronize_session=False)
    # Expo's message text can include the device token, so log only the code.
    logger.error("Expo rejected a push notification: %s", error)
    return 0
