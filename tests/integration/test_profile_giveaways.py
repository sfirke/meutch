"""Integration tests for profile giveaway display."""

import re
from datetime import UTC, datetime, timedelta

from app import db
from app.models import Item
from conftest import login_user
from tests.factories import (
    CategoryFactory,
    ConversationFactory,
    ItemFactory,
    MessageFactory,
    UserFactory,
)


def _delete_modal(response, item):
    """Return the text of the item's delete dialog."""
    page = response.data.decode("utf-8")
    return page.split(f'id="deleteItemModal-{item.id}"')[1].split('<div class="modal fade"')[0]


class TestProfileGiveawaysSeparation:
    """Test that profile separates active and past giveaways."""

    def test_profile_shows_active_giveaways(self, client, app, auth_user):
        """Test that profile displays unclaimed giveaways in active section."""
        with app.app_context():
            user = auth_user()
            category = CategoryFactory()

            # Create unclaimed giveaway
            ItemFactory(
                owner=user,
                category=category,
                is_giveaway=True,
                claim_status="unclaimed",
                name="Unclaimed Item",
            )
            db.session.commit()

            login_user(client, user.email)
            response = client.get("/profile")

            assert response.status_code == 200
            assert b"My active giveaways" in response.data
            assert b"Unclaimed Item" in response.data

    def test_profile_claimed_giveaways_cannot_be_deleted(self, client, app, auth_user):
        """Test that claimed giveaways don't have delete/edit buttons and can't be deleted."""
        with app.app_context():
            user = auth_user()
            recipient = UserFactory()
            category = CategoryFactory()

            # Create claimed giveaway
            claimed_giveaway = ItemFactory(
                owner=user,
                category=category,
                is_giveaway=True,
                claim_status="claimed",
                claimed_by=recipient,
                claimed_at=datetime.now(UTC) - timedelta(days=5),
                name="Claimed Giveaway",
            )
            item_id = claimed_giveaway.id
            db.session.commit()

            login_user(client, user.email)

            # Check profile page shows the claimed giveaway in past section
            response = client.get("/profile")
            assert response.status_code == 200
            assert b"Claimed Giveaway" in response.data
            assert b"My past giveaways" in response.data

            # Verify no edit or delete buttons are present on page
            assert b"btn-warning" not in response.data, (
                "Edit button should not appear for past giveaways"
            )
            assert b"btn-danger" not in response.data, (
                "Delete button should not appear for past giveaways"
            )

            # Try to delete the claimed giveaway via POST
            response = client.post(f"/item/{item_id}/delete", follow_redirects=True)

            # Should get an error message
            assert (
                b"cannot delete a giveaway that has been claimed" in response.data
                or b"completed transaction" in response.data
            )

            # Verify the item still exists
            item = db.session.get(Item, item_id)
            assert item is not None

    def test_profile_shows_pending_pickup_in_active(self, client, app, auth_user):
        """Test that profile displays pending_pickup giveaways in active section."""
        with app.app_context():
            user = auth_user()
            recipient = UserFactory()
            category = CategoryFactory()

            # Create pending_pickup giveaway
            ItemFactory(
                owner=user,
                category=category,
                is_giveaway=True,
                claim_status="pending_pickup",
                claimed_by=recipient,
                name="Pending Pickup Item",
            )
            db.session.commit()

            login_user(client, user.email)
            response = client.get("/profile")

            assert response.status_code == 200
            assert b"My active giveaways" in response.data
            assert b"Pending Pickup Item" in response.data

    def test_profile_pending_pickup_delete_modal_offers_handoff_completion(
        self, client, app, auth_user
    ):
        """Pending-pickup giveaway cards should steer owners to complete the handoff instead of deleting."""
        with app.app_context():
            user = auth_user()
            recipient = UserFactory()
            category = CategoryFactory()

            ItemFactory(
                owner=user,
                category=category,
                is_giveaway=True,
                claim_status="pending_pickup",
                claimed_by=recipient,
                name="Pending Pickup Item",
            )
            db.session.commit()

            login_user(client, user.email)
            response = client.get("/profile")

            assert response.status_code == 200
            assert b"This giveaway is still pending pickup" in response.data
            assert b"Mark handoff complete" in response.data

    def test_delete_modal_nudges_unclaimed_giveaway_to_rehomed(self, client, app, auth_user):
        """Deleting an unclaimed giveaway should offer marking it rehomed, from the card and item page."""
        with app.app_context():
            user = auth_user()
            item = ItemFactory(owner=user, is_giveaway=True, claim_status="unclaimed")
            db.session.commit()

            login_user(client, user.email)
            for path in ("/profile", f"/item/{item.id}"):
                modal = _delete_modal(client.get(path), item)

                assert "mark it as rehomed instead" in modal
                assert f'action="/item/{item.id}/mark-given-away"' in modal
                assert f'action="/item/{item.id}/delete"' in modal
                assert "Give item to this user" not in modal

    def test_delete_modal_points_to_conversation_when_giveaway_has_messages(
        self, client, app, auth_user
    ):
        """If someone wrote in, the owner is reminded to give it to them so the record has a recipient."""
        with app.app_context():
            user = auth_user()
            item = ItemFactory(owner=user, is_giveaway=True, claim_status="unclaimed")
            MessageFactory(
                recipient=user,
                conversation=ConversationFactory(context_type="item", context_id=item.id),
            )
            db.session.commit()

            login_user(client, user.email)
            modal = _delete_modal(client.get("/profile"), item)

            assert "Give item to this user" in modal
            assert "permanently remove 1 message " in modal

    def test_delete_modal_has_no_rehomed_nudge_for_loan_item(self, client, app, auth_user):
        with app.app_context():
            user = auth_user()
            item = ItemFactory(owner=user, is_giveaway=False)
            db.session.commit()

            login_user(client, user.email)
            modal = _delete_modal(client.get("/profile"), item)

            assert "rehomed" not in modal
            assert f'action="/item/{item.id}/delete"' in modal

    def test_profile_delete_modal_renders_after_card_markup(self, client, app, auth_user):
        """Profile item cards should render the delete modal outside the card so Bootstrap can own the backdrop."""
        with app.app_context():
            user = auth_user()
            category = CategoryFactory()
            item = ItemFactory(
                owner=user, category=category, is_giveaway=False, name="Modal Placement Item"
            )
            db.session.commit()

            login_user(client, user.email)
            response = client.get("/profile")

            assert response.status_code == 200

            content = response.data.decode("utf-8")
            pattern = re.compile(
                rf'</div>\s*</div>\s*</div>\s*<div class="modal fade" id="deleteItemModal-{item.id}"'
            )
            assert pattern.search(content)

    def test_profile_shows_recently_claimed_in_past(self, client, app, auth_user):
        """Test that profile displays recently claimed giveaways in past section."""
        with app.app_context():
            user = auth_user()
            recipient = UserFactory()
            category = CategoryFactory()

            # Create claimed giveaway (10 days ago)
            ItemFactory(
                owner=user,
                category=category,
                is_giveaway=True,
                claim_status="claimed",
                claimed_by=recipient,
                claimed_at=datetime.now(UTC) - timedelta(days=10),
                name="Recently Claimed Item",
            )
            db.session.commit()

            login_user(client, user.email)
            response = client.get("/profile")

            assert response.status_code == 200
            assert b"My past giveaways" in response.data
            # Check that the visible "My active giveaways" heading is NOT present
            # (the HTML comment contains this text, so we check for the actual h4 heading)
            assert b">My active giveaways<" not in response.data
            assert b"Recently Claimed Item" in response.data

    def test_profile_hides_old_claimed_giveaways(self, client, app, auth_user):
        """Test that profile does not display giveaways claimed > 90 days ago."""
        with app.app_context():
            user = auth_user()
            recipient = UserFactory()
            category = CategoryFactory()

            # Create old claimed giveaway (91 days ago)
            ItemFactory(
                owner=user,
                category=category,
                is_giveaway=True,
                claim_status="claimed",
                claimed_by=recipient,
                claimed_at=datetime.now(UTC) - timedelta(days=91),
                name="Old Claimed Item",
            )
            db.session.commit()

            login_user(client, user.email)
            response = client.get("/profile")

            assert response.status_code == 200
            assert b"Old Claimed Item" not in response.data

    def test_profile_shows_giveaway_exactly_90_days_old(self, client, app, auth_user):
        """Test that profile displays giveaways claimed exactly 90 days ago."""
        with app.app_context():
            user = auth_user()
            recipient = UserFactory()
            category = CategoryFactory()

            # Create giveaway claimed exactly 90 days ago (minus 1 hour to avoid timing issues)
            ItemFactory(
                owner=user,
                category=category,
                is_giveaway=True,
                claim_status="claimed",
                claimed_by=recipient,
                claimed_at=datetime.now(UTC) - timedelta(days=90, hours=-1),
                name="Ninety Day Item",
            )
            db.session.commit()

            login_user(client, user.email)
            response = client.get("/profile")

            assert response.status_code == 200
            assert b"My past giveaways" in response.data
            assert b"Ninety Day Item" in response.data

    def test_profile_shows_both_active_and_past_giveaways(self, client, app, auth_user):
        """Test that profile displays both sections when user has both types."""
        with app.app_context():
            user = auth_user()
            recipient = UserFactory()
            category = CategoryFactory()

            # Create unclaimed giveaway
            ItemFactory(
                owner=user,
                category=category,
                is_giveaway=True,
                claim_status="unclaimed",
                name="Active Item",
            )

            # Create claimed giveaway
            ItemFactory(
                owner=user,
                category=category,
                is_giveaway=True,
                claim_status="claimed",
                claimed_by=recipient,
                claimed_at=datetime.now(UTC) - timedelta(days=5),
                name="Past Item",
            )
            db.session.commit()

            login_user(client, user.email)
            response = client.get("/profile")

            assert response.status_code == 200
            assert b"My active giveaways" in response.data
            assert b"My past giveaways" in response.data
            assert b"Active Item" in response.data
            assert b"Past Item" in response.data

    def test_profile_no_giveaways_shows_regular_items(self, client, app, auth_user):
        """Test that profile shows regular items section when no giveaways exist."""
        with app.app_context():
            user = auth_user()
            category = CategoryFactory()

            # Create regular item (not a giveaway)
            ItemFactory(
                owner=user, category=category, is_giveaway=False, name="Regular Lending Item"
            )
            db.session.commit()

            login_user(client, user.email)
            response = client.get("/profile")

            assert response.status_code == 200
            assert b"Regular Lending Item" in response.data

    def test_profile_past_giveaways_sorted_by_claimed_date(self, client, app, auth_user):
        """Test that past giveaways are sorted by claimed date (newest first)."""
        with app.app_context():
            user = auth_user()
            recipient = UserFactory()
            category = CategoryFactory()

            # Create giveaways with different claimed dates
            ItemFactory(
                owner=user,
                category=category,
                is_giveaway=True,
                claim_status="claimed",
                claimed_by=recipient,
                claimed_at=datetime.now(UTC) - timedelta(days=20),
                name="Older Claimed Item",
            )

            ItemFactory(
                owner=user,
                category=category,
                is_giveaway=True,
                claim_status="claimed",
                claimed_by=recipient,
                claimed_at=datetime.now(UTC) - timedelta(days=5),
                name="Newer Claimed Item",
            )
            db.session.commit()

            login_user(client, user.email)
            response = client.get("/profile")

            assert response.status_code == 200
            content = response.data.decode("utf-8")

            # Verify both appear
            assert "Newer Claimed Item" in content
            assert "Older Claimed Item" in content

            # Verify newer appears before older in the HTML
            newer_pos = content.find("Newer Claimed Item")
            older_pos = content.find("Older Claimed Item")
            assert newer_pos < older_pos


