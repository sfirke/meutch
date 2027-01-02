"""Outbound email: Mailgun delivery plus the text and HTML body for each notification.

Every email here is assembled with f-strings rather than Jinja, so nothing escapes
automatically. Any value that a user can influence — names, item and circle names,
descriptions, message bodies — must be wrapped in `escape()` before it goes into the
HTML body, or in `linkify()` where URLs in the text should also become clickable
(linkify escapes first, then adds the anchors). The plain-text body is not markup and
is left alone.
"""

from dataclasses import dataclass

import requests
from flask import current_app, url_for
from markupsafe import escape

from app.template_filters import linkify
from app.utils.digest_tokens import generate_digest_manage_token


def send_email(to_email, subject, text_content, html_content=None, reply_to=None):
    """Send email using Mailgun API"""
    try:
        api_key = current_app.config.get("MAILGUN_API_KEY")
        domain = current_app.config.get("MAILGUN_DOMAIN")

        if not api_key or not domain:
            current_app.logger.error("Mailgun configuration missing")
            return False

        # Check email allowlist (for staging/testing environments)
        allowlist = current_app.config.get("EMAIL_ALLOWLIST")
        if allowlist is not None:  # Allowlist is configured
            if to_email.lower() not in allowlist:
                current_app.logger.info(
                    f"Email to {to_email} blocked by allowlist. Subject: {subject}"
                )
                return True  # Return True since this is not an error - just filtered

        from_email = f"Meutch <postmaster@{domain}>"

        data = {"from": from_email, "to": to_email, "subject": subject, "text": text_content}

        if html_content:
            data["html"] = html_content

        if reply_to:
            data["h:Reply-To"] = reply_to

        response = requests.post(
            f"https://api.mailgun.net/v3/{domain}/messages", auth=("api", api_key), data=data
        )

        if response.status_code == 200:
            current_app.logger.info(f"Email sent successfully to {to_email}")
            return True
        else:
            current_app.logger.error(
                f"Failed to send email: {response.status_code} - {response.text}"
            )
            return False

    except Exception as e:
        current_app.logger.error(f"Error sending email: {str(e)}")
        return False


def send_confirmation_email(user, next_url=None):
    """Send email confirmation to user"""
    from app import db  # Import db here to avoid circular imports

    token = user.generate_confirmation_token()

    db.session.commit()

    url_kwargs = dict(token=token, _external=True)
    if next_url:
        url_kwargs["next"] = next_url
    confirmation_url = url_for("auth.confirm_email", **url_kwargs)

    print(f"Confirmation URL: {confirmation_url}")

    subject = "Welcome to Meutch - Please confirm your email"

    text_content = f"""
Hello {user.first_name},

Welcome to Meutch!

To complete your registration, open the link below and click the button to confirm your email address:

{confirmation_url}

This link will expire in 24 hours. If you didn't create an account with Meutch, please ignore this email.

Best regards,
The Meutch Team
    """.strip()

    return send_email(user.email, subject, text_content)


def send_password_reset_email(user):
    """Send password reset email to user"""
    from app import db  # Import db here to avoid circular imports

    token = user.generate_password_reset_token()

    db.session.commit()

    reset_url = url_for("auth.reset_password", token=token, _external=True)

    subject = "Meutch - Reset Your Password"

    text_content = f"""
Hello {user.first_name},

You have requested to reset your password for your Meutch account.

To reset your password, please click the link below:

{reset_url}

This link will expire in 1 hour. If you didn't request a password reset, please ignore this email.

If you continue to have trouble accessing your account, please contact our support team.

Best regards,
The Meutch Team
    """.strip()

    return send_email(user.email, subject, text_content)


def build_message_reply_address(message):
    domain = current_app.config.get("MAILGUN_DOMAIN")
    if not domain:
        return None
    prefix = current_app.config.get("MAILGUN_REPLY_PREFIX", "")
    return f"Meutch Replies <reply+{prefix}{message.id}@{domain}>"


# Loan event messages append the sender's own words after these markers.
_FREE_TEXT_MARKERS = ("message from owner:", "message from borrower:")


def _generated_prefix(body):
    """Return the system-generated leading part of a loan message body.

    Subject lines are chosen by looking for phrases the app itself wrote, so
    the sender's free text has to be stripped first.  Otherwise an owner who
    shortens a loan and writes "last time 'Ladder' has been extended, this
    time I need it back sooner" has their note filed as a loan extension.
    """
    lowered = (body or "").lower()
    for marker in _FREE_TEXT_MARKERS:
        lowered = lowered.split(marker, 1)[0]
    return lowered


@dataclass(frozen=True)
class MessageNotificationDetails:
    """What a message is about, in the words its notifications use."""

    context_label: str
    context_type_label: str
    subject: str
    email_type: str


