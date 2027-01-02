from unittest.mock import patch

import pytest

from app import db
from app.models import AdminAction, Item, Report
from app.services import moderation_service
from app.services.exceptions import AuthorizationError, ConflictError, InvalidActionError
from tests.factories import (
    ItemFactory,
    ItemRequestFactory,
    LoanRequestFactory,
    ReportFactory,
    UserFactory,
)


@pytest.fixture
def admin(db_session):
    return UserFactory(is_admin=True)


def _request_report(**kwargs):
    item_request = ItemRequestFactory(title="Bad ask", **kwargs)
    report = ReportFactory(
        reported_user=item_request.user,
        target_type=Report.TARGET_REQUEST,
        target_id=item_request.id,
        snapshot={"title": "Bad ask", "description": None},
    )
    return item_request, report


def test_removing_an_item_deletes_it_and_records_it(admin):
    item = ItemFactory(name="Bad drill")
    owner, report = item.owner, ReportFactory(item=item)
    db.session.commit()

    moderation_service.remove_reported_post(report, admin, "Not allowed")

    assert db.session.get(Item, report.target_id) is None
    action = AdminAction.query.one()
    assert (action.action_type, action.target_user_id, action.admin_user_id) == (
        "remove_item",
        owner.id,
        admin.id,
    )
    assert action.details == {
        "target_name": owner.full_name,
        "post_title": "Bad drill",
        "reason": "Not allowed",
        "report_id": str(report.id),
    }


def test_removing_a_request_hides_it(admin):
    item_request, report = _request_report()
    db.session.commit()

    moderation_service.remove_reported_post(report, admin, "Not allowed")

    assert item_request.status == "deleted"
    assert AdminAction.query.one().action_type == "remove_request"


def test_removal_resolves_every_open_report_on_that_post(admin):
    item = ItemFactory()
    reports = [ReportFactory(item=item) for _ in range(2)]
    unrelated = ReportFactory()
    db.session.commit()

    moderation_service.remove_reported_post(reports[0], admin, "Not allowed")

    for report in reports:
        assert report.status == Report.STATUS_RESOLVED
        assert report.outcome == Report.OUTCOME_ACTION_TAKEN
        assert report.resolved_by_id == admin.id
    assert unrelated.status == Report.STATUS_OPEN


def test_item_on_loan_is_not_removed(admin):
    item = ItemFactory()
    LoanRequestFactory(item=item, status="approved")
    report = ReportFactory(item=item)
    db.session.commit()

    with pytest.raises(ConflictError):
        moderation_service.remove_reported_post(report, admin, "Not allowed")
    db.session.rollback()

    assert db.session.get(Item, report.target_id) is not None
    assert report.status == Report.STATUS_OPEN
    assert AdminAction.query.count() == 0


def test_cannot_remove_your_own_reported_post(admin):
    report = ReportFactory(item=ItemFactory(owner=admin))
    db.session.commit()
    with pytest.raises(AuthorizationError):
        moderation_service.remove_reported_post(report, admin, "Not allowed")


def test_only_posts_that_still_exist_can_be_removed(admin):
    person = UserFactory()
    about_person = ReportFactory(
        reported_user=person, target_type=Report.TARGET_USER, target_id=person.id
    )
    _, already_gone = _request_report(status="deleted")
    db.session.commit()

    for report in (about_person, already_gone):
        with pytest.raises(InvalidActionError):
            moderation_service.remove_reported_post(report, admin, "Not allowed")


def test_author_email_gives_the_reason_and_not_the_reporter(admin):
    item = ItemFactory(name="Bad drill")
    owner_email = item.owner.email
    report = ReportFactory(item=item, reporter__first_name="Rae", reporter__last_name="Porter")
    db.session.commit()

    with patch("app.utils.email.send_email", return_value=True) as send_email:
        moderation_service.remove_reported_post(report, admin, "Knives aren't <allowed>")

    send_email.assert_called_once()
    to_email, _, text, html = send_email.call_args.args
    assert to_email == owner_email
    assert "Bad drill" in text
    assert "Knives aren't <allowed>" in text
    assert "&lt;allowed&gt;" in html
    assert "Porter" not in text + html


def test_post_is_still_removed_when_email_fails(admin):
    report = ReportFactory()
    db.session.commit()
    with patch("app.utils.email.send_email", side_effect=RuntimeError("mail is down")):
        moderation_service.remove_reported_post(report, admin, "Not allowed")
    assert db.session.get(Item, report.target_id) is None
