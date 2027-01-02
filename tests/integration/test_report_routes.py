"""Integration tests for the web report form."""

from uuid import uuid4

import pytest

from app import db
from app.models import Report
from app.services import report_service
from app.utils.item_share import generate_item_share_token
from conftest import login_user
from tests.factories import (
    CircleFactory,
    ConversationFactory,
    ItemFactory,
    ItemRequestFactory,
    MessageFactory,
    UserFactory,
)


@pytest.fixture
def members(client, db_session):
    """A signed-in member and someone who shares a circle with them."""
    viewer, other = UserFactory(), UserFactory()
    circle = CircleFactory()
    circle.members.extend([viewer, other])
    db.session.commit()
    login_user(client, viewer.email)
    return viewer, other


def _url(target_type, target_id):
    return f"/report/{target_type}/{target_id}"


def _message(sender, recipient):
    conversation = ConversationFactory()
    message = MessageFactory(sender=sender, recipient=recipient, conversation=conversation)
    db.session.commit()
    return message


def test_login_required(client, db_session):
    response = client.get(_url("item", uuid4()))
    assert response.status_code == 302
    assert "/login" in response.location


def test_member_reports_an_item(client, members):
    viewer, other = members
    item = ItemFactory(owner=other)
    db.session.commit()

    response = client.post(
        _url("item", item.id),
        data={"reason": "scam", "details": "Not a real drill"},
        follow_redirects=True,
    )

    assert b"Thanks for telling us. An admin will take a look." in response.data
    report = Report.query.one()
    assert (report.reporter_id, report.reason, report.details) == (
        viewer.id,
        "scam",
        "Not a real drill",
    )


@pytest.mark.parametrize("reason", ["", "made_up"])
def test_a_valid_reason_is_required(client, members, reason):
    response = client.post(_url("user", members[1].id), data={"reason": reason})
    assert response.status_code == 200
    assert Report.query.count() == 0


def test_second_report_explains_instead_of_failing(client, members):
    url = _url("user", members[1].id)
    client.post(url, data={"reason": "spam"})
    response = client.post(url, data={"reason": "spam"}, follow_redirects=True)
    assert b"already reported this" in response.data
    assert Report.query.count() == 1


@pytest.mark.parametrize("target_type", ["item", "nonsense"])
def test_unknown_type_or_missing_target_is_404(client, members, target_type):
    assert client.get(_url(target_type, uuid4())).status_code == 404


def test_target_you_cannot_see_is_403(client, members):
    item = ItemFactory()
    db.session.commit()
    assert client.get(_url("item", item.id)).status_code == 403


def test_share_token_survives_the_form(client, members):
    item = ItemFactory()
    db.session.commit()
    token = generate_item_share_token(item)
    item_page = client.get(f"/item/{item.id}", query_string={"share_token": token})
    assert f"{_url('item', item.id)}?share_token=" in item_page.get_data(as_text=True)

    url = f"{_url('item', item.id)}?share_token={token}"
    assert client.get(url).status_code == 200
    client.post(url, data={"reason": "spam"})
    assert Report.query.count() == 1


def test_message_form_says_nearby_messages_are_shared(client, members):
    viewer, other = members
    notice = b"up to five messages before and after it"
    message = _message(other, viewer)
    assert notice in client.get(_url("message", message.id)).data
    assert notice not in client.get(_url("user", other.id)).data


def test_report_link_is_offered_on_others_content_but_not_your_own(client, members):
    viewer, other = members
    circle = CircleFactory()
    theirs, mine = ItemFactory(owner=other), ItemFactory(owner=viewer)
    their_request, my_request = ItemRequestFactory(user=other), ItemRequestFactory(user=viewer)
    conversation = ConversationFactory()
    received = MessageFactory(sender=other, recipient=viewer, conversation=conversation)
    sent = MessageFactory(sender=viewer, recipient=other, conversation=conversation)
    db.session.commit()

    def page(path):
        return client.get(path).get_data(as_text=True)

    assert _url("item", theirs.id) in page(f"/item/{theirs.id}")
    assert "/report/" not in page(f"/item/{mine.id}")
    assert _url("request", their_request.id) in page(f"/requests/{their_request.id}/detail")
    assert "/report/" not in page(f"/requests/{my_request.id}/detail")
    assert _url("user", other.id) in page(f"/user/{other.id}")
    assert _url("circle", circle.id) in page(f"/circles/{circle.id}")
    thread = page(f"/conversation/{conversation.id}")
    assert _url("message", received.id) in thread
    assert _url("message", sent.id) not in thread


def test_reports_are_limited_per_member(client, app, members, monkeypatch):
    monkeypatch.setitem(app.config, "REPORT_RATE_LIMIT", "1 per hour")
    url = _url("user", members[1].id)
    assert client.post(url, data={"reason": "spam"}).status_code == 302
    assert client.post(url, data={"reason": "spam"}).status_code == 429


def test_activity_page_hides_a_report_from_the_admin_it_is_about(client, db_session):
    reporter = UserFactory(first_name="Rae", last_name="Porter")
    reported_admin, other_admin = UserFactory(is_admin=True), UserFactory(is_admin=True)
    circle = CircleFactory()
    circle.members.extend([reporter, reported_admin])
    db.session.commit()
    report_service.create_report(reporter, Report.TARGET_USER, reported_admin, "spam")
    emails = reported_admin.email, other_admin.email

    login_user(client, emails[0])
    assert b"Rae Porter" not in client.get("/admin/activity").data

    client.get("/logout")
    login_user(client, emails[1])
    assert b"Rae Porter" in client.get("/admin/activity").data


def test_no_report_link_on_a_deleted_profile(client, db_session):
    admin, gone = UserFactory(is_admin=True), UserFactory(is_deleted=True)
    db.session.commit()
    login_user(client, admin.email)
    response = client.get(f"/user/{gone.id}")
    assert response.status_code == 200
    assert b"/report/" not in response.data
