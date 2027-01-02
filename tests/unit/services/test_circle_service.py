from datetime import UTC, datetime
from unittest.mock import patch

import pytest

from app import db
from app.models import (
    ActivityLog,
    Circle,
    CircleJoinRequest,
    Conversation,
    Message,
    circle_members,
)
from app.services import circle_service
from app.services.exceptions import (
    AuthorizationError,
    ConflictError,
    InformationalError,
    InvalidActionError,
)
from app.utils import activity_events
from tests.factories import CircleFactory, UserFactory


class TestCircleService:
    def test_create_circle_does_not_create_circle_when_image_upload_fails(self, app):
        with app.app_context():
            creator = UserFactory()
            db.session.commit()

            with (
                patch("app.services.circle_service.is_valid_file_upload", return_value=True),
                patch("app.services.circle_service.upload_circle_image", return_value=None),
                pytest.raises(InvalidActionError, match="Image upload failed"),
            ):
                circle_service.create_circle(
                    creator,
                    name="Bad Image Circle",
                    description="",
                    circle_type="open",
                    image_file=object(),
                )

            assert Circle.query.filter_by(name="Bad Image Circle").first() is None

    def test_create_circle_with_address_uses_structured_geocoding(self, app):
        with app.app_context():
            creator = UserFactory()
            db.session.commit()

            with patch(
                "app.services.circle_service.geocode_address",
                return_value=(49.2570773, -123.0787301),
            ) as mock_geocode:
                result = circle_service.create_circle(
                    creator,
                    name="Vancouver Homes",
                    description="",
                    circle_type="open",
                    location_method="address",
                    street="1255 E 15th Avenue",
                    city="Vancouver",
                    state="BC",
                    zip_code="V5T 2S7",
                    country="Canada",
                )

            assert result["geocoding_failed"] is False
            assert result["circle"].latitude == 49.2570773
            assert result["circle"].longitude == -123.0787301
            mock_geocode.assert_called_once_with(
                street="1255 E 15th Avenue",
                city="Vancouver",
                state="BC",
                zip_code="V5T 2S7",
                country="Canada",
            )

    def test_join_circle_with_approval_creates_request_and_sends_email(self, app):
        with app.app_context():
            requester = UserFactory()
            admin = UserFactory()
            circle = CircleFactory(circle_type="closed")
            db.session.execute(
                circle_members.insert().values(
                    user_id=admin.id,
                    circle_id=circle.id,
                    joined_at=datetime.now(UTC),
                    is_admin=True,
                )
            )
            db.session.commit()

            with patch(
                "app.services.circle_service.send_circle_join_request_notification_email"
            ) as mock_email:
                join_request = circle_service.join_circle(
                    circle,
                    requester,
                    "Please let me in",
                )

            assert join_request.status == "pending"
            assert join_request.circle_id == circle.id
            mock_email.assert_called_once_with(join_request, skip_user_ids=set())

    def test_handle_join_request_approve_adds_member_and_message(self, app):
        with app.app_context():
            requester = UserFactory()
            admin = UserFactory()
            circle = CircleFactory(circle_type="closed")
            db.session.execute(
                circle_members.insert().values(
                    user_id=admin.id,
                    circle_id=circle.id,
                    joined_at=datetime.now(UTC),
                    is_admin=True,
                )
            )
            join_request = CircleJoinRequest(
                circle_id=circle.id,
                user_id=requester.id,
                message="Please let me in",
                status="pending",
            )
            db.session.add(join_request)
            db.session.commit()

            with patch(
                "app.services.circle_service.send_circle_join_request_decision_email"
            ) as mock_email:
                handled_action = circle_service.handle_join_request(
                    circle,
                    join_request,
                    admin,
                    "approve",
                )

            membership = (
                db.session.query(circle_members)
                .filter_by(circle_id=circle.id, user_id=requester.id)
                .first()
            )
            decision_message = (
                Message.query.join(Conversation)
                .filter(
                    Conversation.context_type == "circle",
                    Conversation.context_id == circle.id,
                    Message.recipient_id == requester.id,
                )
                .one()
            )
            assert handled_action == "approve"
            assert membership is not None
            assert join_request.status == "approved"
            assert "approved" in decision_message.body.lower()
            mock_email.assert_called_once_with(join_request)

    def test_join_circle_rejects_duplicate_pending_request(self, app):
        with app.app_context():
            requester = UserFactory()
            admin = UserFactory()
            circle = CircleFactory(circle_type="closed")
            db.session.execute(
                circle_members.insert().values(
                    user_id=admin.id,
                    circle_id=circle.id,
                    joined_at=datetime.now(UTC),
                    is_admin=True,
                )
            )
            db.session.add(
                CircleJoinRequest(
                    circle_id=circle.id,
                    user_id=requester.id,
                    message="Please let me in",
                    status="pending",
                )
            )
            db.session.commit()

            with pytest.raises(InformationalError, match="pending join request"):
                circle_service.join_circle(circle, requester, "Trying again")

    def test_update_regional_circle_settings_enables_regional_circle_for_site_admin(self, app):
        with app.app_context():
            site_admin = UserFactory(is_admin=True)
            circle = CircleFactory(circle_type="open", latitude=42.2808, longitude=-83.7430)
            db.session.commit()

            updated_circle = circle_service.update_regional_circle_settings(
                circle,
                site_admin,
                is_regional=True,
                regional_radius_miles=25,
            )

            assert updated_circle.is_regional is True
            assert updated_circle.regional_radius_miles == 25

    def test_update_regional_circle_settings_rejects_non_site_admin(self, app):
        with app.app_context():
            circle_admin = UserFactory()
            circle = CircleFactory(circle_type="open", latitude=42.2808, longitude=-83.7430)
            db.session.commit()

            with pytest.raises(AuthorizationError, match="site admins"):
                circle_service.update_regional_circle_settings(
                    circle,
                    circle_admin,
                    is_regional=True,
                    regional_radius_miles=25,
                )

    def test_update_regional_circle_settings_rejects_non_public_circle(self, app):
        with app.app_context():
            site_admin = UserFactory(is_admin=True)
            circle = CircleFactory(circle_type="closed", latitude=42.2808, longitude=-83.7430)
            db.session.commit()

            with pytest.raises(InvalidActionError, match="public circles"):
                circle_service.update_regional_circle_settings(
                    circle,
                    site_admin,
                    is_regional=True,
                    regional_radius_miles=25,
                )

    def test_toggle_admin_updates_membership_flag(self, app):
        with app.app_context():
            admin = UserFactory()
            member = UserFactory()
            circle = CircleFactory()
            db.session.execute(
                circle_members.insert().values(
                    user_id=admin.id,
                    circle_id=circle.id,
                    joined_at=datetime.now(UTC),
                    is_admin=True,
                )
            )
            db.session.execute(
                circle_members.insert().values(
                    user_id=member.id,
                    circle_id=circle.id,
                    joined_at=datetime.now(UTC),
                    is_admin=False,
                )
            )
            db.session.commit()

            is_admin = circle_service.toggle_admin(circle, member.id, admin, "add")
            membership = (
                db.session.query(circle_members)
                .filter_by(circle_id=circle.id, user_id=member.id)
                .first()
            )

            assert is_admin is True
            assert membership.is_admin is True

    def test_toggle_admin_rejects_self_demoting_last_admin(self, app):
        with app.app_context():
            admin = UserFactory()
            circle = CircleFactory()
            db.session.execute(
                circle_members.insert().values(
                    user_id=admin.id,
                    circle_id=circle.id,
                    joined_at=datetime.now(UTC),
                    is_admin=True,
                )
            )
            db.session.commit()

            with pytest.raises(ConflictError, match="last admin"):
                circle_service.toggle_admin(circle, admin.id, admin, "remove")

    def test_leave_circle_promotes_earliest_remaining_member(self, app):
        with app.app_context():
            admin = UserFactory()
            member = UserFactory()
            circle = CircleFactory()
            db.session.execute(
                circle_members.insert().values(
                    user_id=admin.id,
                    circle_id=circle.id,
                    joined_at=datetime.now(UTC),
                    is_admin=True,
                )
            )
            db.session.execute(
                circle_members.insert().values(
                    user_id=member.id,
                    circle_id=circle.id,
                    joined_at=datetime.now(UTC),
                    is_admin=False,
                )
            )
            db.session.commit()

            result = circle_service.leave_circle(circle, admin)
            membership = (
                db.session.query(circle_members)
                .filter_by(circle_id=circle.id, user_id=member.id)
                .first()
            )

            assert result == {"circle_deleted": False}
            assert membership.is_admin is True

    def test_leave_circle_deletes_last_member_circle_and_image(self, app):
        with app.app_context():
            user = UserFactory()
            circle = CircleFactory(image_url="https://example.com/circle.jpg")
            db.session.execute(
                circle_members.insert().values(
                    user_id=user.id,
                    circle_id=circle.id,
                    joined_at=datetime.now(UTC),
                    is_admin=True,
                )
            )
            db.session.commit()

            with patch("app.services.circle_service.delete_file") as mock_delete_file:
                result = circle_service.leave_circle(circle, user)

            assert result == {"circle_deleted": True}
            assert db.session.get(type(circle), circle.id) is None
            mock_delete_file.assert_called_once_with("https://example.com/circle.jpg")

    def test_leave_circle_keeps_image_when_commit_fails(self, app):
        with app.app_context():
            user = UserFactory()
            circle = CircleFactory(image_url="https://example.com/circle.jpg")
            db.session.execute(
                circle_members.insert().values(
                    user_id=user.id,
                    circle_id=circle.id,
                    joined_at=datetime.now(UTC),
                    is_admin=True,
                )
            )
            db.session.commit()
            circle_id = circle.id

            with (
                patch("app.services.circle_service.delete_file") as mock_delete_file,
                patch.object(db.session, "commit", side_effect=RuntimeError("db down")),
                pytest.raises(RuntimeError, match="db down"),
            ):
                circle_service.leave_circle(circle, user)

            db.session.rollback()
            mock_delete_file.assert_not_called()
            assert db.session.get(Circle, circle_id) is not None

    def test_leave_circle_blocks_deleting_regional_circle(self, app):
        with app.app_context():
            user = UserFactory()
            circle = CircleFactory(
                circle_type="open",
                latitude=42.2808,
                longitude=-83.7430,
                is_regional=True,
                regional_radius_miles=25,
            )
            db.session.execute(
                circle_members.insert().values(
                    user_id=user.id,
                    circle_id=circle.id,
                    joined_at=datetime.now(UTC),
                    is_admin=True,
                )
            )
            db.session.commit()

            with pytest.raises(
                InvalidActionError,
                match="Remove the regional circle status from this circle before making this change.",
            ):
                circle_service.leave_circle(circle, user)

    def test_update_circle_blocks_visibility_change_for_regional_circle(self, app):
        with app.app_context():
            admin = UserFactory()
            circle = CircleFactory(
                circle_type="open",
                latitude=42.2808,
                longitude=-83.7430,
                is_regional=True,
                regional_radius_miles=25,
            )
            db.session.execute(
                circle_members.insert().values(
                    user_id=admin.id,
                    circle_id=circle.id,
                    joined_at=datetime.now(UTC),
                    is_admin=True,
                )
            )
            db.session.commit()

            with pytest.raises(
                InvalidActionError,
                match="Remove the regional circle status from this circle before making this change.",
            ):
                circle_service.update_circle(
                    circle,
                    admin,
                    name=circle.name,
                    description=circle.description,
                    circle_type="closed",
                    location_method="skip",
                )

    def _circle_with_admin(self, image_url):
        admin = UserFactory()
        circle = CircleFactory(image_url=image_url)
        db.session.execute(
            circle_members.insert().values(
                user_id=admin.id,
                circle_id=circle.id,
                joined_at=datetime.now(UTC),
                is_admin=True,
            )
        )
        db.session.commit()
        return circle, admin

    def test_update_circle_keeps_old_image_when_upload_fails(self, app):
        with app.app_context():
            circle, admin = self._circle_with_admin("https://example.com/old.jpg")

            with (
                patch("app.services.circle_service.delete_file") as mock_delete_file,
                patch("app.services.circle_service.is_valid_file_upload", return_value=True),
                patch("app.services.circle_service.upload_circle_image", return_value=None),
                pytest.raises(InvalidActionError, match="Image upload failed"),
            ):
                circle_service.update_circle(
                    circle,
                    admin,
                    name=circle.name,
                    description=circle.description,
                    circle_type=circle.circle_type,
                    image_file=object(),
                )

            mock_delete_file.assert_not_called()

    def test_update_circle_keeps_removed_image_when_commit_fails(self, app):
        with app.app_context():
            circle, admin = self._circle_with_admin("https://example.com/old.jpg")

            with (
                patch("app.services.circle_service.delete_file") as mock_delete_file,
                patch.object(db.session, "commit", side_effect=RuntimeError("db down")),
                pytest.raises(RuntimeError, match="db down"),
            ):
                circle_service.update_circle(
                    circle,
                    admin,
                    name=circle.name,
                    description=circle.description,
                    circle_type=circle.circle_type,
                    delete_image=True,
                )

            mock_delete_file.assert_not_called()

    def test_update_circle_deletes_old_image_after_replacing_it(self, app):
        with app.app_context():
            circle, admin = self._circle_with_admin("https://example.com/old.jpg")

            with (
                patch("app.services.circle_service.delete_file") as mock_delete_file,
                patch("app.services.circle_service.is_valid_file_upload", return_value=True),
                patch(
                    "app.services.circle_service.upload_circle_image",
                    return_value="https://example.com/new.jpg",
                ),
            ):
                circle_service.update_circle(
                    circle,
                    admin,
                    name=circle.name,
                    description=circle.description,
                    circle_type=circle.circle_type,
                    image_file=object(),
                )

            assert circle.image_url == "https://example.com/new.jpg"
            mock_delete_file.assert_called_once_with("https://example.com/old.jpg")

    def test_remove_member_rejects_self_removal(self, app):
        with app.app_context():
            admin = UserFactory()
            circle = CircleFactory()
            db.session.execute(
                circle_members.insert().values(
                    user_id=admin.id,
                    circle_id=circle.id,
                    joined_at=datetime.now(UTC),
                    is_admin=True,
                )
            )
            db.session.commit()

            with pytest.raises(InvalidActionError, match="leave circle button"):
                circle_service.remove_member(circle, admin, admin)