def describe_message_notification(message):
    """Work out what a message is about, or return None if that no longer exists."""
    conversation = message.conversation
    context_label = None
    context_type_label = None  # User-facing label for email
    if conversation.context_type == "item":
        item = conversation.item
        if item is None:
            current_app.logger.error(
                f"Message {message.id} conversation {conversation.id}: item not found"
            )
            return None
        context_label = item.name
        context_type_label = f"Item: {item.name}"
    elif conversation.context_type == "request":
        req = conversation.request
        if req is None:
            current_app.logger.error(
                f"Message {message.id} conversation {conversation.id}: request not found"
            )
            return None
        context_label = f"request: {req.title}"
        context_type_label = f"Request: {req.title}"
    elif conversation.context_type == "circle":
        circle = conversation.circle
        if circle is None:
            current_app.logger.error(
                f"Message {message.id} conversation {conversation.id}: circle not found"
            )
            return None
        context_label = f"circle: {circle.name}"
        context_type_label = f"Circle: {circle.name}"
    else:
        current_app.logger.error(
            f"Message {message.id} has unknown context_type '{conversation.context_type}'"
        )
        return None

    # Determine the subject and email content based on message type
    if message.is_loan_request_message:
        item_name = conversation.item.name if conversation.item else "Unknown Item"
        # The borrower's extension request is linked to its row.  The owner's
        # extension decisions and due date changes have to be read back out of
        # the wording the app used when it wrote the message.  Only the owner's
        # messages are read: a loan request's opening message is entirely the
        # borrower's free text.  Match the whole app-written sentence, item
        # name included, rather than bare words: the item name is user-typed
        # too.  extend_loan() writes the "has been extended" wording for pending
        # loans too (the owner can move a still-pending request's dates
        # before it's approved), so that check isn't gated on loan status.
        sent_by_owner = message.sender_id == conversation.item.owner_id
        body_lower = (message.body or "").lower() if sent_by_owner else ""
        message_body_lower = _generated_prefix(message.body) if sent_by_owner else ""
        decision_prefix = f"your extension request for '{item_name.lower()}'"
        if message.loan_extension_request is not None:
            subject = f"Meutch - Extension Request for {item_name}"
            email_type = "extension request"
        elif body_lower.startswith(f"{decision_prefix} has been approved."):
            subject = f"Meutch - Extension Approved for {item_name}"
            email_type = "extension approval"
        elif body_lower.startswith(f"{decision_prefix} was denied."):
            subject = f"Meutch - Extension Denied for {item_name}"
            email_type = "extension denial"
        elif "' has been extended" in message_body_lower:
            subject = f"Meutch - Loan Extended for {item_name}"
            email_type = "loan extension"
        elif "' has been updated" in message_body_lower:
            # The owner moved the due date earlier; "extended" would be wrong.
            subject = f"Meutch - Due Date Updated for {item_name}"
            email_type = "due date update"
        elif message.loan_request.status == "pending":
            subject = f"Meutch - New Loan Request for {item_name}"
            email_type = "loan request"
        elif message.loan_request.status == "approved":
            subject = f"Meutch - Loan Request Approved for {item_name}"
            email_type = "loan approval"
        elif message.loan_request.status == "denied":
            subject = f"Meutch - Loan Request Denied for {item_name}"
            email_type = "loan denial"
        elif message.loan_request.status == "completed":
            subject = f"Meutch - Loan Completed for {item_name}"
            email_type = "loan completion"
        elif message.loan_request.status == "canceled":
            subject = f"Meutch - Loan Request Canceled for {item_name}"
            email_type = "loan cancellation"
        else:
            # Strict validation: raise exception for unknown statuses
            raise ValueError(
                f"Unknown loan request status '{message.loan_request.status}' for message {message.id}. "
                f"Valid statuses are: pending, approved, denied, completed, canceled"
            )
    else:
        subject = f"Meutch - New Message about {context_label}"
        email_type = "message"

    return MessageNotificationDetails(
        context_label=context_label,
        context_type_label=context_type_label,
        subject=subject,
        email_type=email_type,
    )


def send_message_notification_email(message):
    """Send email notification for new messages"""
    from app import db
    from app.models import User  # Import here to avoid circular imports

    # Get the recipient user
    recipient = db.session.get(User, message.recipient_id)
    sender = db.session.get(User, message.sender_id)

    if not recipient or not sender:
        current_app.logger.error(
            f"User not found for message notification: recipient={message.recipient_id}, sender={message.sender_id}"
        )
        return False

    # Generate the conversation URL
    conversation_url = url_for(
        "main.view_conversation", conversation_id=message.conversation_id, _external=True
    )

    conversation = message.conversation
    details = describe_message_notification(message)
    if details is None:
        return False

    can_reply_by_email = not message.is_loan_request_message and conversation.can_reply
    if can_reply_by_email:
        response_text = f"""Reply to this email directly, or view the conversation on Meutch:
{conversation_url}"""
        response_html = f"""
        <p style="color: #666; font-size: 14px;">
            You can reply to this email directly, or
            <a href="{conversation_url}" style="color: #007bff;">view the conversation on Meutch</a>.
        </p>
        """
    else:
        response_text = f"""To view the full conversation on Meutch, click here:
{conversation_url}"""
        response_html = f"""
        <p style="color: #666; font-size: 14px;">
            To view the full conversation on Meutch,
            <a href="{conversation_url}" style="color: #007bff;">click here</a>.
        </p>
        """

    text_content = f"""
Hello {recipient.first_name},

You have received a new {details.email_type} on Meutch from {sender.first_name} {sender.last_name}.

{details.context_type_label}
From: {sender.first_name} {sender.last_name}

Message:
{message.body}

{response_text}

You can also log into your Meutch account to view all your messages at any time.

Best regards,
The Meutch Team
    """.strip()

    # Create HTML content for better presentation
    html_content = f"""
    <html>
    <body style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px;">
        <h2 style="color: #333;">You have a new {details.email_type} on Meutch</h2>

        <div style="background-color: #f8f9fa; padding: 20px; border-radius: 8px; margin: 20px 0;">
            <p><strong>From:</strong> {escape(sender.first_name)} {escape(sender.last_name)}</p>
            <p>{escape(details.context_type_label)}</p>
        </div>

        <div style="background-color: white; padding: 20px; border-left: 4px solid #007bff; margin: 20px 0;">
            <h3>Message:</h3>
            <p style="white-space: pre-line;">{linkify(message.body, br=False)}</p>
        </div>

        <div style="text-align: center; margin: 30px 0;">
            <a href="{conversation_url}"
               style="background-color: #007bff; color: white; padding: 12px 25px; text-decoration: none; border-radius: 5px; display: inline-block;">
                View Conversation
            </a>
        </div>

        {response_html}

        <hr style="margin-top: 30px; border: none; border-top: 1px solid #ddd;">
        <p style="color: #999; font-size: 12px;">
            Best regards,<br>
            The Meutch Team
        </p>
    </body>
    </html>
    """

    return send_email(
        recipient.email,
        details.subject,
        text_content,
        html_content,
        reply_to=build_message_reply_address(message) if can_reply_by_email else None,
    )


