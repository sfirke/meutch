"""Join decisions sent by the system account, and what that account is kept out of."""

from unittest.mock import patch

import pytest

from app import db
from app.cli import check_digest_sends_logic
from app.models import CircleJoinRequest, Conversation, Message, User, circle_members
from app.services import auth_service, circle_service, message_service, system_account
from app.services.exceptions import InvalidActionError
from app.utils.messaging_queries import build_inbox_summaries, get_or_create_conversation
from app.utils.profile_visibility import can_view_profile, viewable_profile_user_ids
from conftest import login_user
from tests.factories import CircleFactory, CircleJoinRequestFactory, UserFactory
from tests.integration.api_test_helpers import auth_headers, login_api_user
from tests.integration.test_mailgun_inbound_replies import SIGNING_KEY, mailgun_payload


@pytest.fixture
def ctx(app):
    with app.app_context():
        yield


def make_request(admin=None):
    admin = admin or UserFactory()
    circle = CircleFactory(circle_type="closed")
    db.session.flush()
    db.session.execute(
        circle_members.insert().values(user_id=admin.id, circle_id=circle.id, is_admin=True)
    )
    join_request = CircleJoinRequestFactory(circle=circle, user=UserFactory(), status="pending")
    db.session.commit()
    return circle, admin, join_request


def decide(action="reject"):
    """Have a circle admin decide a join request; return the admin, requester and message."""
    circle, admin, join_request = make_request()
    circle_service.handle_join_request(circle, join_request, admin, action)
    message = Message.query.filter_by(recipient_id=join_request.user_id).one()
    return admin, join_request.user, message


@pytest.mark.usefixtures("ctx")
class TestJoinDecision:
    @pytest.mark.parametrize("action,decision", [("approve", "approved"), ("reject", "denied")])
    def test_message_names_the_circle_admins_as_the_deciders(self, action, decision):
        _, _, message = decide(action)

        assert message.sender_id == system_account.SYSTEM_USER_ID
        assert (
            message.body
            == f"The admins of '{message.conversation.circle.name}' have {decision} your request to join."
        )

    def test_email_names_the_circle_admins_but_not_who_decided(self):
        circle, admin, join_request = make_request(admin=UserFactory(first_name="Zebulon"))
        with patch("app.utils.email.send_email") as send_email:
            circle_service.handle_join_request(circle, join_request, admin, "reject")

        _, _, text, html = send_email.call_args.args
        for body in (text, html):
            assert "The admins of the circle" in body
            assert "Zebulon" not in body

    def test_rejection_does_not_connect_admin_and_requester(self):
        admin, requester, _ = decide("reject")

        assert not requester.has_conversation_with(admin)
        assert not can_view_profile(requester, admin)
        assert not can_view_profile(admin, requester)
        assert build_inbox_summaries(admin.id, include_archived=True) == []

    def test_records_who_decided(self):
        admin, requester, _ = decide("reject")

        join_request = CircleJoinRequest.query.filter_by(user_id=requester.id).one()
        assert join_request.decided_by_id == admin.id
        assert join_request.decided_at is not None

    def test_decisions_share_one_account(self):
        decide("approve")
        decide("reject")

        assert User.query.filter_by(is_system=True).count() == 1

    def test_invalid_action_leaves_nothing_behind(self):
        circle, admin, join_request = make_request()

        with pytest.raises(InvalidActionError):
            circle_service.handle_join_request(circle, join_request, admin, "maybe")

        assert join_request.status == "pending"
        assert Conversation.query.filter_by(context_id=circle.id).count() == 0