class TestProfileGiveawayPagination:
    """Test that profile paginates giveaway items."""

    def test_active_giveaways_paginate_at_12(self, client, app, auth_user):
        """Test that active giveaways paginate in pages of 12."""
        with app.app_context():
            user = auth_user()
            category = CategoryFactory()

            # Create 14 active giveaways
            for i in range(14):
                ItemFactory(
                    owner=user,
                    category=category,
                    is_giveaway=True,
                    claim_status="unclaimed",
                    name=f"Giveaway {i}",
                )
            db.session.commit()

            login_user(client, user.email)

            # First page should show 12 items
            response = client.get("/profile")
            assert response.status_code == 200
            content = response.data.decode("utf-8")
            assert "My active giveaways" in content
            assert "giveaway_page=2" in content

            # Second page should show remaining 2 items
            response = client.get("/profile?giveaway_page=2&tab=my-items")
            assert response.status_code == 200
            content = response.data.decode("utf-8")
            assert "My active giveaways" in content

    def test_past_giveaways_paginate_at_12(self, client, app, auth_user):
        """Test that past giveaways paginate in pages of 12."""
        with app.app_context():
            user = auth_user()
            recipient = UserFactory()
            category = CategoryFactory()

            # Create 14 past giveaways
            for i in range(14):
                ItemFactory(
                    owner=user,
                    category=category,
                    is_giveaway=True,
                    claim_status="claimed",
                    claimed_by=recipient,
                    claimed_at=datetime.now(UTC) - timedelta(days=5),
                    name=f"Past Giveaway {i}",
                )
            db.session.commit()

            login_user(client, user.email)

            # First page should show 12 items and pagination
            response = client.get("/profile")
            assert response.status_code == 200
            content = response.data.decode("utf-8")
            assert "My past giveaways" in content
            assert "past_giveaway_page=2" in content

            # Second page should show remaining items
            response = client.get("/profile?past_giveaway_page=2&tab=my-items")
            assert response.status_code == 200
            content = response.data.decode("utf-8")
            assert "My past giveaways" in content


