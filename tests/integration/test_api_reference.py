"""Integration tests for API reference-data endpoints."""

import uuid

import pytest

from app import db
from tests.factories import (
    CategoryFactory,
    CircleFactory,
    ItemFactory,
    TagFactory,
    UserFactory,
)

from .api_test_helpers import auth_headers, login_api_user


class TestApiReference:
    """Exercise authenticated reference-data reads."""

    def test_categories_require_authentication(self, client):
        response = client.get("/api/v1/categories")

        assert response.status_code == 401
        assert response.get_json()["error"]["code"] == "AUTHENTICATION_REQUIRED"

    def test_categories_return_sorted_reference_data(self, client, app):
        with app.app_context():
            user = UserFactory(email_confirmed=True)
            categories = [CategoryFactory(), CategoryFactory()]
            db.session.commit()
            user_email = user.email
            expected_ids_in_order = [
                str(category.id)
                for category in sorted(categories, key=lambda category: category.name)
            ]

        access_token = login_api_user(client, user_email)

        response = client.get("/api/v1/categories", headers=auth_headers(access_token))

        assert response.status_code == 200
        payload = response.get_json()
        category_entries = [
            entry for entry in payload["categories"] if entry["id"] in set(expected_ids_in_order)
        ]

        assert [entry["id"] for entry in category_entries] == expected_ids_in_order

    def test_tags_return_sorted_reference_data(self, client, app):
        with app.app_context():
            user = UserFactory(email_confirmed=True)
            tags = [TagFactory(), TagFactory()]
            db.session.commit()
            user_email = user.email
            expected_ids_in_order = [str(tag.id) for tag in sorted(tags, key=lambda tag: tag.name)]

        access_token = login_api_user(client, user_email)

        response = client.get("/api/v1/tags", headers=auth_headers(access_token))

        assert response.status_code == 200
        payload = response.get_json()
        tag_entries = [
            entry for entry in payload["tags"] if entry["id"] in set(expected_ids_in_order)
        ]

        assert [entry["id"] for entry in tag_entries] == expected_ids_in_order


@pytest.mark.parametrize("kind", ["category", "tag"])
class TestApiCategoryAndTagItems:
    """The items behind a tapped category or tag."""

    collection = {"category": "categories", "tag": "tags"}

    def _setup(self, app, kind, *, in_circle=True):
        """Create two circle items and some that must stay out; return ids and email."""
        with app.app_context():
            viewer = UserFactory(email_confirmed=True)
            circle_mate = UserFactory()
            away = UserFactory(vacation_mode=True)
            stranger = UserFactory()
            circle = CircleFactory()
            circle.members.extend([circle_mate, away])
            if in_circle:
                circle.members.append(viewer)

            category = CategoryFactory()
            other_category = CategoryFactory()
            tag = TagFactory()

            def make(name, owner=circle_mate, matches=True, **kwargs):
                item = ItemFactory(
                    name=name,
                    owner=owner,
                    category=category if matches or kind == "tag" else other_category,
                    **kwargs,
                )
                if matches or kind == "category":
                    item.tags.append(tag)

            make("Loan", is_giveaway=False)
            make(
                "Giveaway",
                is_giveaway=True,
                giveaway_visibility="default",
                claim_status="unclaimed",
            )
            make("Claimed", is_giveaway=True, giveaway_visibility="default", claim_status="claimed")
            make("Elsewhere", matches=False)
            make("On vacation", owner=away)
            make("Stranger", owner=stranger)
            db.session.commit()

            reference = category if kind == "category" else tag
            return str(reference.id), reference.name, viewer.email

    def _get(self, client, kind, reference_id, token, query=""):
        return client.get(
            f"/api/v1/{self.collection[kind]}/{reference_id}/items{query}",
            headers=auth_headers(token),
        )

    def test_returns_matching_circle_items(self, client, app, kind):
        reference_id, name, email = self._setup(app, kind)
        token = login_api_user(client, email)

        response = self._get(client, kind, reference_id, token)

        assert response.status_code == 200
        payload = response.get_json()
        assert payload[kind] == {"id": reference_id, "name": name}
        assert {item["name"] for item in payload["items"]} == {"Loan", "Giveaway"}
        assert all(item["owner"]["profile_viewable"] for item in payload["items"])
        assert payload["pagination"]["total"] == 2

    @pytest.mark.parametrize(
        ("item_type", "expected"), [("loans", ["Loan"]), ("giveaways", ["Giveaway"])]
    )
    def test_filters_by_item_type(self, client, app, kind, item_type, expected):
        reference_id, _, email = self._setup(app, kind)
        token = login_api_user(client, email)

        response = self._get(client, kind, reference_id, token, f"?item_type={item_type}")

        assert [item["name"] for item in response.get_json()["items"]] == expected

    def test_paginates(self, client, app, kind):
        reference_id, _, email = self._setup(app, kind)
        token = login_api_user(client, email)

        pages = [
            self._get(client, kind, reference_id, token, f"?per_page=1&page={page}").get_json()
            for page in (1, 2)
        ]

        assert [page["pagination"]["has_next"] for page in pages] == [True, False]
        assert {page["items"][0]["name"] for page in pages} == {"Loan", "Giveaway"}

    def test_is_empty_without_circles(self, client, app, kind):
        reference_id, _, email = self._setup(app, kind, in_circle=False)
        token = login_api_user(client, email)

        response = self._get(client, kind, reference_id, token)

        assert response.status_code == 200
        assert response.get_json()["items"] == []
        assert response.get_json()["pagination"]["total"] == 0

    def test_rejects_unknown_item_type(self, client, app, kind):
        reference_id, _, email = self._setup(app, kind)
        token = login_api_user(client, email)

        response = self._get(client, kind, reference_id, token, "?item_type=free")

        assert response.status_code == 422

    def test_unknown_id_is_not_found(self, client, app, kind):
        _, _, email = self._setup(app, kind)
        token = login_api_user(client, email)

        assert self._get(client, kind, uuid.uuid4(), token).status_code == 404

    def test_requires_authentication(self, client, app, kind):
        response = client.get(f"/api/v1/{self.collection[kind]}/{uuid.uuid4()}/items")

        assert response.status_code == 401
