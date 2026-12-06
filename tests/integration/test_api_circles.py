"""Integration tests for API circle reads and writes."""

import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from io import BytesIO
from unittest.mock import patch

from sqlalchemy import event
from sqlalchemy.engine import Engine

from app import db
from app.models import Circle, CircleJoinRequest, circle_members
from tests.factories import CircleFactory, CircleJoinRequestFactory, ItemFactory, UserFactory

from .api_test_helpers import auth_headers, login_api_user


def _add_circle_membership(circle, user, *, is_admin=False, joined_at=None):
    db.session.execute(
        circle_members.insert().values(
            user_id=user.id,
            circle_id=circle.id,
            joined_at=joined_at or datetime.now(UTC),
            is_admin=is_admin,
        )
    )


def _get_circle_membership(circle_id, user_id):
    return db.session.query(circle_members).filter_by(circle_id=circle_id, user_id=user_id).first()


class TestApiCircles:
    """Exercise circle list, detail, and mutation behavior."""

    def test_circles_list_returns_membership_and_pending_request_metadata(self, client, app):
        with app.app_context():
            viewer = UserFactory(email_confirmed=True)
            member_circle = CircleFactory(circle_type="open", name="Member Circle")
            pending_circle = CircleFactory(circle_type="closed", name="Pending Circle")
            CircleFactory(circle_type="secret", name="Secret Circle")

            member_circle.members.append(viewer)
            db.session.add(
                CircleJoinRequestFactory(circle=pending_circle, user=viewer, status="pending")
            )
            db.session.commit()
            access_token = login_api_user(client, viewer.email)

        response = client.get(
            "/api/v1/circles?membership=discoverable&page=1&per_page=10",
            headers=auth_headers(access_token),
        )

        assert response.status_code == 200
        payload = response.get_json()
        circles_by_name = {circle["name"]: circle for circle in payload["circles"]}

        assert payload["pagination"] == {
            "page": 1,
            "per_page": 10,
            "total": 2,
            "pages": 1,
            "has_next": False,
            "has_prev": False,
        }
        assert "Secret Circle" not in circles_by_name
        assert circles_by_name["Member Circle"]["is_member"] is True
        assert circles_by_name["Pending Circle"]["has_pending_join_request"] is True

    def test_circle_detail_hides_members_for_closed_circle_non_member(self, client, app):
        with app.app_context():
            viewer = UserFactory(email_confirmed=True)
            member = UserFactory()
            circle = CircleFactory(circle_type="closed")
            circle.members.append(member)
            db.session.commit()
            access_token = login_api_user(client, viewer.email)
            circle_id = circle.id

        response = client.get(
            f"/api/v1/circles/{circle_id}",
            headers=auth_headers(access_token),
        )

        assert response.status_code == 200
        payload = response.get_json()["circle"]
        assert payload["can_view_members"] is False
        assert payload["members"] == []
        # Hidden, not empty: the paging fields are null, and member_count still
        # gives the circle's size.
        assert payload["members_total"] is None
        assert payload["members_page"] is None
        assert payload["members_pages"] is None
        assert payload["member_count"] == 1

    def test_circle_detail_marks_other_member_profile_viewable(self, client, app):
        with app.app_context():
            viewer = UserFactory(email_confirmed=True)
            other_member = UserFactory()
            circle = CircleFactory(circle_type="open")
            circle.members.append(viewer)
            circle.members.append(other_member)
            db.session.commit()
            access_token = login_api_user(client, viewer.email)
            circle_id = circle.id
            viewer_id = viewer.id
            other_member_id = other_member.id

        response = client.get(
            f"/api/v1/circles/{circle_id}",
            headers=auth_headers(access_token),
        )

        assert response.status_code == 200
        members_by_id = {
            member["user"]["id"]: member for member in response.get_json()["circle"]["members"]
        }
        assert members_by_id[str(other_member_id)]["user"]["profile_viewable"] is True
        assert members_by_id[str(viewer_id)]["user"]["profile_viewable"] is False

    def test_circle_detail_pages_members_for_member_of_closed_circle(self, client, app):
        with app.app_context():
            viewer = UserFactory(email_confirmed=True)
            circle = CircleFactory(circle_type="closed")
            circle.members.append(viewer)
            for _ in range(2):
                circle.members.append(UserFactory())
            db.session.commit()
            access_token = login_api_user(client, viewer.email)
            circle_id = circle.id

        response = client.get(
            f"/api/v1/circles/{circle_id}?members_page=2&members_per_page=2",
            headers=auth_headers(access_token),
        )

        assert response.status_code == 200
        payload = response.get_json()["circle"]
        assert payload["can_view_members"] is True
        assert payload["members_total"] == 3
        assert payload["members_page"] == 2
        assert payload["members_pages"] == 2
        assert len(payload["members"]) == 1

    def test_circle_detail_previews_secret_circle_for_non_member(self, client, app):
        """Like the website, a non-member with the id sees the circle but not its members."""
        with app.app_context():
            viewer = UserFactory(email_confirmed=True)
            member = UserFactory()
            circle = CircleFactory(circle_type="secret", name="Hidden Circle")
            circle.members.append(member)
            db.session.commit()
            access_token = login_api_user(client, viewer.email)
            circle_id = circle.id

        response = client.get(
            f"/api/v1/circles/{circle_id}",
            headers=auth_headers(access_token),
        )

        assert response.status_code == 200
        payload = response.get_json()["circle"]
        assert payload["id"] == str(circle_id)
        assert payload["name"] == "Hidden Circle"
        assert payload["circle_type"] == "secret"
        assert payload["requires_join_approval"] is True
        assert payload["member_count"] == 1
        assert payload["is_member"] is False
        assert payload["is_admin"] is False
        assert payload["can_view_members"] is False
        assert payload["members"] == []
        assert payload["members_total"] is None
        assert payload["members_page"] is None
        assert payload["members_pages"] is None
        assert payload["pending_join_request"] is None
        assert payload["has_pending_join_request"] is False

    def test_circle_detail_shows_members_of_secret_circle_to_member(self, client, app):
        with app.app_context():
            viewer = UserFactory(email_confirmed=True)
            other = UserFactory()
            circle = CircleFactory(circle_type="secret")
            _add_circle_membership(circle, viewer)
            _add_circle_membership(circle, other)
            db.session.commit()
            access_token = login_api_user(client, viewer.email)
            circle_id = circle.id

        response = client.get(
            f"/api/v1/circles/{circle_id}",
            headers=auth_headers(access_token),
        )

        assert response.status_code == 200
        payload = response.get_json()["circle"]
        assert payload["is_member"] is True
        assert payload["can_view_members"] is True
        assert payload["members_total"] == 2
        assert len(payload["members"]) == 2

    def test_secret_circle_non_member_sees_own_pending_request(self, client, app):
        with app.app_context():
            viewer = UserFactory(email_confirmed=True)
            admin = UserFactory()
            circle = CircleFactory(circle_type="secret")
            _add_circle_membership(circle, admin, is_admin=True)
            db.session.commit()
            access_token = login_api_user(client, viewer.email)
            circle_id = circle.id

        join_response = client.post(
            f"/api/v1/circles/{circle_id}/join",
            json={"message": "A neighbor shared the link."},
            headers=auth_headers(access_token),
        )
        assert join_response.status_code == 200
        assert join_response.get_json()["membership_status"] == "pending"

        response = client.get(
            f"/api/v1/circles/{circle_id}",
            headers=auth_headers(access_token),
        )

        assert response.status_code == 200
        payload = response.get_json()["circle"]
        assert payload["is_member"] is False
        assert payload["can_view_members"] is False
        assert payload["members"] == []
        assert payload["has_pending_join_request"] is True
        assert payload["pending_join_request"]["status"] == "pending"
        assert payload["pending_join_request"]["message"] == "A neighbor shared the link."

        join_requests_response = client.get(
            f"/api/v1/circles/{circle_id}/join-requests",
            headers=auth_headers(access_token),
        )
        assert join_requests_response.status_code == 404

    def test_circle_detail_unknown_circle_returns_404(self, client, app):
        with app.app_context():
            viewer = UserFactory(email_confirmed=True)
            db.session.commit()
            access_token = login_api_user(client, viewer.email)

        response = client.get(
            f"/api/v1/circles/{uuid.uuid4()}",
            headers=auth_headers(access_token),
        )

        assert response.status_code == 404

    def test_circle_detail_includes_regional_fields(self, client, app):
        with app.app_context():
            viewer = UserFactory(email_confirmed=True)
            circle = CircleFactory(
                circle_type="open",
                latitude=42.2808,
                longitude=-83.7430,
                is_regional=True,
                regional_radius_miles=25,
            )
            db.session.commit()
            access_token = login_api_user(client, viewer.email)
            circle_id = circle.id

        response = client.get(
            f"/api/v1/circles/{circle_id}",
            headers=auth_headers(access_token),
        )

        assert response.status_code == 200
        payload = response.get_json()["circle"]
        assert payload["is_regional"] is True
        assert payload["regional_radius_miles"] == 25

    def _circle_distance_fields(self, client, app, *, viewer_coords, circle_coords):
        """Return the list and detail distance fields a viewer gets for one circle."""
        with app.app_context():
            viewer_lat, viewer_lon = viewer_coords
            circle_lat, circle_lon = circle_coords
            viewer = UserFactory(email_confirmed=True, latitude=viewer_lat, longitude=viewer_lon)
            circle = CircleFactory(circle_type="closed", latitude=circle_lat, longitude=circle_lon)
            db.session.commit()
            access_token = login_api_user(client, viewer.email)
            circle_id = str(circle.id)

        list_response = client.get(
            "/api/v1/circles?membership=discoverable&per_page=50",
            headers=auth_headers(access_token),
        )
        detail_response = client.get(
            f"/api/v1/circles/{circle_id}",
            headers=auth_headers(access_token),
        )

        assert list_response.status_code == 200
        assert detail_response.status_code == 200
        listed = next(
            entry for entry in list_response.get_json()["circles"] if entry["id"] == circle_id
        )
        detail = detail_response.get_json()["circle"]
        return (
            {key: listed[key] for key in ("distance_miles", "distance")},
            {key: detail[key] for key in ("distance_miles", "distance")},
        )

    def test_circle_distance_is_reported_as_a_range(self, client, app):
        # About 2.8 miles north of the circle.
        listed, detail = self._circle_distance_fields(
            client,
            app,
            viewer_coords=(42.3208, -83.7430),
            circle_coords=(42.2808, -83.7430),
        )

        assert listed == {"distance_miles": 2, "distance": "2-5 mi"}
        assert detail == listed

    def test_circle_distance_is_identical_within_a_range(self, client, app):
        circle_coords = (42.2808, -83.7430)
        # About 2.8 and 4.1 miles away: both in the 2-5 mile range.
        nearer = self._circle_distance_fields(
            client, app, viewer_coords=(42.3208, -83.7430), circle_coords=circle_coords
        )
        farther = self._circle_distance_fields(
            client, app, viewer_coords=(42.3408, -83.7430), circle_coords=circle_coords
        )

        assert nearer == farther

    def test_circle_distance_is_null_without_coordinates(self, client, app):
        missing = {"distance_miles": None, "distance": None}

        no_viewer_location = self._circle_distance_fields(
            client, app, viewer_coords=(None, None), circle_coords=(42.2808, -83.7430)
        )
        no_circle_location = self._circle_distance_fields(
            client, app, viewer_coords=(42.3208, -83.7430), circle_coords=(None, None)
        )

        assert no_viewer_location == (missing, missing)
        assert no_circle_location == (missing, missing)

    def test_circles_list_radius_accepts_only_the_website_choices(self, client, app):
        with app.app_context():
            viewer = UserFactory(email_confirmed=True, latitude=40.7128, longitude=-74.0060)
            CircleFactory(name="Nearby Circle", latitude=40.7528, longitude=-74.0060)
            db.session.commit()
            access_token = login_api_user(client, viewer.email)

        allowed = client.get("/api/v1/circles?radius=5", headers=auth_headers(access_token))
        rejected = client.get("/api/v1/circles?radius=3", headers=auth_headers(access_token))

        assert allowed.status_code == 200
        assert [circle["name"] for circle in allowed.get_json()["circles"]] == ["Nearby Circle"]
        assert rejected.status_code == 422

    def test_circles_list_requires_authentication(self, client, app):
        response = client.get("/api/v1/circles")

        assert response.status_code == 401

    def test_circle_create_returns_circle_payload_and_creator_admin_membership(self, client, app):
        with app.app_context():
            creator = UserFactory(email_confirmed=True)
            access_token = login_api_user(client, creator.email)
            creator_id = creator.id

        with patch(
            "app.services.circle_service.upload_circle_image",
            return_value="https://cdn.example.com/circle.png",
        ):
            response = client.post(
                "/api/v1/circles",
                data={
                    "name": "Tool Library Crew",
                    "description": "Shared tools for the block.",
                    "circle_type": "open",
                    "location_method": "skip",
                    "image": (BytesIO(b"circle-image"), "circle.png"),
                },
                headers=auth_headers(access_token),
            )

        assert response.status_code == 201
        payload = response.get_json()

        assert payload["geocoding_failed"] is False
        assert payload["image_removed"] is False
        assert payload["image_updated"] is True
        assert payload["circle"]["name"] == "Tool Library Crew"
        assert payload["circle"]["is_member"] is True
        assert payload["circle"]["is_admin"] is True
        assert payload["circle"]["member_count"] == 1
        assert payload["circle"]["can_view_members"] is True
        assert payload["circle"]["image_url"] == "https://cdn.example.com/circle.png"

        with app.app_context():
            circle = Circle.query.filter_by(name="Tool Library Crew").one()
            membership = _get_circle_membership(circle.id, creator_id)
            assert membership is not None
            assert membership.is_admin is True

    def test_circle_update_returns_geocoding_and_image_flags(self, client, app):
        with app.app_context():
            admin = UserFactory(email_confirmed=True)
            circle = CircleFactory(
                name="Repair Neighbors",
                image_url="https://cdn.example.com/original.png",
            )
            member = UserFactory()
            _add_circle_membership(circle, admin, is_admin=True)
            circle.members.append(member)
            db.session.commit()
            access_token = login_api_user(client, admin.email)
            circle_id = circle.id
            member_id = str(member.id)

        with (
            patch("app.services.circle_service.geocode_address", return_value=None),
            patch("app.services.circle_service.delete_file") as mock_delete_file,
        ):
            response = client.patch(
                f"/api/v1/circles/{circle_id}",
                data={
                    "name": "Repair Neighbors Updated",
                    "description": "Updated description.",
                    "circle_type": "closed",
                    "location_method": "address",
                    "street": "123 Main St",
                    "city": "Portland",
                    "state": "OR",
                    "zip_code": "97201",
                    "country": "USA",
                    "delete_image": "true",
                },
                headers=auth_headers(access_token),
            )

        assert response.status_code == 200
        payload = response.get_json()

        assert payload["geocoding_failed"] is True
        assert payload["image_removed"] is True
        assert payload["image_updated"] is False
        viewable = {
            m["user"]["id"]: m["user"]["profile_viewable"] for m in payload["circle"]["members"]
        }
        assert viewable[member_id] is True
        assert payload["circle"]["name"] == "Repair Neighbors Updated"
        assert payload["circle"]["circle_type"] == "closed"
        mock_delete_file.assert_called_once_with("https://cdn.example.com/original.png")

    def test_circle_name_conflict_returns_409(self, client, app):
        with app.app_context():
            creator = UserFactory(email_confirmed=True)
            CircleFactory(name="Neighborhood Tools")
            db.session.commit()
            access_token = login_api_user(client, creator.email)

        response = client.post(
            "/api/v1/circles",
            json={
                "name": "neighborhood tools",
                "description": "A duplicate name.",
                "circle_type": "open",
                "location_method": "skip",
            },
            headers=auth_headers(access_token),
        )

        assert response.status_code == 409
        assert response.get_json()["error"]["code"] == "CONFLICT"

    def test_open_circle_join_adds_member_immediately(self, client, app):
        with app.app_context():
            admin = UserFactory()
            joiner = UserFactory(email_confirmed=True)
            circle = CircleFactory(circle_type="open")
            _add_circle_membership(circle, admin, is_admin=True)
            db.session.commit()
            access_token = login_api_user(client, joiner.email)
            circle_id = circle.id
            joiner_id = joiner.id

        response = client.post(
            f"/api/v1/circles/{circle_id}/join",
            headers=auth_headers(access_token),
        )

        assert response.status_code == 200
        assert response.get_json() == {
            "membership_status": "member",
            "join_request": None,
        }

        with app.app_context():
            membership = _get_circle_membership(circle_id, joiner_id)
            assert membership is not None
            assert membership.is_admin is False

    def test_closed_and_secret_circles_create_pending_join_requests(self, client, app):
        with app.app_context():
            requester = UserFactory(email_confirmed=True)
            access_token = login_api_user(client, requester.email)
            requester_id = requester.id
            circle_ids = []
            for circle_type in ("closed", "secret"):
                admin = UserFactory()
                circle = CircleFactory(circle_type=circle_type)
                _add_circle_membership(circle, admin, is_admin=True)
                circle_ids.append(circle.id)
            db.session.commit()

        for circle_id in circle_ids:
            response = client.post(
                f"/api/v1/circles/{circle_id}/join",
                json={"message": "Please let me join."},
                headers=auth_headers(access_token),
            )

            assert response.status_code == 200
            payload = response.get_json()
            assert payload["membership_status"] == "pending"
            assert payload["join_request"]["status"] == "pending"

            with app.app_context():
                join_request = CircleJoinRequest.query.filter_by(
                    circle_id=circle_id,
                    user_id=requester_id,
                    status="pending",
                ).one()
                assert join_request.message == "Please let me join."

    def test_user_cannot_join_circle_twice(self, client, app):
        with app.app_context():
            requester = UserFactory(email_confirmed=True)
            admin = UserFactory()
            circle = CircleFactory(circle_type="closed")
            _add_circle_membership(circle, admin, is_admin=True)
            db.session.add(
                CircleJoinRequest(
                    circle_id=circle.id,
                    user_id=requester.id,
                    message="First request",
                    status="pending",
                )
            )
            db.session.commit()
            access_token = login_api_user(client, requester.email)
            circle_id = circle.id
            requester_id = requester.id

        response = client.post(
            f"/api/v1/circles/{circle_id}/join",
            json={"message": "Second try"},
            headers=auth_headers(access_token),
        )

        assert response.status_code == 400
        assert response.get_json()["error"]["code"] == "BAD_REQUEST"

        with app.app_context():
            pending_requests = CircleJoinRequest.query.filter_by(
                circle_id=circle_id,
                user_id=requester_id,
                status="pending",
            ).all()
            assert len(pending_requests) == 1

    def test_cancel_join_request_returns_canceled_true(self, client, app):
        with app.app_context():
            requester = UserFactory(email_confirmed=True)
            admin = UserFactory()
            circle = CircleFactory(circle_type="closed")
            _add_circle_membership(circle, admin, is_admin=True)
            join_request = CircleJoinRequestFactory(circle=circle, user=requester, status="pending")
            db.session.commit()
            access_token = login_api_user(client, requester.email)
            circle_id = circle.id
            request_id = join_request.id

        response = client.post(
            f"/api/v1/circles/{circle_id}/cancel-request",
            headers=auth_headers(access_token),
        )

        assert response.status_code == 200
        assert response.get_json() == {"canceled": True}

        with app.app_context():
            assert db.session.get(CircleJoinRequest, request_id) is None

    def test_admin_can_approve_join_request(self, client, app):
        with app.app_context():
            requester = UserFactory()
            admin = UserFactory(email_confirmed=True)
            circle = CircleFactory(circle_type="closed")
            _add_circle_membership(circle, admin, is_admin=True)
            join_request = CircleJoinRequestFactory(circle=circle, user=requester, status="pending")
            db.session.commit()
            access_token = login_api_user(client, admin.email)
            circle_id = circle.id
            request_id = join_request.id
            requester_id = requester.id

        response = client.post(
            f"/api/v1/circles/{circle_id}/join-requests/{request_id}/approve",
            headers=auth_headers(access_token),
        )

        assert response.status_code == 200
        assert response.get_json() == {
            "action": "approve",
            "join_request": {
                "id": str(request_id),
                "status": "approved",
            },
        }

        with app.app_context():
            membership = _get_circle_membership(circle_id, requester_id)
            join_request = db.session.get(CircleJoinRequest, request_id)
            assert membership is not None
            assert join_request.status == "approved"

    def test_admin_can_reject_join_request(self, client, app):
        with app.app_context():
            requester = UserFactory()
            admin = UserFactory(email_confirmed=True)
            circle = CircleFactory(circle_type="closed")
            _add_circle_membership(circle, admin, is_admin=True)
            join_request = CircleJoinRequestFactory(circle=circle, user=requester, status="pending")
            db.session.commit()
            access_token = login_api_user(client, admin.email)
            circle_id = circle.id
            request_id = join_request.id
            requester_id = requester.id

        response = client.post(
            f"/api/v1/circles/{circle_id}/join-requests/{request_id}/reject",
            headers=auth_headers(access_token),
        )

        assert response.status_code == 200
        assert response.get_json() == {
            "action": "reject",
            "join_request": {
                "id": str(request_id),
                "status": "rejected",
            },
        }

        with app.app_context():
            membership = _get_circle_membership(circle_id, requester_id)
            join_request = db.session.get(CircleJoinRequest, request_id)
            assert membership is None
            assert join_request.status == "rejected"

    def test_non_admin_cannot_approve_or_reject_join_requests(self, client, app):
        with app.app_context():
            requester = UserFactory()
            admin = UserFactory()
            member = UserFactory(email_confirmed=True)
            circle = CircleFactory(circle_type="closed")
            _add_circle_membership(circle, admin, is_admin=True)
            _add_circle_membership(circle, member, is_admin=False)
            join_request = CircleJoinRequestFactory(circle=circle, user=requester, status="pending")
            db.session.commit()
            access_token = login_api_user(client, member.email)
            circle_id = circle.id
            request_id = join_request.id

        approve_response = client.post(
            f"/api/v1/circles/{circle_id}/join-requests/{request_id}/approve",
            headers=auth_headers(access_token),
        )
        reject_response = client.post(
            f"/api/v1/circles/{circle_id}/join-requests/{request_id}/reject",
            headers=auth_headers(access_token),
        )

        assert approve_response.status_code == 403
        assert reject_response.status_code == 403

        with app.app_context():
            join_request = db.session.get(CircleJoinRequest, request_id)
            assert join_request.status == "pending"

    def test_leave_circle_promotes_earliest_remaining_member(self, client, app):
        with app.app_context():
            admin = UserFactory(email_confirmed=True)
            earliest_member = UserFactory()
            later_member = UserFactory()
            circle = CircleFactory(circle_type="open")
            now = datetime.now(UTC)
            _add_circle_membership(circle, admin, is_admin=True, joined_at=now - timedelta(days=3))
            _add_circle_membership(
                circle,
                earliest_member,
                is_admin=False,
                joined_at=now - timedelta(days=2),
            )
            _add_circle_membership(
                circle,
                later_member,
                is_admin=False,
                joined_at=now - timedelta(days=1),
            )
            db.session.commit()
            access_token = login_api_user(client, admin.email)
            circle_id = circle.id
            admin_id = admin.id
            earliest_member_id = earliest_member.id
            later_member_id = later_member.id

        response = client.post(
            f"/api/v1/circles/{circle_id}/leave",
            headers=auth_headers(access_token),
        )

        assert response.status_code == 200
        assert response.get_json() == {"circle_deleted": False}

        with app.app_context():
            assert _get_circle_membership(circle_id, admin_id) is None
            assert _get_circle_membership(circle_id, earliest_member_id).is_admin is True
            assert _get_circle_membership(circle_id, later_member_id).is_admin is False

    def test_leave_circle_deletes_last_member_circle(self, client, app):
        with app.app_context():
            user = UserFactory(email_confirmed=True)
            circle = CircleFactory(circle_type="open")
            _add_circle_membership(circle, user, is_admin=True)
            db.session.commit()
            access_token = login_api_user(client, user.email)
            circle_id = circle.id

        response = client.post(
            f"/api/v1/circles/{circle_id}/leave",
            headers=auth_headers(access_token),
        )

        assert response.status_code == 200
        assert response.get_json() == {"circle_deleted": True}

        with app.app_context():
            assert db.session.get(Circle, circle_id) is None

    def test_leave_deletes_last_member_circle_with_join_request_history(self, client, app):
        with app.app_context():
            user = UserFactory(email_confirmed=True)
            circle = CircleFactory(circle_type="closed")
            _add_circle_membership(circle, user, is_admin=True)
            for status in ("pending", "approved", "rejected"):
                CircleJoinRequestFactory(circle=circle, user=UserFactory(), status=status)
            db.session.commit()
            access_token = login_api_user(client, user.email)
            circle_id = circle.id

        response = client.post(
            f"/api/v1/circles/{circle_id}/leave",
            headers=auth_headers(access_token),
        )

        assert response.status_code == 200
        assert response.get_json() == {"circle_deleted": True}

        with app.app_context():
            assert db.session.get(Circle, circle_id) is None
            assert CircleJoinRequest.query.filter_by(circle_id=circle_id).count() == 0

    def test_leave_regional_circle_returns_invalid_action(self, client, app):
        with app.app_context():
            user = UserFactory(email_confirmed=True)
            circle = CircleFactory(
                circle_type="open",
                latitude=42.2808,
                longitude=-83.7430,
                is_regional=True,
                regional_radius_miles=25,
            )
            _add_circle_membership(circle, user, is_admin=True)
            db.session.commit()
            access_token = login_api_user(client, user.email)
            circle_id = circle.id

        response = client.post(
            f"/api/v1/circles/{circle_id}/leave",
            headers=auth_headers(access_token),
        )

        assert response.status_code == 400
        assert response.get_json()["error"]["code"] == "INVALID_ACTION"

        with app.app_context():
            assert db.session.get(Circle, circle_id) is not None

    def test_remove_member_rejects_self_removal(self, client, app):
        with app.app_context():
            admin = UserFactory(email_confirmed=True)
            circle = CircleFactory(circle_type="open")
            _add_circle_membership(circle, admin, is_admin=True)
            db.session.commit()
            access_token = login_api_user(client, admin.email)
            circle_id = circle.id
            admin_id = admin.id

        response = client.delete(
            f"/api/v1/circles/{circle_id}/members/{admin_id}",
            headers=auth_headers(access_token),
        )

        assert response.status_code == 400
        assert response.get_json()["error"]["code"] == "INVALID_ACTION"

    def test_demoting_last_admin_is_blocked(self, client, app):
        with app.app_context():
            admin = UserFactory(email_confirmed=True)
            circle = CircleFactory(circle_type="open")
            _add_circle_membership(circle, admin, is_admin=True)
            db.session.commit()
            access_token = login_api_user(client, admin.email)
            circle_id = circle.id
            admin_id = admin.id

        response = client.delete(
            f"/api/v1/circles/{circle_id}/admins/{admin_id}",
            headers=auth_headers(access_token),
        )

        assert response.status_code == 409
        assert response.get_json()["error"]["code"] == "CONFLICT"

    def test_promote_and_demote_admin_endpoints_update_membership_state(self, client, app):
        with app.app_context():
            admin = UserFactory(email_confirmed=True)
            member = UserFactory()
            circle = CircleFactory(circle_type="open")
            _add_circle_membership(circle, admin, is_admin=True)
            _add_circle_membership(circle, member, is_admin=False)
            db.session.commit()
            access_token = login_api_user(client, admin.email)
            circle_id = circle.id
            member_id = member.id

        promote_response = client.post(
            f"/api/v1/circles/{circle_id}/admins/{member_id}",
            headers=auth_headers(access_token),
        )
        demote_response = client.delete(
            f"/api/v1/circles/{circle_id}/admins/{member_id}",
            headers=auth_headers(access_token),
        )

        assert promote_response.status_code == 200
        assert promote_response.get_json() == {
            "user_id": str(member_id),
            "is_admin": True,
        }
        assert demote_response.status_code == 200
        assert demote_response.get_json() == {
            "user_id": str(member_id),
            "is_admin": False,
        }

        with app.app_context():
            membership = _get_circle_membership(circle_id, member_id)
            assert membership.is_admin is False

    def test_cancel_join_request_with_no_pending_request_returns_canceled_false(self, client, app):
        with app.app_context():
            user = UserFactory(email_confirmed=True)
            circle = CircleFactory(circle_type="closed")
            db.session.commit()
            access_token = login_api_user(client, user.email)
            circle_id = circle.id

        response = client.post(
            f"/api/v1/circles/{circle_id}/cancel-request",
            headers=auth_headers(access_token),
        )

        assert response.status_code == 200
        assert response.get_json() == {"canceled": False}

    def test_non_admin_cannot_remove_member(self, client, app):
        with app.app_context():
            admin = UserFactory()
            member = UserFactory(email_confirmed=True)
            target = UserFactory()
            circle = CircleFactory(circle_type="open")
            _add_circle_membership(circle, admin, is_admin=True)
            _add_circle_membership(circle, member, is_admin=False)
            _add_circle_membership(circle, target, is_admin=False)
            db.session.commit()
            access_token = login_api_user(client, member.email)
            circle_id = circle.id
            target_id = target.id

        response = client.delete(
            f"/api/v1/circles/{circle_id}/members/{target_id}",
            headers=auth_headers(access_token),
        )

        assert response.status_code == 403
        with app.app_context():
            assert _get_circle_membership(circle_id, target_id) is not None

    def test_join_request_action_with_wrong_circle_returns_404(self, client, app):
        with app.app_context():
            admin = UserFactory(email_confirmed=True)
            requester = UserFactory()
            circle_a = CircleFactory(circle_type="closed")
            circle_b = CircleFactory(circle_type="closed")
            _add_circle_membership(circle_a, admin, is_admin=True)
            _add_circle_membership(circle_b, admin, is_admin=True)
            join_request_b = CircleJoinRequestFactory(
                circle=circle_b, user=requester, status="pending"
            )
            db.session.commit()
            access_token = login_api_user(client, admin.email)
            circle_a_id = circle_a.id
            request_b_id = join_request_b.id

        response = client.post(
            f"/api/v1/circles/{circle_a_id}/join-requests/{request_b_id}/approve",
            headers=auth_headers(access_token),
        )

        assert response.status_code == 404

    def test_circle_detail_reports_whether_circle_has_location(self, client, app):
        with app.app_context():
            viewer = UserFactory(email_confirmed=True)
            located = CircleFactory(circle_type="open", latitude=42.2808, longitude=-83.7430)
            unlocated = CircleFactory(circle_type="open", latitude=None, longitude=None)
            db.session.commit()
            access_token = login_api_user(client, viewer.email)
            located_id = located.id
            unlocated_id = unlocated.id

        located_response = client.get(
            f"/api/v1/circles/{located_id}", headers=auth_headers(access_token)
        )
        unlocated_response = client.get(
            f"/api/v1/circles/{unlocated_id}", headers=auth_headers(access_token)
        )

        located_circle = located_response.get_json()["circle"]
        assert located_circle["has_location"] is True
        assert "latitude" not in located_circle
        assert "longitude" not in located_circle
        assert unlocated_response.get_json()["circle"]["has_location"] is False


