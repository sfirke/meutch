"""Integration tests for reporting through the API."""

from uuid import uuid4

import pytest

from app import db
from app.models import Report
from app.utils.item_share import generate_item_share_token
from tests.factories import CircleFactory, ItemFactory, MessageFactory, UserFactory

from .api_test_helpers import auth_headers, login_api_user


@pytest.fixture
def members(db_session):
    reporter, other = UserFactory(email_confirmed=True), UserFactory()
    circle = CircleFactory()
    circle.members.extend([reporter, other])
    db.session.commit()
    return reporter, other


@pytest.fixture
def send(client, members):
    """Send a report as the first member."""
    headers = auth_headers(login_api_user(client, members[0].email))

    def _send(target_type, target_id, reason="spam", **extra):
        body = {"target_type": target_type, "target_id": str(target_id), "reason": reason, **extra}
        return client.post("/api/v1/reports", json=body, headers=headers)

    return _send


def test_requires_a_token(client):
    assert client.post("/api/v1/reports", json={}).status_code == 401


def test_member_reports_a_message(members, send):
    reporter, other = members
    message = MessageFactory(sender=other, recipient=reporter)
    db.session.commit()

    response = send("message", message.id, details="Rude")

    assert response.status_code == 201
    report = Report.query.one()
    payload = response.get_json()["report"]
    assert set(payload) == {"id", "target_type", "target_id", "reason", "status", "created_at"}
    assert payload["id"] == str(report.id)
    assert payload["target_id"] == str(message.id)
    assert payload["status"] == "open"
    assert (report.reporter_id, report.details) == (reporter.id, "Rude")


@pytest.mark.parametrize(
    "field, value", [("reason", "made_up"), ("target_type", "nonsense"), ("details", "x" * 2001)]
)
def test_invalid_field_is_a_validation_error(members, send, field, value):
    body = {"target_type": "user", "reason": "spam", field: value}
    response = send(body.pop("target_type"), members[1].id, **body)
    assert response.status_code == 422
    error = response.get_json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert field in error["details"]


def test_missing_target_is_404(send):
    assert send("item", uuid4()).status_code == 404


def test_share_token_opens_an_item_you_could_not_otherwise_report(send):
    item = ItemFactory()
    db.session.commit()
    assert send("item", item.id).status_code == 403
    assert send("item", item.id, share_token=generate_item_share_token(item)).status_code == 201


def test_duplicate_is_409(members, send):
    send("user", members[1].id)
    assert send("user", members[1].id).status_code == 409
