from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch

import pytest

from app import db
from app.models import (
    ApiTokenFamily,
    GiveawayInterest,
    Item,
    LoanRequest,
    Message,
    User,
    circle_members,
)
from app.services import account_service, api_token_service
from app.utils.item_visibility import build_item_access_state
from conftest import TEST_PASSWORD
from tests.factories import (
    CircleFactory,
    ConversationFactory,
    GiveawayInterestFactory,
    ItemFactory,
    ItemImageFactory,
    LoanRequestFactory,
    MessageFactory,
    UserFactory,
)


def _delete_account(user):
    with patch("app.services.account_service.send_account_deletion_email"):
        account_service.delete_user_account(user)


class TestAccountService:
    def test_delete_user_account_soft_deletes_and_updates_pending_loans(self, app):
        with app.app_context():
            user = UserFactory(email="delete-me@example.com")
            other_owner = UserFactory()
            other_borrower = UserFactory()

            borrowed_item = ItemFactory(owner=other_owner, is_giveaway=False)
            owned_item = ItemFactory(owner=user, is_giveaway=False)

            outgoing_request = LoanRequestFactory(
                item=borrowed_item,
                borrower=user,
                status="pending",
            )
            incoming_request = LoanRequestFactory(
                item=owned_item,
                borrower=other_borrower,
                status="pending",
            )

            with patch("app.services.account_service.send_account_deletion_email") as mock_email:
                account_service.delete_user_account(user)

            db.session.refresh(outgoing_request)
            db.session.refresh(user)
            assert outgoing_request.status == "canceled"
            assert db.session.get(LoanRequest, incoming_request.id) is None
            assert user.is_deleted is True
            assert user.deleted_at is not None
            assert user.email.startswith("deleted_")
            mock_email.assert_called_once()

    @pytest.mark.parametrize("status", ["approved", "completed"])
    def test_delete_user_account_keeps_loan_history(self, app, status):
        """Past-due approved loans are still out, and returned ones are the borrower's history."""
        with app.app_context():
            user = UserFactory()
            item = ItemFactory(owner=user, is_giveaway=False)
            loan = LoanRequestFactory(
                item=item,
                borrower=UserFactory(),
                status=status,
                start_date=date.today() - timedelta(days=10),
                end_date=date.today() - timedelta(days=1),
            )
            image = ItemImageFactory(item=item)
            db.session.commit()

            _delete_account(user)

            db.session.refresh(item)
            assert item.available is False
            assert item.images == [image]
            assert db.session.get(LoanRequest, loan.id).status == status

    @pytest.mark.parametrize("claim_status", ["pending_pickup", "claimed"])
    def test_delete_user_account_keeps_giveaway_handoffs(self, app, claim_status):
        with app.app_context():
            user = UserFactory()
            recipient = UserFactory()
            giveaway = ItemFactory(
                owner=user,
                is_giveaway=True,
                giveaway_visibility="public",
                claim_status=claim_status,
                claimed_by=recipient,
                claimed_at=datetime.now(UTC) if claim_status == "claimed" else None,
            )
            interest = GiveawayInterestFactory(item=giveaway, user=recipient, status="selected")
            db.session.commit()

            _delete_account(user)

            db.session.refresh(giveaway)
            assert giveaway.claim_status == claim_status
            assert giveaway.claimed_by_id == recipient.id
            assert db.session.get(GiveawayInterest, interest.id).status == "selected"
            assert build_item_access_state(giveaway, recipient)["can_view"] is True

    def test_delete_user_account_keeps_messages_and_denies_pending_request(self, app):
        with app.app_context():
            user = UserFactory()
            borrower = UserFactory()
            item = ItemFactory(owner=user, is_giveaway=False)
            loan = LoanRequestFactory(item=item, borrower=borrower, status="pending")
            message = MessageFactory(
                sender=borrower,
                recipient=user,
                conversation=ConversationFactory(context_type="item", context_id=item.id),
                loan_request=loan,
            )
            db.session.commit()

            _delete_account(user)

            db.session.refresh(loan)
            assert loan.status == "denied"
            assert db.session.get(Message, message.id).conversation.item == item

    def test_delete_user_account_closes_public_giveaway_it_keeps(self, app):
        with app.app_context():
            user = UserFactory()
            asker = UserFactory()
            giveaway = ItemFactory(
                owner=user,
                is_giveaway=True,
                giveaway_visibility="public",
                claim_status="unclaimed",
            )
            GiveawayInterestFactory(item=giveaway, user=asker, status="active")
            MessageFactory(
                sender=asker,
                recipient=user,
                conversation=ConversationFactory(context_type="item", context_id=giveaway.id),
            )
            db.session.commit()

            _delete_account(user)

            db.session.refresh(giveaway)
            assert build_item_access_state(giveaway, asker)["can_view"] is True
            assert build_item_access_state(giveaway, UserFactory())["can_view"] is False

    def test_delete_user_account_removes_items_no_one_else_needs(self, app):
        with app.app_context():
            user = UserFactory()
            ItemFactory(owner=user, is_giveaway=False)
            giveaway = ItemFactory(owner=user, is_giveaway=True, claim_status="unclaimed")
            GiveawayInterestFactory(item=giveaway, user=UserFactory(), status="active")
            db.session.commit()

            _delete_account(user)

            assert user.is_deleted is True
            assert Item.query.filter_by(owner_id=user.id).count() == 0

    def test_delete_user_account_keeps_images_and_sends_no_email_when_commit_fails(self, app):
        with app.app_context():
            user = UserFactory(profile_image_url="https://example.com/profiles/user.jpg")
            db.session.commit()

            with (
                patch("app.services.account_service.delete_file") as mock_delete_file,
                patch("app.services.account_service.send_account_deletion_email") as mock_email,
                patch.object(db.session, "commit", side_effect=RuntimeError("db down")),
                pytest.raises(RuntimeError, match="db down"),
            ):
                account_service.delete_user_account(user)

            mock_delete_file.assert_not_called()
            mock_email.assert_not_called()

    def test_delete_user_account_leaves_nothing_to_sign_in_with(self, app):
        with app.app_context():
            user = UserFactory(is_admin=True)
            other_user = UserFactory()
            user.generate_password_reset_token()
            user.generate_confirmation_token()
            db.session.commit()
            api_token_service.issue_token_bundle(user)
            api_token_service.issue_token_bundle(user)
            api_token_service.issue_token_bundle(other_user)

            with patch("app.services.account_service.send_account_deletion_email"):
                account_service.delete_user_account(user)

            db.session.refresh(user)
            assert user.is_active is False
            assert user.check_password(TEST_PASSWORD) is False
            assert user.is_admin is False
            assert user.password_reset_token is None
            assert user.password_reset_sent_at is None
            assert user.email_confirmation_token is None
            assert user.email_confirmation_sent_at is None

            families = ApiTokenFamily.query.filter_by(user_id=user.id).all()
            assert len(families) == 2
            assert all(family.revoked_at is not None for family in families)
            assert {family.revoke_reason for family in families} == {
                api_token_service.REVOKE_REASON_ACCOUNT_DELETED
            }
            other_family = ApiTokenFamily.query.filter_by(user_id=other_user.id).one()
            assert other_family.revoked_at is None

    def test_delete_user_account_promotes_next_circle_admin(self, app):
        with app.app_context():
            deleting_user = UserFactory()
            next_member = UserFactory()
            circle = CircleFactory()

            db.session.execute(
                circle_members.insert().values(
                    user_id=deleting_user.id,
                    circle_id=circle.id,
                    joined_at=datetime.now(UTC),
                    is_admin=True,
                )
            )
            db.session.execute(
                circle_members.insert().values(
                    user_id=next_member.id,
                    circle_id=circle.id,
                    joined_at=datetime.now(UTC),
                    is_admin=False,
                )
            )
            db.session.commit()

            with patch("app.services.account_service.send_account_deletion_email"):
                account_service.delete_user_account(deleting_user)

            promoted_assoc = (
                db.session.query(circle_members)
                .filter_by(circle_id=circle.id, user_id=next_member.id)
                .first()
            )
            assert promoted_assoc is not None
            assert promoted_assoc.is_admin is True

    def test_delete_user_account_preserves_active_loan_items_and_clears_memberships(self, app):
        with app.app_context():
            deleting_user = UserFactory(
                email="delete-me@example.com",
                profile_image_url="https://example.com/profiles/user.jpg",
            )
            borrower = UserFactory()
            circle = CircleFactory()

            db.session.execute(
                circle_members.insert().values(
                    user_id=deleting_user.id,
                    circle_id=circle.id,
                    joined_at=datetime.now(UTC),
                    is_admin=True,
                )
            )

            active_item = ItemFactory(owner=deleting_user, is_giveaway=False, available=True)
            LoanRequestFactory(
                item=active_item,
                borrower=borrower,
                status="approved",
                end_date=date.today(),
            )

            pending_item = ItemFactory(owner=deleting_user, is_giveaway=False, available=True)
            pending_request = LoanRequestFactory(
                item=pending_item,
                borrower=borrower,
                status="pending",
            )
            pending_request_id = pending_request.id
            db.session.commit()

            with patch("app.services.account_service.delete_file") as mock_delete_file:
                with patch("app.services.account_service.send_account_deletion_email"):
                    account_service.delete_user_account(deleting_user)

            db.session.refresh(active_item)
            deleted_user = db.session.get(User, deleting_user.id)

            assert active_item.owner_id == deleting_user.id
            assert active_item.available is False
            assert db.session.get(LoanRequest, pending_request_id) is None
            assert deleted_user.is_deleted is True
            assert deleted_user.email.startswith("deleted_")
            assert deleted_user.circles == []
            mock_delete_file.assert_called_once_with("https://example.com/profiles/user.jpg")
