"""Push notification registration, sending and receipts."""

from datetime import UTC, date, datetime, timedelta
from unittest.mock import Mock, patch

import pytest
import requests
from sqlalchemy import insert

from app import db
from app.cli import check_loan_reminders_logic
from app.models import ApiTokenFamily, PushDevice, PushTicket, circle_members
from app.services import (
    account_service,
    api_token_service,
    circle_service,
    message_service,
    push_service,
)
from tests.factories import (
    CircleFactory,
    ConversationFactory,
    ItemFactory,
    LoanRequestFactory,
    UserFactory,
)
from tests.integration.api_test_helpers import auth_headers, login_api_user

TOKEN = "ExponentPushToken[test-device-1]"
OTHER_TOKEN = "ExponentPushToken[test-device-2]"
URL = "/api/v1/me/push-device"


def expo_response(data):
    return Mock(json=Mock(return_value={"data": data}), raise_for_status=Mock())


@pytest.fixture
def expo(app):
    """Turn push on, with every notification accepted by a stand-in for Expo."""

    def accept(url, *, json, **kwargs):
        return expo_response([{"status": "ok", "id": f"ticket-{m['to']}"} for m in json])

    with (
        patch.dict(app.config, {"EXPO_ACCESS_TOKEN": "test-expo-token", "EMAIL_ALLOWLIST": None}),
        patch("app.services.push_service.requests.post", side_effect=accept) as post,
    ):
        yield post


@pytest.fixture
def email():
    with patch("app.utils.email.send_email", return_value=True) as send_email:
        yield send_email


def add_device(user, token=TOKEN):
    db.session.commit()
    api_token_service.issue_token_bundle(user)
    family = ApiTokenFamily.query.filter_by(user_id=user.id).one()
    push_service.register_device(user, family.id, token, "android")
    return family


def send_message(sender, recipient, body="A private note"):
    item = ItemFactory(owner=recipient, name="Ladder")
    db.session.commit()
    conversation = ConversationFactory(context_type="item", context_id=item.id)
    db.session.commit()
    return message_service.create_message(
        sender.id, recipient.id, body, conversation_id=conversation.id
    )


class TestRegistration:
    def register(self, client, access_token, token=TOKEN, platform="ios"):
        return client.put(
            URL, headers=auth_headers(access_token), json={"token": token, "platform": platform}
        )

    def test_register_replace_and_unregister(self, client, app):
        with app.app_context():
            user = UserFactory(email_confirmed=True)
            db.session.commit()
            access_token = login_api_user(client, user.email)

            assert self.register(client, access_token).get_json() == {"registered": True}
            assert self.register(client, access_token, OTHER_TOKEN).status_code == 200
            assert [d.token for d in PushDevice.query.all()] == [OTHER_TOKEN]

            response = client.delete(URL, headers=auth_headers(access_token))
            assert response.get_json() == {"registered": False}
            assert PushDevice.query.count() == 0

    def test_next_person_on_the_phone_takes_over_its_token(self, client, app):
        with app.app_context():
            first, second = UserFactory(email_confirmed=True), UserFactory(email_confirmed=True)
            db.session.commit()
            self.register(client, login_api_user(client, first.email))
            self.register(client, login_api_user(client, second.email))

            assert PushDevice.query.one().user_id == second.id

    @pytest.mark.parametrize(
        "payload",
        [
            {"token": "https://example.com", "platform": "ios"},
            {"token": "ExponentPushToken[a b]", "platform": "ios"},
            {"token": TOKEN, "platform": "web"},
            {},
        ],
    )
    def test_rejects_invalid_payloads(self, client, app, payload):
        with app.app_context():
            user = UserFactory(email_confirmed=True)
            db.session.commit()
            access_token = login_api_user(client, user.email)
            response = client.put(URL, headers=auth_headers(access_token), json=payload)

            assert response.status_code in (400, 422)
            assert PushDevice.query.count() == 0

    def test_requires_sign_in(self, client):
        assert client.put(URL, json={"token": TOKEN, "platform": "ios"}).status_code == 401
        assert client.delete(URL).status_code == 401


