"""Integration tests for share links to loan items through the API."""

import uuid
from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch
from urllib.parse import urlparse

import pytest

from app import db
from app.models import Item, LoanRequest, Message
from app.services.account_service import delete_user_account
from app.utils.item_share import generate_item_share_token
from tests.factories import CircleFactory, ItemFactory, LoanRequestFactory, UserFactory

from .api_test_helpers import auth_headers, login_api_user


@pytest.fixture
def shared(app, client):
    """A loan item, its share token, its owner, and a member outside their circles."""
    with app.app_context():
        owner = UserFactory(email_confirmed=True)
        outsider = UserFactory(email_confirmed=True)
        item = ItemFactory(owner=owner, name="Shared drill", available=True)
        other_item = ItemFactory(owner=owner)
        giveaway = ItemFactory(owner=owner, is_giveaway=True, giveaway_visibility="public")
        db.session.commit()
        return {
            "item_id": str(item.id),
            "giveaway_id": str(giveaway.id),
            "token": generate_item_share_token(item),
            "other_token": generate_item_share_token(other_item),
            "owner": auth_headers(login_api_user(client, owner.email)),
            "outsider": auth_headers(login_api_user(client, outsider.email)),
        }


def _expired():
    """Pretend every share token is past its 30 days."""
    return patch(
        "app.utils.item_share.verify_signed_token",
        return_value=(None, "expired"),
    )


class TestCreateShareLink:
    def test_owner_gets_a_link_that_opens_the_item(self, client, shared):
        response = client.post(
            f"/api/v1/items/{shared['item_id']}/share-link", headers=shared["owner"]
        )

        assert response.status_code == 201
        link = response.get_json()["share_link"]
        assert link["valid_days"] == 30
        remaining = datetime.fromisoformat(link["expires_at"]) - datetime.now(UTC)
        assert timedelta(days=29, hours=23) < remaining <= timedelta(days=30)

        path = urlparse(link["url"]).path
        assert path.startswith("/share/item/")
        preview = client.get(path)
        assert preview.status_code == 200
        assert b"Shared drill" in preview.data

    def test_non_owner_is_forbidden(self, client, shared):
        response = client.post(
            f"/api/v1/items/{shared['item_id']}/share-link", headers=shared["outsider"]
        )

        assert response.status_code == 403

    def test_circle_mate_is_forbidden(self, client, app):
        with app.app_context():
            owner = UserFactory()
            mate = UserFactory(email_confirmed=True)
            circle = CircleFactory()
            circle.members.extend([owner, mate])
            item = ItemFactory(owner=owner)
            db.session.commit()
            item_id, email = item.id, mate.email

        response = client.post(
            f"/api/v1/items/{item_id}/share-link",
            headers=auth_headers(login_api_user(client, email)),
        )

        assert response.status_code == 403

    def test_giveaway_is_a_conflict(self, client, shared):
        response = client.post(
            f"/api/v1/items/{shared['giveaway_id']}/share-link", headers=shared["owner"]
        )

        assert response.status_code == 409

    def test_unknown_item_and_missing_auth(self, client, shared):
        unknown = client.post(f"/api/v1/items/{uuid.uuid4()}/share-link", headers=shared["owner"])
        anonymous = client.post(f"/api/v1/items/{shared['item_id']}/share-link")

        assert unknown.status_code == 404
        assert anonymous.status_code == 401


class TestOpenSharedItem:
    def _resolve(self, client, token, headers):
        return client.get(
            "/api/v1/items/shared", query_string={"share_token": token}, headers=headers
        )

    def test_token_resolves_to_its_item(self, client, shared):
        response = self._resolve(client, shared["token"], shared["outsider"])

        assert response.status_code == 200
        payload = response.get_json()
        assert payload["item"]["id"] == shared["item_id"]
        assert payload["viewer"]["shares_circle_with_owner"] is False

    def test_invalid_expired_and_missing_tokens(self, client, shared):
        assert self._resolve(client, "nonsense", shared["outsider"]).status_code == 404
        with _expired():
            expired = self._resolve(client, shared["token"], shared["outsider"])
        assert expired.status_code == 404
        missing = client.get("/api/v1/items/shared", headers=shared["outsider"])
        assert missing.status_code == 422

    def test_requires_authentication(self, client, shared):
        assert self._resolve(client, shared["token"], {}).status_code == 401

    def test_item_detail_needs_this_items_token(self, client, shared):
        def fetch(token=None):
            return client.get(
                f"/api/v1/items/{shared['item_id']}",
                query_string={"share_token": token} if token else {},
                headers=shared["outsider"],
            )

        assert fetch().status_code == 403
        assert fetch(shared["other_token"]).status_code == 403
        assert fetch(shared["token"]).status_code == 200
        with _expired():
            assert fetch(shared["token"]).status_code == 403


class TestActOnSharedItem:
    def _loan_payload(self, **overrides):
        return {
            "start_date": date.today().isoformat(),
            "end_date": (date.today() + timedelta(days=3)).isoformat(),
            "message": "Could I borrow this please?",
            **overrides,
        }

    def _request(self, client, shared, **overrides):
        return client.post(
            f"/api/v1/items/{shared['item_id']}/loan-requests",
            json=self._loan_payload(**overrides),
            headers=shared["outsider"],
        )

    def test_loan_request_needs_this_items_token(self, client, app, shared):
        assert self._request(client, shared).status_code == 403
        assert self._request(client, shared, share_token=shared["other_token"]).status_code == 403
        with app.app_context():
            assert LoanRequest.query.count() == 0

        assert self._request(client, shared, share_token=shared["token"]).status_code == 201

    def test_message_needs_this_items_token(self, client, app, shared):
        def send(**extra):
            return client.post(
                "/api/v1/messages",
                json={"item_id": shared["item_id"], "body": "Is it cordless?", **extra},
                headers=shared["outsider"],
            )

        assert send().status_code == 403
        assert send(share_token=shared["other_token"]).status_code == 403
        with app.app_context():
            assert Message.query.count() == 0

        assert send(share_token=shared["token"]).status_code == 201


class TestDeletedOwner:
    """An item on loan outlives its owner's account, but its share links do not."""

    @pytest.fixture(autouse=True)
    def owner_deleted(self, app, shared):
        with app.app_context():
            item = db.session.get(Item, shared["item_id"])
            LoanRequestFactory(
                item=item,
                status="approved",
                start_date=date.today(),
                end_date=date.today() + timedelta(days=3),
            )
            db.session.commit()
            with patch("app.services.account_service.send_account_deletion_email"):
                delete_user_account(item.owner)
            assert db.session.get(Item, shared["item_id"]) is not None

    def test_link_no_longer_opens_the_item(self, client, shared):
        query = {"share_token": shared["token"]}
        resolved = client.get(
            "/api/v1/items/shared", query_string=query, headers=shared["outsider"]
        )
        detail = client.get(
            f"/api/v1/items/{shared['item_id']}", query_string=query, headers=shared["outsider"]
        )

        assert resolved.status_code == 404
        assert detail.status_code == 403

    def test_web_preview_is_not_found(self, client, shared):
        assert client.get(f"/share/item/{shared['token']}").status_code == 404

    def test_link_no_longer_allows_messages(self, client, app, shared):
        response = client.post(
            "/api/v1/messages",
            json={
                "item_id": shared["item_id"],
                "body": "Is it cordless?",
                "share_token": shared["token"],
            },
            headers=shared["outsider"],
        )

        assert response.status_code == 403
        with app.app_context():
            assert Message.query.count() == 0
