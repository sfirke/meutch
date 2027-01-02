from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest

from app import db
from app.models import ActivityLog, Report
from app.services import report_service, system_account
from app.services.exceptions import AuthorizationError, ConflictError, InvalidActionError
from app.utils import activity_events
from app.utils.item_share import generate_item_share_token
from tests.factories import (
    CircleFactory,
    ConversationFactory,
    ItemFactory,
    ItemRequestFactory,
    MessageFactory,
    UserFactory,
)


@pytest.fixture
def members(db_session):
    """A reporter and another member who share a circle."""
    reporter = UserFactory(first_name="Rae", last_name="Porter")
    other = UserFactory(first_name="Odd", last_name="Neighbor", about_me="About Odd")
    circle = CircleFactory()
    circle.members.extend([reporter, other])
    db.session.commit()
    return reporter, other


def _report(reporter, target_type, target, **kwargs):
    found = report_service.get_reportable_target(reporter, target_type, target.id)
    return report_service.create_report(reporter, target_type, found, "spam", **kwargs)


def _conversation_messages(sender, recipient, count):
    conversation = ConversationFactory()
    start = datetime(2027, 1, 1, tzinfo=UTC)
    return [
        MessageFactory(
            sender=sender,
            recipient=recipient,
            conversation=conversation,
            body=f"m{n}",
            timestamp=start + timedelta(minutes=n),
        )
        for n in range(1, count + 1)
    ]


class TestSnapshots:
    def test_item(self, members):
        reporter, owner = members
        item = ItemFactory(owner=owner, name="Bad drill", description="Rude words")
        report = _report(reporter, Report.TARGET_ITEM, item, details="Look at this")

        assert report.snapshot == {
            "name": "Bad drill",
            "description": "Rude words",
            "tags": [],
            "photos": [],
            "is_giveaway": False,
        }
        assert report.reported_user_id == owner.id
        assert report.details == "Look at this"
        assert report.status == Report.STATUS_OPEN

    def test_request(self, members):
        reporter, owner = members
        item_request = ItemRequestFactory(user=owner, title="Bad ask", description="Rude words")
        report = _report(reporter, Report.TARGET_REQUEST, item_request)

        assert report.snapshot == {"title": "Bad ask", "description": "Rude words"}
        assert report.reported_user_id == owner.id

    def test_person(self, members):
        reporter, other = members
        report = _report(reporter, Report.TARGET_USER, other)

        assert report.snapshot == {
            "name": "Odd Neighbor",
            "about_me": "About Odd",
            "links": [],
            "photos": [],
        }
        assert report.reported_user_id == other.id

    def test_circle_has_no_reported_person(self, members):
        reporter, _ = members
        circle = CircleFactory(name="Bad circle", description="Rude words")
        report = _report(reporter, Report.TARGET_CIRCLE, circle)

        assert report.snapshot == {
            "name": "Bad circle",
            "description": "Rude words",
            "photos": [],
        }
        assert report.reported_user_id is None

    def test_message_includes_five_messages_either_side(self, members):
        reporter, other = members
        messages = _conversation_messages(other, reporter, 13)
        report = _report(reporter, Report.TARGET_MESSAGE, messages[6])

        copied = report.snapshot["messages"]
        assert [m["body"] for m in copied] == [f"m{n}" for n in range(2, 13)]
        assert [m["body"] for m in copied if m["reported"]] == ["m7"]
        assert copied[0]["sender_name"] == "Odd Neighbor"
        assert report.reported_user_id == other.id