class TestMessages:
    def test_push_names_sender_and_item_but_not_the_message(self, app, expo, email):
        with app.app_context():
            sender = UserFactory(first_name="Ana", last_name="Lopez")
            recipient = UserFactory()
            add_device(recipient)
            message = send_message(sender, recipient)

            (sent,) = expo.call_args.kwargs["json"]
            assert sent["to"] == TOKEN
            assert sent["title"] == "Ana Lopez"
            assert sent["body"] == "New message about Ladder"
            assert sent["data"] == {"type": "message", "message_id": str(message.id)}
            assert "private note" not in str(sent)
            assert expo.call_args.kwargs["headers"] == {"Authorization": "Bearer test-expo-token"}
            assert PushTicket.query.one().token == TOKEN
            email.assert_called_once()

    def test_loan_request_push_says_what_it_is(self, app, expo, email):
        with app.app_context():
            loan = LoanRequestFactory(status="pending")
            add_device(loan.item.owner)
            conversation = ConversationFactory(context_type="item", context_id=loan.item.id)
            db.session.commit()
            message_service.create_message(
                loan.borrower_id,
                loan.item.owner_id,
                "May I?",
                conversation_id=conversation.id,
                loan_request_id=loan.id,
            )

            (sent,) = expo.call_args.kwargs["json"]
            assert sent["body"] == f"Loan request: {loan.item.name}"

    def test_push_replaces_email_when_chosen(self, app, expo, email):
        with app.app_context():
            recipient = UserFactory(push_replaces_email=True)
            add_device(recipient)
            send_message(UserFactory(), recipient)

            email.assert_not_called()

    def test_email_still_goes_out_without_a_device(self, app, expo, email):
        with app.app_context():
            send_message(UserFactory(), UserFactory(push_replaces_email=True))

            expo.assert_not_called()
            email.assert_called_once()

    def test_email_still_goes_out_when_expo_is_down(self, app, expo, email):
        with app.app_context():
            recipient = UserFactory(push_replaces_email=True)
            add_device(recipient)
            expo.side_effect = requests.Timeout()
            message = send_message(UserFactory(), recipient)

            assert message.id is not None
            email.assert_called_once()

    def test_unregistered_device_is_removed_and_email_sent(self, app, expo, email):
        with app.app_context():
            recipient = UserFactory(push_replaces_email=True)
            add_device(recipient)
            expo.side_effect = None
            expo.return_value = expo_response(
                [{"status": "error", "details": {"error": "DeviceNotRegistered"}}]
            )
            send_message(UserFactory(), recipient)

            assert PushDevice.query.count() == 0
            email.assert_called_once()

    def test_off_without_an_access_token(self, app, expo, email):
        with app.app_context():
            app.config["EXPO_ACCESS_TOKEN"] = None
            recipient = UserFactory()
            add_device(recipient)
            send_message(UserFactory(), recipient)

            expo.assert_not_called()

    def test_allowlist_limits_who_gets_a_push(self, app, expo, email):
        with app.app_context():
            recipient = UserFactory()
            add_device(recipient)
            with patch.dict(app.config, {"EMAIL_ALLOWLIST": ["someone@example.com"]}):
                send_message(UserFactory(), recipient)
            expo.assert_not_called()

            with patch.dict(app.config, {"EMAIL_ALLOWLIST": [recipient.email.lower()]}):
                send_message(UserFactory(), recipient)
            expo.assert_called_once()


class TestEndedSessions:
    def test_logout_stops_notifications(self, client, app, expo, email):
        with app.app_context():
            recipient = UserFactory(email_confirmed=True)
            db.session.commit()
            headers = auth_headers(login_api_user(client, recipient.email))
            client.put(URL, headers=headers, json={"token": TOKEN, "platform": "ios"})
            client.post("/api/v1/auth/logout", headers=headers)
            send_message(UserFactory(), recipient)

            expo.assert_not_called()

    def test_account_deletion_and_expiry_stop_notifications(self, app, expo, email):
        with app.app_context():
            deleted, expired = UserFactory(), UserFactory()
            add_device(deleted)
            family = add_device(expired, OTHER_TOKEN)
            account_service.delete_user_account(deleted)
            family.current_refresh_expires_at = datetime.now(UTC) - timedelta(minutes=1)
            db.session.commit()
            send_message(UserFactory(), deleted)
            send_message(UserFactory(), expired)
            expo.assert_not_called()

            push_service.check_receipts()
            assert PushDevice.query.count() == 0


class TestCircles:
    def test_join_request_and_decision(self, app, expo, email):
        with app.app_context():
            admin = UserFactory(push_replaces_email=True)
            other_admin, requester = UserFactory(), UserFactory()
            circle = CircleFactory(circle_type="closed")
            db.session.commit()
            for user in (admin, other_admin):
                db.session.execute(
                    insert(circle_members).values(
                        user_id=user.id, circle_id=circle.id, is_admin=True
                    )
                )
            add_device(admin)

            join_request = circle_service.join_circle(circle, requester, "Hello from next door")
            (sent,) = expo.call_args.kwargs["json"]
            assert sent["title"] == circle.name
            assert sent["body"] == f"{requester.full_name} asked to join"
            assert sent["data"] == {"type": "circle", "circle_id": str(circle.id)}
            assert [call.args[0] for call in email.call_args_list] == [other_admin.email]

            add_device(requester, OTHER_TOKEN)
            circle_service.handle_join_request(circle, join_request, admin, "approve")
            (sent,) = expo.call_args.kwargs["json"]
            assert sent["to"] == OTHER_TOKEN
            assert sent["body"] == "Your request to join was approved"
            assert sent["data"]["type"] == "message"