def _add_join_request(circle, user, *, status="pending", created_at, message=None):
    return CircleJoinRequestFactory(
        circle=circle, user=user, status=status, created_at=created_at, message=message
    )


class TestApiCircleJoinRequestList:
    """Circle admins list a circle's pending join requests."""

    def _setup_closed_circle(self, *, circle_type="closed"):
        admin = UserFactory(email_confirmed=True)
        circle = CircleFactory(circle_type=circle_type)
        _add_circle_membership(circle, admin, is_admin=True)
        return admin, circle

    def test_admin_sees_pending_requests_oldest_first(self, client, app):
        with app.app_context():
            admin, circle = self._setup_closed_circle()
            newer_requester = UserFactory(first_name="Newer")
            older_requester = UserFactory(first_name="Older")
            approved_requester = UserFactory()
            rejected_requester = UserFactory()
            now = datetime.now(UTC)
            _add_join_request(
                circle, newer_requester, created_at=now - timedelta(hours=1), message="Hi!"
            )
            older = _add_join_request(
                circle,
                older_requester,
                created_at=now - timedelta(days=2),
                message="Neighbor here.",
            )
            _add_join_request(
                circle, approved_requester, status="approved", created_at=now - timedelta(days=3)
            )
            _add_join_request(
                circle, rejected_requester, status="rejected", created_at=now - timedelta(days=4)
            )
            db.session.commit()
            access_token = login_api_user(client, admin.email)
            circle_id = circle.id
            older_id = str(older.id)
            older_requester_id = str(older_requester.id)

        response = client.get(
            f"/api/v1/circles/{circle_id}/join-requests", headers=auth_headers(access_token)
        )

        assert response.status_code == 200
        payload = response.get_json()
        join_requests = payload["join_requests"]
        assert [entry["user"]["first_name"] for entry in join_requests] == ["Older", "Newer"]
        first = join_requests[0]
        assert first["id"] == older_id
        assert first["message"] == "Neighbor here."
        assert first["status"] == "pending"
        assert first["created_at"]
        assert first["user"]["id"] == older_requester_id
        assert all(entry["user"]["profile_viewable"] is True for entry in join_requests)
        assert payload["pagination"] == {
            "page": 1,
            "per_page": 12,
            "total": 2,
            "pages": 1,
            "has_next": False,
            "has_prev": False,
        }

    def test_join_requests_paginate(self, client, app):
        with app.app_context():
            admin, circle = self._setup_closed_circle()
            start = datetime.now(UTC) - timedelta(days=10)
            for index in range(3):
                _add_join_request(
                    circle,
                    UserFactory(first_name=f"Requester{index}"),
                    created_at=start + timedelta(hours=index),
                )
            db.session.commit()
            access_token = login_api_user(client, admin.email)
            circle_id = circle.id

        response = client.get(
            f"/api/v1/circles/{circle_id}/join-requests?page=2&per_page=2",
            headers=auth_headers(access_token),
        )

        assert response.status_code == 200
        payload = response.get_json()
        assert [entry["user"]["first_name"] for entry in payload["join_requests"]] == ["Requester2"]
        assert payload["pagination"] == {
            "page": 2,
            "per_page": 2,
            "total": 3,
            "pages": 2,
            "has_next": False,
            "has_prev": True,
        }

    def test_join_requests_reject_invalid_pagination(self, client, app):
        with app.app_context():
            admin, circle = self._setup_closed_circle()
            db.session.commit()
            access_token = login_api_user(client, admin.email)
            circle_id = circle.id

        response = client.get(
            f"/api/v1/circles/{circle_id}/join-requests?per_page=51",
            headers=auth_headers(access_token),
        )

        assert response.status_code == 422

    def test_non_admin_member_gets_403(self, client, app):
        with app.app_context():
            _admin, circle = self._setup_closed_circle()
            member = UserFactory(email_confirmed=True)
            _add_circle_membership(circle, member)
            _add_join_request(circle, UserFactory(), created_at=datetime.now(UTC))
            db.session.commit()
            access_token = login_api_user(client, member.email)
            circle_id = circle.id

        response = client.get(
            f"/api/v1/circles/{circle_id}/join-requests", headers=auth_headers(access_token)
        )

        assert response.status_code == 403
        assert response.get_json()["error"]["code"] == "FORBIDDEN"

    def test_non_member_of_closed_circle_gets_403(self, client, app):
        with app.app_context():
            _admin, circle = self._setup_closed_circle()
            outsider = UserFactory(email_confirmed=True)
            db.session.commit()
            access_token = login_api_user(client, outsider.email)
            circle_id = circle.id

        response = client.get(
            f"/api/v1/circles/{circle_id}/join-requests", headers=auth_headers(access_token)
        )

        assert response.status_code == 403

    def test_non_member_of_secret_circle_gets_404(self, client, app):
        with app.app_context():
            _admin, circle = self._setup_closed_circle(circle_type="secret")
            outsider = UserFactory(email_confirmed=True)
            db.session.commit()
            access_token = login_api_user(client, outsider.email)
            circle_id = circle.id

        response = client.get(
            f"/api/v1/circles/{circle_id}/join-requests", headers=auth_headers(access_token)
        )

        assert response.status_code == 404

    def test_unknown_circle_gets_404(self, client, app):
        with app.app_context():
            viewer = UserFactory(email_confirmed=True)
            db.session.commit()
            access_token = login_api_user(client, viewer.email)

        response = client.get(
            f"/api/v1/circles/{uuid.uuid4()}/join-requests", headers=auth_headers(access_token)
        )

        assert response.status_code == 404

    def test_join_requests_require_authentication(self, client, app):
        response = client.get(f"/api/v1/circles/{uuid.uuid4()}/join-requests")

        assert response.status_code == 401