def send_circle_join_request_notification_email(join_request, skip_user_ids=frozenset()):
    """Email circle admins when a user requests to join, except those in *skip_user_ids*"""
    from sqlalchemy import and_

    from app.models import User, circle_members  # Import here to avoid circular imports

    # Get the circle and requesting user
    circle = join_request.circle
    requesting_user = join_request.user

    if not circle or not requesting_user:
        current_app.logger.error(
            f"Circle or user not found for join request notification: circle={join_request.circle_id}, user={join_request.user_id}"
        )
        return False

    # Get all admins of the circle
    admin_users = User.query.join(
        circle_members,
        and_(
            User.id == circle_members.c.user_id,
            circle_members.c.circle_id == circle.id,
            circle_members.c.is_admin.is_(True),
        ),
    ).all()

    if not admin_users:
        current_app.logger.error(f"No admins found for circle {circle.id}")
        return False

    # Generate the circle details URL
    circle_url = url_for("circles.view_circle", circle_id=circle.id, _external=True)

    subject = f"Meutch - New Join Request for {circle.name}"

    success_count = 0
    for admin in admin_users:
        if admin.id in skip_user_ids:
            continue
        # Link to the requesting user's profile for quick review context
        profile_url = url_for("main.user_profile", user_id=requesting_user.id, _external=True)

        text_content = (
            f"""
Hello {admin.first_name},

You have received a new request to join your circle "{circle.name}" on Meutch.

Requesting User: {requesting_user.first_name} {requesting_user.last_name}
Profile: {profile_url}
Circle: {circle.name}
"""
            + (
                f"""
Request Message:
{join_request.message}
"""
                if join_request.message
                else ""
            )
            + f"""
To review this request and take action, visit your circle:
{circle_url}

You can approve or reject the request from your circle's management page.

Best regards,
The Meutch Team
        """.strip()
        )

        # Create HTML content for better presentation
        html_content = (
            f"""
        <html>
        <body style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px;">
            <h2 style="color: #333;">New Join Request for Your Circle</h2>

            <div style="background-color: #f8f9fa; padding: 20px; border-radius: 8px; margin: 20px 0;">
                <p><strong>Requesting User:</strong> <a href="{profile_url}" style="color: #007bff; text-decoration: none;">{escape(requesting_user.first_name)} {escape(requesting_user.last_name)}</a></p>
                <p><strong>Circle:</strong> {escape(circle.name)}</p>
            </div>
            """
            + (
                f"""
            <div style="background-color: white; padding: 20px; border-left: 4px solid #007bff; margin: 20px 0;">
                <h3>Request Message:</h3>
                <p style="white-space: pre-line;">{escape(join_request.message)}</p>
            </div>
            """
                if join_request.message
                else ""
            )
            + f"""
            <div style="text-align: center; margin: 30px 0;">
                <a href="{circle_url}"
                   style="background-color: #007bff; color: white; padding: 12px 25px; text-decoration: none; border-radius: 5px; display: inline-block;">
                    Review Join Request
                </a>
            </div>

            <p style="color: #666; font-size: 14px;">
                You can approve or reject the request from your circle's management page.
            </p>

            <hr style="margin-top: 30px; border: none; border-top: 1px solid #ddd;">
            <p style="color: #999; font-size: 12px;">
                Best regards,<br>
                The Meutch Team
            </p>
        </body>
        </html>
        """
        )

        if send_email(admin.email, subject, text_content, html_content):
            success_count += 1
        else:
            current_app.logger.error(
                f"Failed to send circle join request notification to admin {admin.id}"
            )

    return success_count > 0


def send_circle_join_request_decision_email(join_request):
    """Send email notification to user when their join request is acted upon"""

    # Get the circle and requesting user
    circle = join_request.circle
    requesting_user = join_request.user

    if not circle or not requesting_user:
        current_app.logger.error(
            f"Circle or user not found for join request decision notification: circle={join_request.circle_id}, user={join_request.user_id}"
        )
        return False

    # Generate the circle details URL
    circle_url = url_for("circles.view_circle", circle_id=circle.id, _external=True)

    # Determine the subject and email content based on status
    if join_request.status == "approved":
        subject = f"Meutch - Join Request Approved for {circle.name}"
        decision_text = "approved"
    elif join_request.status == "rejected":
        subject = f"Meutch - Join Request Denied for {circle.name}"
        decision_text = "denied"
    else:
        current_app.logger.error(
            f"Unknown join request status '{join_request.status}' for request {join_request.id}"
        )
        return False

    text_content = (
        f"""
Hello {requesting_user.first_name},

The admins of the circle "{circle.name}" have {decision_text} your request to join.
"""
        + (
            f"""
Message from the circle's admins:
{join_request.decision_message}
"""
            if join_request.decision_message
            else ""
        )
        + (
            f"""
To view the circle, visit:
{circle_url}
"""
            if join_request.status == "approved"
            else """
You can search for other circles to join by visiting your Meutch account.
"""
        )
        + """
Best regards,
The Meutch Team"""
    )

    # Create HTML content for better presentation
    html_content = (
        f"""
    <html>
    <body style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px;">
        <p>Hello {escape(requesting_user.first_name)},</p>

        <p>The admins of the circle "{escape(circle.name)}" have {decision_text} your request to join.</p>
        """
        + (
            f"""
        <div style="background-color: white; padding: 20px; border-left: 4px solid #007bff; margin: 20px 0;">
            <h3>Message from the circle's admins:</h3>
            <p style="white-space: pre-line;">{escape(join_request.decision_message)}</p>
        </div>
        """
            if join_request.decision_message
            else ""
        )
        + (
            f"""
        <div style="text-align: center; margin: 30px 0;">
            <a href="{circle_url}"
               style="background-color: #28a745; color: white; padding: 12px 25px; text-decoration: none; border-radius: 5px; display: inline-block;">
                View Circle
            </a>
        </div>
        """
            if join_request.status == "approved"
            else """
        <p style="color: #666; font-size: 14px;">
            You can search for other circles to join by visiting your Meutch account.
        </p>
        """
        )
        + """
        <hr style="margin-top: 30px; border: none; border-top: 1px solid #ddd;">
        <p style="color: #999; font-size: 12px;">
            Best regards,<br>
            The Meutch Team
        </p>
    </body>
    </html>
    """
    )

    return send_email(requesting_user.email, subject, text_content, html_content)


def send_account_deletion_email(user_email, user_first_name):
    """Send account deletion confirmation email"""
    subject = "Meutch - Account Successfully Deleted"

    text_content = f"""
Hello {user_first_name},

This email confirms that your Meutch account has been successfully deleted as requested.

Your personal information and profile have been removed from our system. Your name will continue to appear in message history and loan records to preserve context for other users, but your account can no longer be used to log in.

Any active loans will continue normally until their end date. Your items without active loans have been permanently removed.

If you deleted your account by mistake or have any questions, please contact our support team as soon as possible.

Thank you for being part of the Meutch community. We're sorry to see you go!

Best regards,
The Meutch Team
    """.strip()

    return send_email(user_email, subject, text_content)


def _digest_event_url(event):
    event_type = event.get("event_type")
    if event_type in {"giveaway", "lent"} and event.get("item_id"):
        return url_for("main.item_detail", item_id=event["item_id"], _external=True)
    if event_type == "request" and event.get("request_id"):
        return url_for("requests.detail", request_id=event["request_id"], _external=True)
    if event_type == "circle_join" and event.get("circle_id"):
        return url_for("circles.view_circle", circle_id=event["circle_id"], _external=True)
    return url_for("main.index", _external=True)


