"""The optional message a circle admin can send when rejecting a join request."""

from unittest.mock import patch

import pytest

from app import db
from app.models import CircleJoinRequest, Message
from conftest import login_user
from tests.integration.api_test_helpers import auth_headers, login_api_user
from tests.integration.test_system_account import make_request

NOTE = "We're <b>only</b> the 400 block.\nWhy not start one for yours?"


@pytest.fixture(autouse=True)
def send_email(app):
    with app.app_context(), patch("app.utils.email.send_email") as mock:
        yield mock


def message_to(join_request):
    return Message.query.filter_by(recipient_id=join_request.user_id).one().body


def reload(join_request):
    db.session.expire_all()
    return db.session.get(CircleJoinRequest, join_request.id)


class TestWebRejection:
    def reject(self, client, admin, join_request, data):
        login_user(client, admin.email)
        return client.post(
            f"/circles/{join_request.circle_id}/request/{join_request.id}/reject", data=data
        )

    def test_message_reaches_the_requester(self, client, send_email):
        _, admin, join_request = make_request()

        self.reject(client, admin, join_request, {"message": f"  {NOTE}  "})

        assert reload(join_request).status == "rejected"
        assert message_to(join_request).endswith(f"Message from the circle's admins:\n{NOTE}")
        _, _, text, html = send_email.call_args.args
        assert NOTE in text
        assert "&lt;b&gt;only&lt;/b&gt;" in html
        assert "<b>only</b>" not in html

    @pytest.mark.parametrize("data", [{}, {"message": "   "}])
    def test_message_is_optional(self, client, send_email, data):
        _, admin, join_request = make_request()

        self.reject(client, admin, join_request, data)

        assert reload(join_request).status == "rejected"
        assert message_to(join_request).endswith("have denied your request to join.")
        assert "Message from" not in send_email.call_args.args[2]

    def test_line_breaks_count_once_toward_the_limit(self, client):
        _, admin, join_request = make_request()

        self.reject(client, admin, join_request, {"message": "x" * 249 + "\r\n\r\n" + "x" * 249})

        assert reload(join_request).decision_message == "x" * 249 + "\n\n" + "x" * 249

    def test_too_long_message_leaves_the_request_pending(self, client, send_email):
        _, admin, join_request = make_request()

        self.reject(client, admin, join_request, {"message": "x" * 501})

        assert reload(join_request).status == "pending"
        send_email.assert_not_called()


class TestApiRejection:
    def reject(self, client, admin, join_request, **kwargs):
        return client.post(
            f"/api/v1/circles/{join_request.circle_id}/join-requests/{join_request.id}/reject",
            headers=auth_headers(login_api_user(client, admin.email)),
            **kwargs,
        )

    def test_accepts_a_message(self, client):
        _, admin, join_request = make_request()

        response = self.reject(client, admin, join_request, json={"message": NOTE})

        assert response.status_code == 200
        assert message_to(join_request).endswith(NOTE)

    def test_body_is_optional(self, client):
        _, admin, join_request = make_request()

        response = self.reject(client, admin, join_request)

        assert response.status_code == 200
        assert message_to(join_request).endswith("have denied your request to join.")

    def test_refuses_a_long_message(self, client):
        _, admin, join_request = make_request()

        response = self.reject(client, admin, join_request, json={"message": "x" * 501})

        assert response.status_code == 422
        assert reload(join_request).status == "pending"