class TestApiCircleListQueryCost:
    """Guard the circle list against per-circle queries creeping back in."""

    @staticmethod
    @contextmanager
    def _recorded_statements():
        statements = []

        def record(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        event.listen(Engine, "before_cursor_execute", record)
        try:
            yield statements
        finally:
            event.remove(Engine, "before_cursor_execute", record)

    @staticmethod
    def _circle_statements(statements):
        """Keep only the statements the circle list itself is responsible for.

        Session-level caching of the authenticated user makes the surrounding
        request cost vary between calls, which would otherwise drown out the
        thing under test.
        """
        return [statement for statement in statements if "FROM circle" in statement]

    def _list_circles(self, client, access_token):
        response = client.get(
            "/api/v1/circles?membership=discoverable&page=1&per_page=5",
            headers=auth_headers(access_token),
        )
        assert response.status_code == 200
        return response.get_json()

    def test_listing_circles_reports_member_counts_without_loading_members(self, client, app):
        with app.app_context():
            viewer = UserFactory(email_confirmed=True)
            crowded = CircleFactory(circle_type="open", name="Crowded Circle")
            quiet = CircleFactory(circle_type="open", name="Quiet Circle")
            _add_circle_membership(crowded, viewer)
            for _ in range(3):
                _add_circle_membership(crowded, UserFactory(email_confirmed=True))
            _add_circle_membership(quiet, UserFactory(email_confirmed=True))
            db.session.commit()
            access_token = login_api_user(client, viewer.email)

        with self._recorded_statements() as statements:
            payload = self._list_circles(client, access_token)

        circles_by_name = {circle["name"]: circle for circle in payload["circles"]}
        assert circles_by_name["Crowded Circle"]["member_count"] == 4
        assert circles_by_name["Crowded Circle"]["is_member"] is True
        assert circles_by_name["Quiet Circle"]["member_count"] == 1
        assert circles_by_name["Quiet Circle"]["is_member"] is False
        # Counting members must not turn into selecting them.
        assert not [
            statement
            for statement in statements
            if "FROM users" in statement and "circle_members" in statement
        ]

    def _join_request_statements(self, client, app, requester_count):
        with app.app_context():
            admin = UserFactory(email_confirmed=True)
            circle = CircleFactory(circle_type="closed")
            _add_circle_membership(circle, admin, is_admin=True)
            start = datetime.now(UTC) - timedelta(days=1)
            for index in range(requester_count):
                CircleJoinRequestFactory(
                    circle=circle,
                    user=UserFactory(),
                    created_at=start + timedelta(minutes=index),
                )
            db.session.commit()
            access_token = login_api_user(client, admin.email)
            circle_id = circle.id

        with self._recorded_statements() as statements:
            response = client.get(
                f"/api/v1/circles/{circle_id}/join-requests",
                headers=auth_headers(access_token),
            )
        assert response.status_code == 200
        assert len(response.get_json()["join_requests"]) == requester_count
        return [statement for statement in statements if "FROM users" in statement]

    def test_listing_join_requests_loads_requesters_without_a_query_each(self, client, app):
        one = self._join_request_statements(client, app, 1)
        several = self._join_request_statements(client, app, 4)

        assert len(several) == len(one)


RECOMMENDATIONS_URL = "/api/v1/circles/recommendations"
# Ann Arbor, MI: public city-center coordinates used as a fixture location.
HOME_COORDS = {"latitude": 42.2808, "longitude": -83.7430}


class TestApiCircleRecommendations:
    """Circle recommendations for onboarding, ranked like the website."""

    def _get(self, client, access_token, query=""):
        return client.get(f"{RECOMMENDATIONS_URL}{query}", headers=auth_headers(access_token))

    def test_requires_authentication(self, client, app):
        response = client.get(RECOMMENDATIONS_URL)

        assert response.status_code == 401

    def test_route_is_not_swallowed_by_circle_detail(self, client, app):
        with app.app_context():
            viewer = UserFactory(email_confirmed=True)
            db.session.commit()
            access_token = login_api_user(client, viewer.email)

        response = self._get(client, access_token)

        assert response.status_code == 200
        assert set(response.get_json()) == {"recommendations"}

    def test_member_without_circles_gets_recommendations_in_contract_shape(self, client, app):
        with app.app_context():
            viewer = UserFactory(email_confirmed=True)
            owner = UserFactory()
            open_circle = CircleFactory(circle_type="open", name="Open Circle")
            closed_circle = CircleFactory(circle_type="closed", name="Closed Circle")
            _add_circle_membership(open_circle, owner, is_admin=True)
            _add_circle_membership(closed_circle, owner, is_admin=True)
            ItemFactory(owner=owner)
            db.session.commit()
            access_token = login_api_user(client, viewer.email)
            open_circle_id = str(open_circle.id)
            closed_circle_id = str(closed_circle.id)

        response = self._get(client, access_token)

        assert response.status_code == 200
        payload = response.get_json()
        assert set(payload) == {"recommendations"}
        by_id = {entry["circle"]["id"]: entry for entry in payload["recommendations"]}
        assert set(by_id) == {open_circle_id, closed_circle_id}
        for entry in payload["recommendations"]:
            assert set(entry) == {"circle", "join_label", "activity_text"}
        assert by_id[open_circle_id]["join_label"] == "Join circle"
        assert by_id[closed_circle_id]["join_label"] == "Request to join"
        assert by_id[open_circle_id]["activity_text"] == "1 borrowable item"
        circle = by_id[open_circle_id]["circle"]
        assert circle["name"] == "Open Circle"
        assert circle["member_count"] == 1
        assert circle["is_member"] is False
        assert circle["has_pending_join_request"] is False
        assert circle["distance_miles"] is None
        assert "members" not in circle

    def test_activity_text_is_null_without_activity(self, client, app):
        with app.app_context():
            viewer = UserFactory(email_confirmed=True)
            CircleFactory(circle_type="open")
            db.session.commit()
            access_token = login_api_user(client, viewer.email)

        response = self._get(client, access_token)

        assert response.status_code == 200
        [entry] = response.get_json()["recommendations"]
        assert entry["activity_text"] is None

    def test_reports_callers_pending_request(self, client, app):
        with app.app_context():
            viewer = UserFactory(email_confirmed=True)
            circle = CircleFactory(circle_type="closed")
            db.session.add(CircleJoinRequestFactory(circle=circle, user=viewer, status="pending"))
            db.session.commit()
            access_token = login_api_user(client, viewer.email)

        response = self._get(client, access_token)

        [entry] = response.get_json()["recommendations"]
        assert entry["circle"]["has_pending_join_request"] is True

    def test_pins_nearby_regional_circle_first(self, client, app):
        with app.app_context():
            viewer = UserFactory(email_confirmed=True, **HOME_COORDS)
            # About 0.1 miles away: ranks first among ordinary recommendations.
            CircleFactory(
                circle_type="open", name="Next Door Circle", latitude=42.2823, longitude=-83.7430
            )
            # About 2.8 miles away, but the viewer is inside its region.
            CircleFactory(
                circle_type="open",
                name="Regional Circle",
                latitude=42.3208,
                longitude=-83.7430,
                is_regional=True,
                regional_radius_miles=25,
            )
            db.session.commit()
            access_token = login_api_user(client, viewer.email)

        response = self._get(client, access_token)

        assert response.status_code == 200
        recommendations = response.get_json()["recommendations"]
        assert [entry["circle"]["name"] for entry in recommendations] == [
            "Regional Circle",
            "Next Door Circle",
        ]
        regional = recommendations[0]["circle"]
        assert regional["is_regional"] is True
        assert regional["regional_radius_miles"] == 25
        assert regional["distance"] == "2-5 mi"
        assert recommendations[1]["circle"]["is_regional"] is False

    def test_user_without_location_gets_recommendations_without_distance(self, client, app):
        with app.app_context():
            viewer = UserFactory(email_confirmed=True)
            CircleFactory(
                circle_type="open",
                name="Regional Circle",
                is_regional=True,
                regional_radius_miles=25,
                **HOME_COORDS,
            )
            db.session.commit()
            access_token = login_api_user(client, viewer.email)

        response = self._get(client, access_token)

        assert response.status_code == 200
        [entry] = response.get_json()["recommendations"]
        assert entry["circle"]["name"] == "Regional Circle"
        assert entry["circle"]["distance_miles"] is None
        assert entry["circle"]["distance"] is None

    def test_excludes_joined_and_secret_circles(self, client, app):
        with app.app_context():
            viewer = UserFactory(email_confirmed=True)
            joined = CircleFactory(circle_type="open", name="Joined Circle")
            _add_circle_membership(joined, viewer)
            CircleFactory(circle_type="secret", name="Secret Circle")
            CircleFactory(circle_type="open", name="Other Circle")
            db.session.commit()
            access_token = login_api_user(client, viewer.email)

        response = self._get(client, access_token)

        assert response.status_code == 200
        names = [entry["circle"]["name"] for entry in response.get_json()["recommendations"]]
        assert names == ["Other Circle"]

    def test_member_of_every_listed_circle_gets_empty_list(self, client, app):
        with app.app_context():
            viewer = UserFactory(email_confirmed=True)
            joined = CircleFactory(circle_type="open")
            _add_circle_membership(joined, viewer)
            CircleFactory(circle_type="secret")
            db.session.commit()
            access_token = login_api_user(client, viewer.email)

        response = self._get(client, access_token)

        assert response.status_code == 200
        assert response.get_json() == {"recommendations": []}

    def test_limit_defaults_to_four_and_is_respected(self, client, app):
        with app.app_context():
            viewer = UserFactory(email_confirmed=True)
            for _ in range(6):
                CircleFactory(circle_type="open")
            db.session.commit()
            access_token = login_api_user(client, viewer.email)

        default = self._get(client, access_token)
        two = self._get(client, access_token, "?limit=2")
        one = self._get(client, access_token, "?limit=1")

        assert len(default.get_json()["recommendations"]) == 4
        assert len(two.get_json()["recommendations"]) == 2
        assert len(one.get_json()["recommendations"]) == 1
        assert (
            one.get_json()["recommendations"][0]["circle"]["id"]
            == default.get_json()["recommendations"][0]["circle"]["id"]
        )

    def test_rejects_invalid_limit(self, client, app):
        with app.app_context():
            viewer = UserFactory(email_confirmed=True)
            db.session.commit()
            access_token = login_api_user(client, viewer.email)

        for query in ("?limit=0", "?limit=5", "?limit=abc"):
            response = self._get(client, access_token, query)
            assert response.status_code == 422, query
            error = response.get_json()["error"]
            assert error["code"] == "VALIDATION_ERROR"
            assert "limit" in error["details"]