def _digest_event_has_link(event, user):
    # Claimed giveaways are only viewable by the giver and recipient.
    is_claimed_giveaway = (
        event.get("event_type") == "giveaway" and event.get("claim_status") == "claimed"
    )
    return not is_claimed_giveaway or user.id in (event["actor_id"], event["claimed_by_id"])


def _digest_entry(event, user, include_description=False, include_image=True):
    """One digest line, "item — person", plus what goes under it."""
    variant = event.get("digest_variant")
    is_resolution_only = variant in ("resolved-in-window", "new-resolved-in-window")
    is_new = variant == "new-resolved-in-window"
    show_description = (not is_resolution_only and include_description) or is_new
    return {
        "title": event["title"],
        "person": "you" if event["actor_id"] == user.id else event["actor_name"],
        "is_new": is_new,
        "description": event["description"] if show_description else None,
        "image_url": event["image_url"] if include_image else None,
        "link": _digest_event_url(event) if _digest_event_has_link(event, user) else None,
        "link_label": "View activity",
    }


def _digest_circle_join_entries(circle_joins):
    return [
        {
            "title": group["circle_name"],
            "person": _format_names_list(group["actors"]),
            "is_new": False,
            "description": None,
            "image_url": group["image_url"],
            "link": _digest_event_url(group["event"]),
            "link_label": "View circle",
        }
        for group in _group_circle_joins_for_digest(circle_joins)
    ]


def _digest_cadence_label(user):
    cadence = (getattr(user, "digest_frequency", None) or "").lower()
    if cadence == "daily":
        return "daily"
    if cadence == "weekly":
        return "weekly"
    return "off"


def _format_names_list(names):
    """Format ['Alice', 'Bob', 'Celeste'] as 'Alice, Bob, and Celeste'."""
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} and {names[1]}"
    return ", ".join(names[:-1]) + f", and {names[-1]}"


def _group_circle_joins_for_digest(circle_joins):
    """Group per-person circle-join events into per-circle groups for compact rendering."""
    groups = {}
    order = []
    for event in circle_joins:
        cid = event.get("circle_id")
        if cid not in groups:
            groups[cid] = {
                "event": event,
                "circle_name": event["title"],
                "image_url": event.get("image_url"),
                "actors": [],
            }
            order.append(cid)
        groups[cid]["actors"].append(event["actor_name"])
    return [groups[cid] for cid in order]


def build_digest_email_content(user, digest_payload, manage_url, unsubscribe_url):
    giveaways = digest_payload.get("giveaways", [])
    requests = digest_payload.get("requests", [])
    circle_joins = digest_payload.get("circle_joins", [])
    loans = digest_payload.get("loans", [])

    # Split giveaways into posted (still available) and claimed
    posted_giveaways = [g for g in giveaways if g.get("resolution_status") != "claimed"]
    claimed_giveaways = [g for g in giveaways if g.get("resolution_status") == "claimed"]
    # Split requests into posted (still open) and fulfilled
    posted_requests = [r for r in requests if r.get("resolution_status") != "fulfilled"]
    fulfilled_requests = [r for r in requests if r.get("resolution_status") == "fulfilled"]

    # Sort fulfilled/claimed so new-resolved-in-window items appear first.
    # Python sort is stable, so within each subgroup the existing order
    # (created_at descending from build_digest_payload) is preserved.
    claimed_giveaways.sort(
        key=lambda e: 0 if e.get("digest_variant") == "new-resolved-in-window" else 1
    )
    fulfilled_requests.sort(
        key=lambda e: 0 if e.get("digest_variant") == "new-resolved-in-window" else 1
    )

    events = digest_payload.get("events")
    if events is None:
        events = giveaways + requests + circle_joins + loans

    total_activities = len(events)
    cadence_label = _digest_cadence_label(user)
    subject = f"Meutch Digest - {total_activities} new activities"

    summary_entries = [
        ("giveaway", "giveaways", len(giveaways)),
        ("request", "requests", len(requests)),
        ("circle join", "circle joins", len(circle_joins)),
        ("loan", "loans", len(loans)),
    ]
    summary_lines = [
        f"- {count} {singular if count == 1 else plural}"
        for singular, plural, count in summary_entries
        if count > 0
    ]

    text_lines = [
        f"Hello {user.first_name},",
        "",
        f"This is your {cadence_label} Meutch digest.",
        "",
    ]

    if summary_lines:
        text_lines.append("Summary:")
        text_lines.extend(summary_lines)
        text_lines.append("")

    def entries(events, **kwargs):
        return [_digest_entry(event, user, **kwargs) for event in events]

    # The heading says what happened, so each line is just "item — person".
    sections = [
        ("Giveaways posted", entries(posted_giveaways, include_description=True)),
        (
            "Giveaways rehomed",
            entries(claimed_giveaways, include_description=True, include_image=False),
        ),
        ("Requests posted", entries(posted_requests, include_description=True)),
        ("Requests found", entries(fulfilled_requests)),
        ("Circle joins", _digest_circle_join_entries(circle_joins)),
        ("Items lent out", entries(loans)),
    ]
    sections = [(heading, section) for heading, section in sections if section]

    for heading, section in sections:
        text_lines.append(f"{heading}:")
        for entry in section:
            line = f"- {entry['title']} \u2014 {entry['person']}"
            if entry["is_new"]:
                line = f"{line} [New]"
            text_lines.append(line)
            if entry["description"]:
                text_lines.append(f"  {entry['description']}")
            if entry["image_url"]:
                text_lines.append(f"  Image: {entry['image_url']}")
            if entry["link"]:
                text_lines.append(f"  {entry['link']}")
        text_lines.append("")

    text_lines.extend(
        [
            "Manage your digest emails:",
            f"- Manage settings: {manage_url}",
            f"- One-click unsubscribe: {unsubscribe_url}",
            "",
            "Best regards,",
            "The Meutch Team",
        ]
    )

    def build_html_section(heading, section):
        items_html = []
        for entry in section:
            new_html = (
                ' <span style="color: #6c757d; font-size: 12px;">New</span>'
                if entry["is_new"]
                else ""
            )
            description_html = (
                f'<p style="margin: 6px 0 0 0; color: #555;">{escape(entry["description"])}</p>'
                if entry["description"]
                else ""
            )
            image_html = (
                f'<div style="margin: 8px 0;">'
                f'<img src="{escape(entry["image_url"])}" alt="Photo" '
                f'style="max-width: 100%; width: 220px; height: auto; border-radius: 8px;">'
                f"</div>"
                if entry["image_url"]
                else ""
            )
            link_html = (
                f'<a href="{escape(entry["link"])}" style="color: #007bff; text-decoration: none;">'
                f"{entry['link_label']}</a>"
                if entry["link"]
                else ""
            )
            items_html.append(
                f"""
                <li style=\"margin-bottom: 10px;\">
                    <strong>{escape(entry["title"])}</strong> — {escape(entry["person"])}{new_html}<br>
                    {description_html}
                    {image_html}
                    {link_html}
                </li>
                """
            )

        return f"""
        <h3 style=\"margin-top: 24px; color: #333;\">{heading}</h3>
        <ul style=\"padding-left: 20px;\">
            {"".join(items_html)}
        </ul>
        """

    summary_html = ""
    if summary_lines:
        summary_items_html = "".join(
            [f'<li style="margin: 0 0 4px 16px;">{line[2:]}</li>' for line in summary_lines]
        )
        summary_html = f"""
        <div style=\"background-color: #f8f9fa; padding: 16px; border-radius: 8px; margin: 18px 0;\">
            <p style=\"margin: 0 0 8px 0;\"><strong>Summary</strong></p>
            <ul style=\"margin: 0; padding: 0;\">{summary_items_html}</ul>
        </div>
        """

    html_content = f"""
    <html>
    <body style=\"font-family: Arial, sans-serif; max-width: 700px; margin: 0 auto; padding: 20px;\">
        <h2 style=\"color: #333;\">Your Meutch Digest</h2>
        <p>Hello {escape(user.first_name)},</p>
        <p style=\"margin: 0 0 16px 0;\">This is your {cadence_label} Meutch digest.</p>

        {summary_html}

        {"".join(build_html_section(heading, section) for heading, section in sections)}

        <hr style=\"margin: 28px 0; border: none; border-top: 1px solid #ddd;\">
        <p style=\"font-size: 14px; color: #666;\">
            Manage your digest emails: <a href=\"{manage_url}\" style=\"color: #007bff;\">Manage settings</a> ·
            <a href=\"{unsubscribe_url}\" style=\"color: #007bff;\">One-click unsubscribe</a>
        </p>
        <p style=\"font-size: 12px; color: #999;\">Best regards,<br>The Meutch Team</p>
    </body>
    </html>
    """

    return {
        "subject": subject,
        "text": "\n".join(text_lines),
        "html": html_content,
    }