@pytest.mark.usefixtures("ctx")
class TestNoReplies:
    def test_web_reply_is_refused(self, client):
        _, requester, message = decide()
        login_user(client, requester.email)

        response = client.post(
            f"/conversation/{message.conversation_id}",
            data={"body": "Why?"},
            follow_redirects=True,
        )

        assert response.status_code == 200
        assert b"This is an automated message" in response.data
        assert Message.query.count() == 1

    def test_api_reports_and_refuses_replies(self, client):
        admin, requester, message = decide()
        headers = auth_headers(login_api_user(client, requester.email))

        thread = client.get(f"/api/v1/messages/{message.id}", headers=headers)
        reply = client.post(
            f"/api/v1/messages/{message.id}/reply", json={"body": "Why?"}, headers=headers
        )

        assert thread.get_json()["can_reply"] is False
        assert str(admin.id) not in thread.get_data(as_text=True)
        assert reply.status_code == 400
        assert Message.query.count() == 1

    def test_email_reply_is_refused(self, client, app):
        app.config["MAILGUN_WEBHOOK_SIGNING_KEY"] = SIGNING_KEY
        _, requester, message = decide()

        response = client.post(
            "/webhooks/mailgun/messages",
            data=mailgun_payload(message.id, sender=requester.email),
        )

        assert response.status_code == 406
        assert Message.query.count() == 1

    def test_only_system_messages_are_labeled_automated(self, client):
        admin, requester, message = decide()
        conversation = get_or_create_conversation(
            "circle", message.conversation.context_id, admin.id, requester.id
        )
        message_service.create_message(
            admin.id, requester.id, "Hello", conversation_id=conversation.id, notify=False
        )
        login_user(client, requester.email)

        inbox = client.get("/messages").get_data(as_text=True)
        system_thread = client.get(f"/conversation/{message.conversation_id}").get_data(
            as_text=True
        )
        member_thread = client.get(f"/conversation/{conversation.id}").get_data(as_text=True)

        assert inbox.count("Automated message") == 1
        assert "Automated message" in system_thread
        assert "Automated message" not in member_thread

    def test_api_marks_the_sender_as_a_system_account(self, client):
        _, requester, message = decide()
        token = login_api_user(client, requester.email)

        response = client.get(f"/api/v1/messages/{message.id}", headers=auth_headers(token))

        other_user = response.get_json()["other_user"]
        assert other_user["is_system"] is True
        assert other_user["full_name"] == "Meutch"

    def test_notification_email_has_no_reply_address(self):
        circle, _, join_request = make_request()
        conversation = system_account.open_system_conversation(
            join_request.user_id, "circle", circle.id
        )
        with patch("app.utils.email.send_email") as send_email:
            system_account.send_system_message(conversation, join_request.user_id, "Hello")

        assert send_email.call_args.kwargs["reply_to"] is None
        assert "Reply to this email" not in send_email.call_args.args[2]


@pytest.mark.usefixtures("ctx")
class TestSystemAccountIsNotAMember:
    def test_cannot_sign_in_or_reset_password(self):
        user = system_account.get_system_user()
        user.set_password("known-password")
        user.email_confirmed = True
        db.session.commit()

        result = auth_service.authenticate_user(user.email, "known-password")
        with patch("app.services.auth_service.send_password_reset_email") as send_reset:
            auth_service.request_password_reset(user.email)

        assert result.status == auth_service.LOGIN_STATUS_INVALID_CREDENTIALS
        send_reset.assert_not_called()

    def test_has_no_viewable_profile(self, client):
        _, requester, _ = decide()
        system_user = system_account.get_system_user()
        site_admin = UserFactory(is_admin=True)
        db.session.commit()

        for viewer in (requester, site_admin):
            assert not can_view_profile(viewer, system_user)
            assert viewable_profile_user_ids(viewer, [system_user.id]) == set()

        login_user(client, site_admin.email)
        assert client.get(f"/user/{system_user.id}").status_code == 404

    def test_is_left_out_of_admin_and_digests(self, client):
        site_admin = UserFactory(is_admin=True)
        system_user = system_account.get_system_user()
        db.session.commit()
        login_user(client, site_admin.email)

        dashboard = client.get("/admin/")
        promote = client.post(f"/admin/users/{system_user.id}/promote")

        assert dashboard.status_code == 200
        assert system_user.email.encode() not in dashboard.data
        assert promote.status_code == 404
        assert check_digest_sends_logic()["total_users"] == 1