class TestProfileMyItemsSearch:
    """Test searching within My items on profile page."""

    def test_profile_search_filters_matching_own_item_names(self, client, app, auth_user):
        """Search should filter to current user's matching item names only."""
        with app.app_context():
            user = auth_user()
            other_user = UserFactory()
            category = CategoryFactory()

            ItemFactory(
                owner=user,
                category=category,
                is_giveaway=False,
                name="Blue Ladder",
                description="Useful ladder",
            )
            ItemFactory(
                owner=user,
                category=category,
                is_giveaway=False,
                name="Red Drill",
                description="Power tool",
            )
            ItemFactory(
                owner=other_user,
                category=category,
                is_giveaway=False,
                name="Blue Saw",
                description="Should not show in my profile results",
            )
            db.session.commit()

            login_user(client, user.email)
            response = client.get("/profile?tab=my-items&search=  Blue  ")

            assert response.status_code == 200
            content = response.data.decode("utf-8")
            assert "Blue Ladder" in content
            assert "Red Drill" not in content
            assert "Blue Saw" not in content

    def test_profile_search_matches_description(self, client, app, auth_user):
        """Search should match item description, not just name."""
        with app.app_context():
            user = auth_user()
            category = CategoryFactory()

            ItemFactory(
                owner=user,
                category=category,
                is_giveaway=False,
                name="Toolbox",
                description="Contains a rare cobalt wrench",
            )
            ItemFactory(
                owner=user,
                category=category,
                is_giveaway=False,
                name="Hammer",
                description="Basic hardware tool",
            )
            db.session.commit()

            login_user(client, user.email)
            response = client.get("/profile?tab=my-items&search=cobalt")

            assert response.status_code == 200
            content = response.data.decode("utf-8")
            assert "Toolbox" in content
            assert "Hammer" not in content

    def test_profile_search_applies_to_active_past_and_regular_items(self, client, app, auth_user):
        """Search should filter all three My items sections."""
        with app.app_context():
            user = auth_user()
            recipient = UserFactory()
            category = CategoryFactory()

            ItemFactory(
                owner=user,
                category=category,
                is_giveaway=True,
                claim_status="unclaimed",
                name="Needle Active Giveaway",
                description="Active section match",
            )
            ItemFactory(
                owner=user,
                category=category,
                is_giveaway=True,
                claim_status="claimed",
                claimed_by=recipient,
                claimed_at=datetime.now(UTC) - timedelta(days=2),
                name="Needle Past Giveaway",
                description="Past section match",
            )
            ItemFactory(
                owner=user,
                category=category,
                is_giveaway=False,
                name="Needle Lending Item",
                description="Regular items section match",
            )

            ItemFactory(
                owner=user,
                category=category,
                is_giveaway=True,
                claim_status="unclaimed",
                name="Other Active",
                description="Not a match",
            )
            ItemFactory(
                owner=user,
                category=category,
                is_giveaway=True,
                claim_status="claimed",
                claimed_by=recipient,
                claimed_at=datetime.now(UTC) - timedelta(days=2),
                name="Other Past",
                description="Not a match",
            )
            ItemFactory(
                owner=user,
                category=category,
                is_giveaway=False,
                name="Other Lending Item",
                description="Not a match",
            )
            db.session.commit()

            login_user(client, user.email)
            response = client.get("/profile?tab=my-items&search=Needle")

            assert response.status_code == 200
            content = response.data.decode("utf-8")
            assert "Needle Active Giveaway" in content
            assert "Needle Past Giveaway" in content
            assert "Needle Lending Item" in content
            assert "Other Active" not in content
            assert "Other Past" not in content
            assert "Other Lending Item" not in content

    def test_profile_search_pagination_links_include_search_param(self, client, app, auth_user):
        """When searching, all My items pagination links should preserve search query."""
        with app.app_context():
            user = auth_user()
            recipient = UserFactory()
            category = CategoryFactory()

            for i in range(13):
                ItemFactory(
                    owner=user,
                    category=category,
                    is_giveaway=True,
                    claim_status="unclaimed",
                    name=f"Needle Active {i}",
                    description="Active pagination",
                )
                ItemFactory(
                    owner=user,
                    category=category,
                    is_giveaway=True,
                    claim_status="claimed",
                    claimed_by=recipient,
                    claimed_at=datetime.now(UTC) - timedelta(days=3),
                    name=f"Needle Past {i}",
                    description="Past pagination",
                )
                ItemFactory(
                    owner=user,
                    category=category,
                    is_giveaway=False,
                    name=f"Needle Lending {i}",
                    description="Regular pagination",
                )
            db.session.commit()

            login_user(client, user.email)
            response = client.get("/profile?tab=my-items&search=needle")

            assert response.status_code == 200
            content = response.data.decode("utf-8")
            assert "giveaway_page=2&amp;tab=my-items&amp;search=needle" in content
            assert "past_giveaway_page=2&amp;tab=my-items&amp;search=needle" in content
            assert "page=2&amp;tab=my-items&amp;search=needle" in content