def send_digest_email(user, digest_payload):
    """Send digest email only if there are events to report.

    Returns False if payload has no events (should not send).
    """
    events = digest_payload.get("events", [])
    if not events:
        current_app.logger.debug(f"Digest email skipped for user {user.id}: no events")
        return False

    token = generate_digest_manage_token(user)
    manage_url = url_for("main.digest_manage", token=token, _external=True)
    unsubscribe_url = url_for("main.digest_unsubscribe", token=token, _external=True)
    content = build_digest_email_content(user, digest_payload, manage_url, unsubscribe_url)
    return send_email(user.email, content["subject"], content["text"], content["html"])


def _more_time_hint(loan):
    """Tell the borrower how to get more time, or that they already asked.

    The loan page only offers "Request extension" while no request is
    pending, so a reminder must not promise it while one is.
    """
    if loan.has_pending_extension:
        return "Your extension request is still waiting for the owner's reply."
    return "If you need more time, you can request an extension from the loan page."


def send_loan_due_soon_email(loan):
    """Send 3-day reminder email to borrower that loan is due soon"""
    from app import db
    from app.models import User  # Import here to avoid circular imports

    borrower = db.session.get(User, loan.borrower_id)
    owner = db.session.get(User, loan.item.owner_id)

    if not borrower or not owner:
        current_app.logger.error(
            f"User not found for loan due soon email: borrower={loan.borrower_id}, owner={loan.item.owner_id}"
        )
        return False

    from app.utils.messaging_queries import loan_conversation_url

    conversation_url = loan_conversation_url(loan, external=True)
    more_time_hint = _more_time_hint(loan)

    subject = f"Meutch - Reminder: {loan.item.name} is due in 3 days"

    text_content = f"""
Hello {borrower.first_name},

This is a friendly reminder that the item you borrowed is due back soon.

Item: {loan.item.name}
Owner: {owner.first_name} {owner.last_name}
Due Date: {loan.end_date.strftime("%B %d, %Y")} (in 3 days)

Please make arrangements to return the item by the due date. {more_time_hint}

You can view the loan and message the owner here:
{conversation_url}

Thank you for being a responsible borrower!

Best regards,
The Meutch Team
    """.strip()

    # Create HTML content
    html_content = f"""
    <html>
    <body style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px;">
        <h2 style="color: #333;">Loan Due Soon Reminder</h2>

        <div style="background-color: #fff3cd; padding: 20px; border-radius: 8px; border-left: 4px solid #ffc107; margin: 20px 0;">
            <p style="margin: 0;"><strong>⏰ Your borrowed item is due back in 3 days</strong></p>
        </div>

        <div style="background-color: #f8f9fa; padding: 20px; border-radius: 8px; margin: 20px 0;">
            <p><strong>Item:</strong> {escape(loan.item.name)}</p>
            <p><strong>Owner:</strong> {escape(owner.first_name)} {escape(owner.last_name)}</p>
            <p><strong>Due Date:</strong> {loan.end_date.strftime("%B %d, %Y")}</p>
        </div>

        <p style="color: #666; font-size: 14px;">
            Please make arrangements to return the item by the due date. {more_time_hint}
        </p>

        <div style="text-align: center; margin: 30px 0;">
            <a href="{conversation_url}"
               style="background-color: #007bff; color: white; padding: 12px 25px; text-decoration: none; border-radius: 5px; display: inline-block;">
                View Loan
            </a>
        </div>

        <p style="color: #666; font-size: 14px;">
            Thank you for being a responsible borrower!
        </p>

        <hr style="margin-top: 30px; border: none; border-top: 1px solid #ddd;">
        <p style="color: #999; font-size: 12px;">
            Best regards,<br>
            The Meutch Team
        </p>
    </body>
    </html>
    """

    return send_email(borrower.email, subject, text_content, html_content)