class TestSiteAdminEdits:
    @staticmethod
    def _rename(circle, user):
        circle_service.update_circle(
            circle, user, name="Better name", description="", circle_type=circle.circle_type
        )

    @staticmethod
    def _edit_events():
        return ActivityLog.query.filter_by(
            event_type=activity_events.CIRCLE_EDITED_BY_MODERATOR
        ).all()

    def test_site_admin_outside_the_circle_can_edit_it(self, db_session):
        site_admin, circle = (
            UserFactory(is_admin=True),
            CircleFactory(name="Rude name", circle_type="open"),
        )
        db.session.commit()

        self._rename(circle, site_admin)

        assert circle.name == "Better name"
        (event,) = self._edit_events()
        assert event.target_id == circle.id
        assert event.context == {"old_name": "Rude name", "old_circle_type": "open"}

    @pytest.mark.parametrize("is_site_admin", [False, True])
    def test_circle_admins_own_edit_is_not_logged(self, db_session, is_site_admin):
        user = UserFactory(is_admin=is_site_admin)
        db.session.commit()
        circle = circle_service.create_circle(
            user, name="Mine", description="", circle_type="open"
        )["circle"]

        self._rename(circle, user)

        assert circle.name == "Better name"
        assert self._edit_events() == []

    def test_ordinary_member_still_cannot_edit(self, db_session):
        member, circle = UserFactory(), CircleFactory()
        circle.members.append(member)
        db.session.commit()
        with pytest.raises(AuthorizationError):
            self._rename(circle, member)
