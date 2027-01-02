"""Integration tests for the admin Reports page."""

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest

from app import db
from app.models import Item, Report
from app.services import item_service, report_service
from app.services.exceptions import AuthorizationError, ConflictError
from conftest import login_user
from tests.factories import (
    CircleFactory,
    ItemFactory,
    LoanRequestFactory,
    ReportFactory,
    UserFactory,
)


@pytest.fixture
def admin(client, db_session):
    user = UserFactory(is_admin=True)
    db.session.commit()
    login_user(client, user.email)
    return user


def _page(client, path="/admin/reports"):
    response = client.get(path)
    assert response.status_code == 200
    return response.get_data(as_text=True)


def test_non_admins_are_refused(client, db_session):
    report, member = ReportFactory(), UserFactory()
    db.session.commit()
    login_user(client, member.email)

    assert client.get("/admin/reports").status_code == 403
    assert client.get(f"/admin/reports/{report.id}").status_code == 403
    assert client.post(f"/admin/reports/{report.id}/resolve").status_code == 403


def test_open_reports_come_first_then_newest(client, admin):
    now = datetime.now(UTC)
    resolved = ReportFactory(status=Report.STATUS_RESOLVED, created_at=now)
    older = ReportFactory(created_at=now - timedelta(days=3))
    newer = ReportFactory(created_at=now - timedelta(days=1))
    db.session.commit()

    content = _page(client)
    positions = [content.index(str(report.id)) for report in (newer, older, resolved)]
    assert positions == sorted(positions)


def test_circle_reports_are_listed(client, admin):
    circle = CircleFactory(name="Bad circle")
    report = report_service.create_report(UserFactory(), Report.TARGET_CIRCLE, circle, "spam")
    assert str(report.id) in _page(client)
    assert "Bad circle" in _page(client, f"/admin/reports/{report.id}")


def test_reported_admin_cannot_see_or_resolve_their_report(client, admin):
    report = ReportFactory(item=ItemFactory(owner=admin))
    db.session.commit()
    path = f"/admin/reports/{report.id}"

    assert str(report.id) not in _page(client)
    assert report_service.count_open_reports(admin) == 0
    assert client.get(path).status_code == 404
    assert client.post(f"{path}/resolve", data={"outcome": "no_action"}).status_code == 404
    assert report.status == Report.STATUS_OPEN
    with pytest.raises(AuthorizationError):
        report_service.resolve_report(report, admin, Report.OUTCOME_NO_ACTION)


def test_detail_still_shows_the_copy_after_the_author_deletes_the_post(client, admin):
    item = ItemFactory(name="Deleted evidence")
    report = report_service.create_report(UserFactory(), Report.TARGET_ITEM, item, "spam")
    item_service.delete_item(item, item.owner)

    content = _page(client, f"/admin/reports/{report.id}")
    assert "Deleted evidence" in content
    assert "The original has been deleted." in content


def test_detail_lists_other_reports_about_the_same_person(client, admin):
    owner = UserFactory()
    report, earlier = (ReportFactory(item=ItemFactory(owner=owner)) for _ in range(2))
    unrelated = ReportFactory()
    db.session.commit()

    content = _page(client, f"/admin/reports/{report.id}")
    assert str(earlier.id) in content
    assert str(unrelated.id) not in content


def test_resolving_records_outcome_note_who_and_when(client, admin):
    report = ReportFactory()
    db.session.commit()

    client.post(
        f"/admin/reports/{report.id}/resolve",
        data={"outcome": "no_action", "note": "A joke between friends"},
    )

    db.session.refresh(report)
    assert report.status == Report.STATUS_RESOLVED
    assert report.outcome == Report.OUTCOME_NO_ACTION
    assert report.resolution_note == "A joke between friends"
    assert report.resolved_by_id == admin.id
    assert report.resolved_at is not None


def test_resolving_twice_keeps_the_first_outcome(client, admin):
    report = ReportFactory()
    db.session.commit()
    report_service.resolve_report(report, admin, Report.OUTCOME_NO_ACTION)

    with pytest.raises(ConflictError):
        report_service.resolve_report(report, admin, Report.OUTCOME_ACTION_TAKEN)
    assert report.outcome == Report.OUTCOME_NO_ACTION


def test_reported_admin_does_not_see_the_resolution_on_the_activity_page(client, admin):
    resolver = UserFactory(is_admin=True, first_name="Resolving", last_name="Admin")
    report = ReportFactory(item=ItemFactory(owner=admin))
    db.session.commit()
    report_service.resolve_report(report, resolver, Report.OUTCOME_NO_ACTION)

    assert "Resolving Admin" not in _page(client, "/admin/activity")


def test_report_email_links_to_the_report(admin):
    with patch("app.utils.email.send_email", return_value=True) as send_email:
        report = report_service.create_report(
            UserFactory(), Report.TARGET_ITEM, ItemFactory(), "spam"
        )
    _, _, text, html = send_email.call_args.args
    assert f"/admin/reports/{report.id}" in text
    assert f"/admin/reports/{report.id}" in html


def test_remove_post_requires_a_reason(client, admin):
    report = ReportFactory()
    db.session.commit()
    path = f"/admin/reports/{report.id}/remove-post"

    assert client.post(path, data={"reason": " "}).status_code == 200
    assert db.session.get(Item, report.target_id) is not None

    response = client.post(path, data={"reason": "Not allowed"}, follow_redirects=True)
    assert b"The post has been removed." in response.data
    assert db.session.get(Item, report.target_id) is None


def test_removal_is_offered_only_while_there_is_a_post_to_remove(client, admin):
    person = UserFactory()
    about_person = ReportFactory(
        reported_user=person, target_type=Report.TARGET_USER, target_id=person.id
    )
    about_item = ReportFactory()
    on_loan = ReportFactory()
    LoanRequestFactory(item=db.session.get(Item, on_loan.target_id), status="approved")
    db.session.commit()

    assert "remove-post" in _page(client, f"/admin/reports/{about_item.id}")
    assert "remove-post" not in _page(client, f"/admin/reports/{on_loan.id}")
    assert "remove-post" not in _page(client, f"/admin/reports/{about_person.id}")
    report_service.resolve_report(about_item, admin, Report.OUTCOME_NO_ACTION)
    assert "remove-post" not in _page(client, f"/admin/reports/{about_item.id}")


def test_site_admin_can_open_the_edit_page_of_a_circle_they_are_not_in(client, admin):
    circle = CircleFactory()
    db.session.commit()
    edit_path = f"/circles/{circle.id}/edit"

    assert edit_path in _page(client, f"/circles/{circle.id}")
    _page(client, edit_path)