def send_loan_due_today_borrower_email(loan):
    """Send due date reminder email to borrower"""
    from app import db
    from app.models import User  # Import here to avoid circular imports

    borrower = db.session.get(User, loan.borrower_id)
    owner = db.session.get(User, loan.item.owner_id)

    if not borrower or not owner:
        current_app.logger.error(
            f"User not found for loan due today email: borrower={loan.borrower_id}, owner={loan.item.owner_id}"
        )
        return False

    from app.utils.messaging_queries import loan_conversation_url

    conversation_url = loan_conversation_url(loan, external=True)
    more_time_hint = _more_time_hint(loan)

    subject = f"Meutch - {loan.item.name} is due back today"

    text_content = f"""
Hello {borrower.first_name},

This is a reminder that the item you borrowed is due back today.

Item: {loan.item.name}
Owner: {owner.first_name} {owner.last_name}
Due Date: Today, {loan.end_date.strftime("%B %d, %Y")}

Please return the item to the owner as soon as possible. {more_time_hint} If you have already returned it, please let the owner know.

You can view the loan and message the owner here:
{conversation_url}

Thank you for your prompt attention!

Best regards,
The Meutch Team
    """.strip()

    # Create HTML content
    html_content = f"""
    <html>
    <body style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px;">
        <h2 style="color: #333;">Item Due Today</h2>

        <div style="background-color: #fff3cd; padding: 20px; border-radius: 8px; border-left: 4px solid #ffc107; margin: 20px 0;">
            <p style="margin: 0;"><strong>📅 Your borrowed item is due back today</strong></p>
        </div>

        <div style="background-color: #f8f9fa; padding: 20px; border-radius: 8px; margin: 20px 0;">
            <p><strong>Item:</strong> {escape(loan.item.name)}</p>
            <p><strong>Owner:</strong> {escape(owner.first_name)} {escape(owner.last_name)}</p>
            <p><strong>Due Date:</strong> Today, {loan.end_date.strftime("%B %d, %Y")}</p>
        </div>

        <p style="color: #666; font-size: 14px;">
            Please return the item to the owner as soon as possible. {more_time_hint} If you have already returned it, please let the owner know.
        </p>

        <div style="text-align: center; margin: 30px 0;">
            <a href="{conversation_url}"
               style="background-color: #007bff; color: white; padding: 12px 25px; text-decoration: none; border-radius: 5px; display: inline-block;">
                View Loan
            </a>
        </div>

        <p style="color: #666; font-size: 14px;">
            Thank you for your prompt attention!
        </p>

        <hr style="margin-top: 30px; border: none; border-top: 1px solid #ddd;">
        <p style="color: #999; font-size: 12px;">
            Best regards,<br>
            The Meutch Team
        </p>
    </body>
    </html>
    """

    return send_email(borrower.email, subject, text_content, html_content)


def send_loan_due_today_owner_email(loan):
    """Send due date notification email to owner"""
    from app import db
    from app.models import User  # Import here to avoid circular imports

    borrower = db.session.get(User, loan.borrower_id)
    owner = db.session.get(User, loan.item.owner_id)

    if not borrower or not owner:
        current_app.logger.error(
            f"User not found for loan due today owner email: borrower={loan.borrower_id}, owner={loan.item.owner_id}"
        )
        return False

    from app.utils.messaging_queries import loan_conversation_url

    conversation_url = loan_conversation_url(loan, external=True)
    # Generate the extend loan URL for owners to extend the loan
    extend_url = url_for("main.extend_loan", loan_id=loan.id, _external=True)

    subject = f"Meutch - Your item {loan.item.name} is due back today"

    text_content = f"""
Hello {owner.first_name},

This is a notification that your item is due to be returned today.

Item: {loan.item.name}
Borrower: {borrower.first_name} {borrower.last_name}
Due Date: Today, {loan.end_date.strftime("%B %d, %Y")}

If you need to coordinate the return, please reach out to them. Or you can extend the loan to give them more time:
{extend_url}

You can view the loan and message the borrower here:
{conversation_url}

Thank you for sharing with your community!

Best regards,
The Meutch Team
    """.strip()

    # Create HTML content
    html_content = f"""
    <html>
    <body style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px;">
        <h2 style="color: #333;">Item Due Back Today</h2>

        <div style="background-color: #d1ecf1; padding: 20px; border-radius: 8px; border-left: 4px solid #17a2b8; margin: 20px 0;">
            <p style="margin: 0;"><strong>📅 Your loaned item is due back today</strong></p>
        </div>

        <div style="background-color: #f8f9fa; padding: 20px; border-radius: 8px; margin: 20px 0;">
            <p><strong>Item:</strong> {escape(loan.item.name)}</p>
            <p><strong>Borrower:</strong> {escape(borrower.first_name)} {escape(borrower.last_name)}</p>
            <p><strong>Due Date:</strong> Today, {loan.end_date.strftime("%B %d, %Y")}</p>
        </div>

        <p style="color: #666; font-size: 14px;">
            If you need to coordinate the return, please reach out to them. Or you can extend the loan to give them more time.
        </p>

        <div style="text-align: center; margin: 20px 0; display:flex; gap:12px; justify-content:center;">
            <a href="{conversation_url}"
               style="background-color: #007bff; color: white; padding: 12px 20px; text-decoration: none; border-radius: 5px; display: inline-block;">
                View Loan
            </a>
            <a href="{extend_url}"
               style="background-color: #28a745; color: white; padding: 12px 20px; text-decoration: none; border-radius: 5px; display: inline-block;">
                Extend Loan
            </a>
        </div>

        <p style="color: #666; font-size: 14px;">
            Thank you for sharing with your community!
        </p>

        <hr style="margin-top: 30px; border: none; border-top: 1px solid #ddd;">
        <p style="color: #999; font-size: 12px;">
            Best regards,<br>
            The Meutch Team
        </p>
    </body>
    </html>
    """

    return send_email(owner.email, subject, text_content, html_content)