class TestWhoCanReportWhat:
    def test_item_you_cannot_see(self, db_session):
        with pytest.raises(AuthorizationError):
            report_service.get_reportable_target(
                UserFactory(), Report.TARGET_ITEM, ItemFactory().id
            )

    def test_share_token_makes_an_item_reportable(self, db_session):
        item = ItemFactory()
        token = generate_item_share_token(item)
        found = report_service.get_reportable_target(
            UserFactory(), Report.TARGET_ITEM, item.id, share_token=token
        )
        assert found == item

    def test_circles_only_request_you_cannot_see(self, db_session):
        item_request = ItemRequestFactory(visibility="circles")
        with pytest.raises(AuthorizationError):
            report_service.get_reportable_target(
                UserFactory(), Report.TARGET_REQUEST, item_request.id
            )

    def test_person_whose_profile_you_cannot_open(self, db_session):
        with pytest.raises(AuthorizationError):
            report_service.get_reportable_target(
                UserFactory(), Report.TARGET_USER, UserFactory().id
            )

    def test_message_in_someone_elses_conversation_even_for_an_admin(self, members):
        message = _conversation_messages(*members, 1)[0]
        with pytest.raises(AuthorizationError):
            report_service.get_reportable_target(
                UserFactory(is_admin=True), Report.TARGET_MESSAGE, message.id
            )

    def test_yourself_and_your_own_content(self, members):
        reporter, other = members
        own = [
            (Report.TARGET_USER, reporter),
            (Report.TARGET_ITEM, ItemFactory(owner=reporter)),
            (Report.TARGET_REQUEST, ItemRequestFactory(user=reporter)),
            (Report.TARGET_MESSAGE, _conversation_messages(reporter, other, 1)[0]),
        ]
        for target_type, target in own:
            with pytest.raises(InvalidActionError):
                report_service.get_reportable_target(reporter, target_type, target.id)

    def test_automated_messages(self, members):
        reporter, _ = members
        conversation = system_account.open_system_conversation(
            reporter.id, "circle", CircleFactory().id
        )
        message = system_account.send_system_message(
            conversation, reporter.id, "Approved", notify=False
        )
        with pytest.raises(InvalidActionError):
            report_service.get_reportable_target(reporter, Report.TARGET_MESSAGE, message.id)

    @pytest.mark.parametrize("target_type", Report.TARGET_TYPES)
    def test_missing_target(self, db_session, target_type):
        assert report_service.get_reportable_target(UserFactory(), target_type, uuid4()) is None

    def test_deleted_request_or_person_counts_as_missing(self, db_session):
        viewer = UserFactory()
        item_request = ItemRequestFactory(status="deleted")
        person = UserFactory(is_deleted=True)
        assert (
            report_service.get_reportable_target(viewer, Report.TARGET_REQUEST, item_request.id)
            is None
        )
        assert report_service.get_reportable_target(viewer, Report.TARGET_USER, person.id) is None


class TestCreateReport:
    def test_second_open_report_is_a_conflict(self, members):
        reporter, other = members
        _report(reporter, Report.TARGET_USER, other)
        with pytest.raises(ConflictError):
            _report(reporter, Report.TARGET_USER, other)
        assert Report.query.count() == 1

    def test_every_admin_is_emailed_except_the_reported_one(self, members):
        reporter, _ = members
        reported_admin = UserFactory(is_admin=True)
        UserFactory(is_admin=True, is_deleted=True)
        admins = [UserFactory(is_admin=True) for _ in range(2)]
        circle = CircleFactory()
        circle.members.extend([reporter, reported_admin])
        db.session.commit()

        with patch("app.utils.email.send_email", return_value=True) as send_email:
            _report(reporter, Report.TARGET_USER, reported_admin)

        assert {call.args[0] for call in send_email.call_args_list} == {a.email for a in admins}

    def test_email_carries_the_copied_text(self, members):
        reporter, owner = members
        UserFactory(is_admin=True)
        item = ItemFactory(owner=owner, name="<b>Bad</b> drill")

        with patch("app.utils.email.send_email", return_value=True) as send_email:
            _report(reporter, Report.TARGET_ITEM, item, details="Please look")

        _, subject, text, html = send_email.call_args.args
        assert subject == "Meutch report: Spam"
        for expected in ("Rae Porter", "Odd Neighbor", "Please look", "<b>Bad</b> drill"):
            assert expected in text
        assert "&lt;b&gt;Bad&lt;/b&gt; drill" in html

    def test_report_is_saved_when_email_fails(self, members):
        reporter, other = members
        UserFactory(is_admin=True)
        with patch("app.utils.email.send_email", side_effect=RuntimeError("mail is down")):
            _report(reporter, Report.TARGET_USER, other)
        assert Report.query.count() == 1

    def test_activity_entry_does_not_name_the_reported_person(self, members):
        reporter, other = members
        report = _report(reporter, Report.TARGET_USER, other)

        entry = ActivityLog.query.filter_by(event_type=activity_events.REPORT_CREATED).one()
        assert entry.actor_user_id == reporter.id
        assert entry.subject_user_id is None
        assert (entry.target_type, entry.target_id) == ("report", report.id)
        assert entry.context == {"target_type": "user", "reason": "spam"}