class TestLoanReminders:
    @pytest.mark.parametrize(
        "days,borrower_body,owner_body",
        [
            (3, "Due back in 3 days", None),
            (0, "Due back today", "Due back to you today"),
            (-1, "1 day overdue", "Your item is 1 day overdue"),
        ],
    )
    def test_reminders(self, app, expo, email, days, borrower_body, owner_body):
        with app.app_context():
            today = date(2026, 3, 14)
            loan = LoanRequestFactory(status="approved", end_date=today + timedelta(days=days))
            add_device(loan.borrower)
            add_device(loan.item.owner, OTHER_TOKEN)
            check_loan_reminders_logic(today=today)

            sent = {
                m["to"]: (m["body"], m["data"])
                for call in expo.call_args_list
                for m in call.kwargs["json"]
            }
            data = {"type": "loan", "loan_id": str(loan.id)}
            expected = {TOKEN: (borrower_body, data)}
            if owner_body:
                expected[OTHER_TOKEN] = (owner_body, data)
            assert sent == expected


class TestReceipts:
    def test_removes_gone_devices_and_keeps_unfinished_tickets(self, app, expo):
        with app.app_context():
            add_device(UserFactory())
            add_device(UserFactory(), OTHER_TOKEN)
            now = datetime.now(UTC)
            old = (now - timedelta(minutes=20)).replace(tzinfo=None)
            PushDevice.query.update({"created_at": old - timedelta(days=1)})
            db.session.add_all(
                [
                    PushTicket(id="gone", token=TOKEN, created_at=old),
                    PushTicket(id="fine", token=OTHER_TOKEN, created_at=old),
                    PushTicket(id="no-receipt-yet", token=OTHER_TOKEN, created_at=old),
                    PushTicket(id="recent", token=OTHER_TOKEN, created_at=now),
                    PushTicket(id="ancient", token=TOKEN, created_at=old - timedelta(days=2)),
                ]
            )
            db.session.commit()
            expo.side_effect = None
            expo.return_value = expo_response(
                {
                    "gone": {"status": "error", "details": {"error": "DeviceNotRegistered"}},
                    "fine": {"status": "ok"},
                }
            )

            stats = push_service.check_receipts(now)

            assert stats == {"checked": 2, "devices_removed": 1, "errors": 1}
            assert set(expo.call_args.kwargs["json"]["ids"]) == {"gone", "fine", "no-receipt-yet"}
            assert {t.id for t in PushTicket.query.all()} == {"no-receipt-yet", "recent"}
            assert PushDevice.query.one().token == OTHER_TOKEN

    def test_old_receipt_keeps_a_device_registered_since(self, app, expo):
        with app.app_context():
            user = UserFactory()
            family = add_device(user)
            now = datetime.now(UTC)
            sent_at = (now - timedelta(minutes=20)).replace(tzinfo=None)
            PushDevice.query.update({"created_at": sent_at - timedelta(days=1)})
            db.session.add(PushTicket(id="gone", token=TOKEN, created_at=sent_at))
            push_service.register_device(user, family.id, TOKEN, "android")
            expo.side_effect = None
            expo.return_value = expo_response(
                {"gone": {"status": "error", "details": {"error": "DeviceNotRegistered"}}}
            )

            assert push_service.check_receipts(now)["devices_removed"] == 0
            assert PushDevice.query.one().token == TOKEN

    def test_command_does_nothing_when_push_is_off(self, app):
        result = app.test_cli_runner().invoke(args=["push", "check-receipts"])
        assert "Push notifications are off" in result.output


def test_settings_update_requires_push_replaces_email(client, app):
    with app.app_context():
        user = UserFactory(email_confirmed=True)
        db.session.commit()
        headers = auth_headers(login_api_user(client, user.email))
    settings = client.get("/api/v1/me/settings", headers=headers).get_json()["settings"]

    settings["push_replaces_email"] = True
    response = client.patch("/api/v1/me/settings", headers=headers, json=settings)
    assert response.get_json()["settings"]["push_replaces_email"] is True

    del settings["push_replaces_email"]
    response = client.patch("/api/v1/me/settings", headers=headers, json=settings)
    assert response.status_code == 422
    assert "push_replaces_email" in response.get_json()["error"]["details"]