def send_loan_overdue_borrower_email(loan, days_overdue):
    """Send overdue reminder email to borrower"""
    from app import db
    from app.models import User  # Import here to avoid circular imports

    borrower = db.session.get(User, loan.borrower_id)
    owner = db.session.get(User, loan.item.owner_id)

    if not borrower or not owner:
        current_app.logger.error(
            f"User not found for loan overdue email: borrower={loan.borrower_id}, owner={loan.item.owner_id}"
        )
        return False

    from app.utils.messaging_queries import loan_conversation_url

    conversation_url = loan_conversation_url(loan, external=True)
    more_time_hint = _more_time_hint(loan)

    subject = f"Meutch - Reminder: {loan.item.name} is {days_overdue} day{'s' if days_overdue != 1 else ''} overdue"

    text_content = f"""
Hello {borrower.first_name},

This is a reminder that the item you borrowed is now overdue.

Item: {loan.item.name}
Owner: {owner.first_name} {owner.last_name}
Due Date: {loan.end_date.strftime("%B %d, %Y")}
Days Overdue: {days_overdue}

Please return the item to the owner as soon as possible. {more_time_hint}

You can view the loan and message the owner here:
{conversation_url}

Thank you for your prompt attention to this matter.

Best regards,
The Meutch Team
    """.strip()

    # Create HTML content
    html_content = f"""
    <html>
    <body style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px;">
        <h2 style="color: #333;">Overdue Item Reminder</h2>

        <div style="background-color: #f8d7da; padding: 20px; border-radius: 8px; border-left: 4px solid #dc3545; margin: 20px 0;">
            <p style="margin: 0;"><strong>⚠️ Your borrowed item is {days_overdue} day{"s" if days_overdue != 1 else ""} overdue</strong></p>
        </div>

        <div style="background-color: #f8f9fa; padding: 20px; border-radius: 8px; margin: 20px 0;">
            <p><strong>Item:</strong> {escape(loan.item.name)}</p>
            <p><strong>Owner:</strong> {escape(owner.first_name)} {escape(owner.last_name)}</p>
            <p><strong>Due Date:</strong> {loan.end_date.strftime("%B %d, %Y")}</p>
            <p><strong>Days Overdue:</strong> <span style="color: #dc3545; font-weight: bold;">{days_overdue}</span></p>
        </div>

        <p style="color: #666; font-size: 14px;">
            Please return the item to the owner as soon as possible. {more_time_hint}
        </p>

        <div style="text-align: center; margin: 30px 0;">
            <a href="{conversation_url}"
               style="background-color: #dc3545; color: white; padding: 12px 25px; text-decoration: none; border-radius: 5px; display: inline-block;">
                View Loan
            </a>
        </div>

        <p style="color: #666; font-size: 14px;">
            Thank you for your prompt attention to this matter.
        </p>

        <hr style="margin-top: 30px; border: none; border-top: 1px solid #ddd;">
        <p style="color: #999; font-size: 12px;">
            Best regards,<br>
            The Meutch Team
        </p>
    </body>
    </html>
    """

    return send_email(borrower.email, subject, text_content, html_content)


def send_loan_overdue_owner_email(loan, days_overdue):
    """Send overdue notification email to owner"""
    from app import db
    from app.models import User  # Import here to avoid circular imports

    borrower = db.session.get(User, loan.borrower_id)
    owner = db.session.get(User, loan.item.owner_id)

    if not borrower or not owner:
        current_app.logger.error(
            f"User not found for loan overdue owner email: borrower={loan.borrower_id}, owner={loan.item.owner_id}"
        )
        return False

    from app.utils.messaging_queries import loan_conversation_url

    conversation_url = loan_conversation_url(loan, external=True)
    # Generate the extend loan URL for owners to extend the loan
    extend_url = url_for("main.extend_loan", loan_id=loan.id, _external=True)

    subject = f"Meutch - Your item {loan.item.name} is {days_overdue} day{'s' if days_overdue != 1 else ''} overdue"

    text_content = f"""
Hello {owner.first_name},

This is a notification that your loaned item is now overdue.

Item: {loan.item.name}
Borrower: {borrower.first_name} {borrower.last_name}
Due Date: {loan.end_date.strftime("%B %d, %Y")}
Days Overdue: {days_overdue}

If you need to coordinate the return, please reach out to them. Or you can extend the loan to give them more time:
{extend_url}

You can view the loan and message the borrower here:
{conversation_url}

Thank you for your patience.

Best regards,
The Meutch Team
    """.strip()

    # Create HTML content
    html_content = f"""
    <html>
    <body style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px;">
        <h2 style="color: #333;">Loaned Item Overdue</h2>

        <div style="background-color: #f8d7da; padding: 20px; border-radius: 8px; border-left: 4px solid #dc3545; margin: 20px 0;">
            <p style="margin: 0;"><strong>⚠️ Your loaned item is {days_overdue} day{"s" if days_overdue != 1 else ""} overdue</strong></p>
        </div>

        <div style="background-color: #f8f9fa; padding: 20px; border-radius: 8px; margin: 20px 0;">
            <p><strong>Item:</strong> {escape(loan.item.name)}</p>
            <p><strong>Borrower:</strong> {escape(borrower.first_name)} {escape(borrower.last_name)}</p>
            <p><strong>Due Date:</strong> {loan.end_date.strftime("%B %d, %Y")}</p>
            <p><strong>Days Overdue:</strong> <span style="color: #dc3545; font-weight: bold;">{days_overdue}</span></p>
        </div>

        <p style="color: #666; font-size: 14px;">
            If you need to coordinate the return, please reach out to them. Or you can extend the loan to give them more time.
        </p>

        <div style="text-align: center; margin: 20px 0; display:flex; gap:12px; justify-content:center;">
            <a href="{conversation_url}"
               style="background-color: #007bff; color: white; padding: 12px 20px; text-decoration: none; border-radius: 5px; display: inline-block;">
                View Loan
            </a>
            <a href="{extend_url}"
               style="background-color: #28a745; color: white; padding: 12px 20px; text-decoration: none; border-radius: 5px; display: inline-block;">
                Extend Loan
            </a>
        </div>

        <p style="color: #666; font-size: 14px;">
            Thank you for your patience.
        </p>

        <hr style="margin-top: 30px; border: none; border-top: 1px solid #ddd;">
        <p style="color: #999; font-size: 12px;">
            Best regards,<br>
            The Meutch Team
        </p>
    </body>
    </html>
    """

    return send_email(owner.email, subject, text_content, html_content)


_CATEGORY_LABELS = {
    "bug_report": "Bug Report",
    "feature_suggestion": "Feature Suggestion",
    "question": "Question",
    "other": "Other",
}


def send_contact_form_email(sender_user, category, message):
    """Send a contact form message to all active admin users.

    Args:
        sender_user: The authenticated user submitting the form.
        category: One of 'bug_report', 'feature_suggestion', 'question', 'other'.
        message: The message body from the contact form.

    Returns:
        True if at least one admin received the email, False otherwise.

    Raises:
        ValueError: If the category is not a known value.
    """
    from app.models import User  # Import here to avoid circular imports

    admins = User.query.filter_by(is_admin=True, is_deleted=False).all()

    if not admins:
        current_app.logger.warning(
            "No active admin users found to send contact form email from user %s",
            sender_user.id,
        )
        return False

    category_label = _CATEGORY_LABELS.get(category)
    if category_label is None:
        current_app.logger.error(
            "Unknown contact form category '%s' from user %s", category, sender_user.id
        )
        raise ValueError(
            f"Unknown contact form category '{category}'. "
            f"Valid categories are: bug_report, feature_suggestion, question, other"
        )

    subject = f"Meutch - {category_label} from {sender_user.first_name} {sender_user.last_name}"

    text_content = (
        f"You have received a new contact form submission on Meutch.\n\n"
        f"From: {sender_user.first_name} {sender_user.last_name}\n"
        f"Email: {sender_user.email}\n"
        f"Category: {category_label}\n\n"
        f"Message:\n{message}\n"
    )

    html_content = (
        f"<html>\n"
        f'<body style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px;">\n'
        f'    <h2 style="color: #333;">New Contact Form Submission</h2>\n\n'
        f'    <div style="background-color: #f8f9fa; padding: 20px; border-radius: 8px; margin: 20px 0;">\n'
        f"        <p><strong>From:</strong> {escape(sender_user.first_name)} {escape(sender_user.last_name)}</p>\n"
        f"        <p><strong>Email:</strong> {escape(sender_user.email)}</p>\n"
        f"        <p><strong>Category:</strong> {category_label}</p>\n"
        f"    </div>\n\n"
        f'    <div style="background-color: white; padding: 20px; border-left: 4px solid #007bff; margin: 20px 0;">\n'
        f"        <h3>Message:</h3>\n"
        f'        <p style="white-space: pre-line;">{linkify(message, br=False)}</p>\n'
        f"    </div>\n\n"
        f'    <hr style="margin-top: 30px; border: none; border-top: 1px solid #ddd;">\n'
        f'    <p style="color: #999; font-size: 12px;">\n'
        f"        Best regards,<br>\n"
        f"        The Meutch Team\n"
        f"    </p>\n"
        f"</body>\n"
        f"</html>\n"
    )

    success_count = 0
    for admin in admins:
        if send_email(admin.email, subject, text_content, html_content):
            success_count += 1
            current_app.logger.info(
                "Contact form email sent to admin %s from user %s", admin.id, sender_user.id
            )
        else:
            current_app.logger.error(
                "Failed to send contact form email to admin %s from user %s",
                admin.id,
                sender_user.id,
            )

    return success_count > 0


def _report_snapshot_text(snapshot):
    """Render a report's copy of the content as plain text."""
    if "messages" in snapshot:
        return "\n\n".join(
            f"{'[Reported] ' if message['reported'] else ''}"
            f"{message['sender_name']}: {message['body']}"
            for message in snapshot["messages"]
        )

    lines = []
    for key, value in snapshot.items():
        if isinstance(value, bool) or not value:
            continue
        text = "\n".join(value) if isinstance(value, list) else value
        lines.append(f"{key.replace('_', ' ').capitalize()}: {text}")
    return "\n".join(lines)


def send_report_notification_email(report):
    """Tell every moderator about a new report, except one who is the subject of it."""
    from app.models import User  # Import here to avoid circular imports

    recipients = [
        moderator
        for moderator in User.active_moderators()
        if moderator.id != report.reported_user_id
    ]
    if not recipients:
        current_app.logger.warning("Nobody to email about report %s", report.id)
        return

    target_label = "person" if report.target_type == report.TARGET_USER else report.target_type
    facts = [
        ("Reported", target_label),
        ("Reason", report.reason_label),
        ("From", f"{report.reporter.full_name} ({report.reporter.email})"),
    ]
    if report.reported_user is not None:
        facts.append(("About", f"{report.reported_user.full_name} ({report.reported_user.email})"))
    details = report.details or "None given."
    snapshot_text = _report_snapshot_text(report.snapshot)
    report_url = url_for("admin.report_detail", report_id=report.id, _external=True)

    subject = f"Meutch report: {report.reason_label}"
    text_content = (
        "\n".join(f"{label}: {value}" for label, value in facts)
        + f"\n\nDetails:\n{details}\n\nWhat was reported:\n{snapshot_text}\n"
        + f"\nReview it: {report_url}\n"
    )
    facts_html = "".join(
        f"<p><strong>{label}:</strong> {escape(value)}</p>\n" for label, value in facts
    )
    html_content = (
        '<html>\n<body style="font-family: Arial, sans-serif; max-width: 600px; '
        'margin: 0 auto; padding: 20px;">\n'
        '<h2 style="color: #333;">New report</h2>\n'
        f"{facts_html}"
        "<h3>Details</h3>\n"
        f'<p style="white-space: pre-line;">{escape(details)}</p>\n'
        "<h3>What was reported</h3>\n"
        f'<p style="white-space: pre-line;">{escape(snapshot_text)}</p>\n'
        f'<p><a href="{report_url}">Review this report</a></p>\n'
        "</body>\n</html>\n"
    )

    for moderator in recipients:
        if not send_email(moderator.email, subject, text_content, html_content):
            current_app.logger.error(
                "Failed to email admin %s about report %s", moderator.id, report.id
            )


def send_post_removed_email(author, post_title, reason):
    """Tell a member that an admin removed their post, and why."""
    terms_url = url_for("main.terms", _external=True)
    contact_url = url_for("main.contact", _external=True)
    subject = "Your post on Meutch was removed"
    text_content = (
        f"Hello {author.first_name},\n\n"
        f'An admin removed your post "{post_title}" from Meutch.\n\n'
        f"Reason: {reason}\n\n"
        f"You can read what's allowed on Meutch here: {terms_url}\n"
        f"If you think this was a mistake, contact us: {contact_url}\n"
    )
    html_content = (
        '<html>\n<body style="font-family: Arial, sans-serif; max-width: 600px; '
        'margin: 0 auto; padding: 20px;">\n'
        f"<p>Hello {escape(author.first_name)},</p>\n"
        f"<p>An admin removed your post <strong>{escape(post_title)}</strong> from Meutch.</p>\n"
        f'<p style="white-space: pre-line;">Reason: {escape(reason)}</p>\n'
        f'<p>You can read <a href="{terms_url}">what\'s allowed on Meutch</a>. If you think this '
        f'was a mistake, <a href="{contact_url}">contact us</a>.</p>\n'
        "</body>\n</html>\n"
    )
    return send_email(author.email, subject, text_content, html_content)
