# pylint: disable=not-callable

import secrets
import uuid
from datetime import UTC, datetime

from flask import url_for
from flask_login import UserMixin
from item_appraiser import Appraisal
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import INET, JSONB, UUID
from werkzeug.security import check_password_hash, generate_password_hash

from app import db

# Association table for many-to-many relationship between Users and Circles
circle_members = db.Table(
    "circle_members",
    db.Column("user_id", UUID(as_uuid=True), db.ForeignKey("users.id"), primary_key=True),
    db.Column("circle_id", UUID(as_uuid=True), db.ForeignKey("circle.id"), primary_key=True),
    db.Column("joined_at", db.DateTime, default=func.now()),
    db.Column("is_admin", db.Boolean, default=False),
)

item_tags = db.Table(
    "item_tags",
    db.Column("item_id", UUID(as_uuid=True), db.ForeignKey("item.id"), primary_key=True),
    db.Column("tag_id", UUID(as_uuid=True), db.ForeignKey("tag.id"), primary_key=True),
)


class User(UserMixin, db.Model):
    __tablename__ = "users"
    DIGEST_FREQUENCY_NONE = "none"
    DIGEST_FREQUENCY_DAILY = "daily"
    DIGEST_FREQUENCY_WEEKLY = "weekly"
    DIGEST_FREQUENCY_CHOICES = [
        DIGEST_FREQUENCY_NONE,
        DIGEST_FREQUENCY_DAILY,
        DIGEST_FREQUENCY_WEEKLY,
    ]

    id = db.Column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, unique=True, nullable=False
    )
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)

    first_name = db.Column(db.String(50), nullable=False)
    last_name = db.Column(db.String(50), nullable=False)
    about_me = db.Column(db.Text, default="")
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)
    geocoded_at = db.Column(db.DateTime, nullable=True)
    geocoding_failed = db.Column(db.Boolean, default=False, nullable=False)
    profile_image_url = db.Column(db.String(500), nullable=True)
    email_confirmed = db.Column(db.Boolean, default=False, nullable=False)
    email_confirmation_token = db.Column(db.String(128), nullable=True)
    email_confirmation_sent_at = db.Column(db.DateTime, nullable=True)
    password_reset_token = db.Column(db.String(128), nullable=True)
    password_reset_sent_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=func.now())
    last_login = db.Column(db.DateTime, nullable=True)
    is_deleted = db.Column(db.Boolean, default=False, nullable=False)
    deleted_at = db.Column(db.DateTime, nullable=True)
    is_admin = db.Column(db.Boolean, default=False, nullable=False)
    is_public_showcase = db.Column(db.Boolean, default=False, nullable=False)
    # Not a person: see app.services.system_account.
    is_system = db.Column(db.Boolean, default=False, server_default=db.false(), nullable=False)
    vacation_mode = db.Column(db.Boolean, default=False, nullable=False)
    digest_frequency = db.Column(db.String(20), default=DIGEST_FREQUENCY_WEEKLY, nullable=False)
    digest_radius_miles = db.Column(db.Integer, default=10, nullable=False)
    digest_include_giveaways = db.Column(db.Boolean, default=True, nullable=False)
    digest_include_requests = db.Column(db.Boolean, default=True, nullable=False)
    digest_include_circle_joins = db.Column(db.Boolean, default=True, nullable=False)
    digest_include_loans = db.Column(db.Boolean, default=True, nullable=False)
    digest_giveaways_include_public = db.Column(db.Boolean, default=True, nullable=False)
    digest_requests_include_public = db.Column(db.Boolean, default=True, nullable=False)
    digest_last_sent_at = db.Column(db.DateTime, nullable=True)
    # Skip notification emails whenever the same news was sent as a push notification.
    push_replaces_email = db.Column(
        db.Boolean, default=False, server_default=db.false(), nullable=False
    )
    failed_login_attempts = db.Column(db.Integer, default=0, nullable=False)
    lockout_count = db.Column(db.Integer, default=0, nullable=False)
    locked_until = db.Column(db.DateTime, nullable=True)

    @property
    def profile_image(self):
        return self.profile_image_url or url_for("static", filename="img/generic_user_avatar.png")

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    @property
    def is_active(self):
        """Flask-Login's account-enabled flag: deleted and system accounts cannot be signed in."""
        return not (self.is_deleted or self.is_system)

    @property
    def can_moderate(self):
        """Whether the user may review reports and act on them."""
        return self.is_admin

    @classmethod
    def active_moderators(cls):
        """Everyone who should hear about a new report; keep in step with can_moderate."""
        return cls.query.filter_by(is_admin=True, is_deleted=False).all()

    @property
    def is_geocoded(self):
        """Returns True if user has valid latitude and longitude"""
        return self.latitude is not None and self.longitude is not None

    def distance_to(self, other_user):
        """Calculate distance in miles to another user using Haversine formula"""
        if not (self.is_geocoded and other_user.is_geocoded):
            return None

        from app.utils.geocoding import calculate_distance

        return calculate_distance(
            self.latitude, self.longitude, other_user.latitude, other_user.longitude
        )

    def shared_circles_with(self, other_user):
        """Return shared circles with another user in a stable display order."""
        if not other_user:
            return []

        other_circle_ids = {circle.id for circle in other_user.circles}
        shared_circles = [circle for circle in self.circles if circle.id in other_circle_ids]
        return sorted(shared_circles, key=lambda circle: circle.name.casefold())

    def shares_circle_with(self, other_user):
        """
        Check if current user shares at least one circle with another user.

        Args:
            other_user: User object to check against

        Returns:
            True if users share at least one circle, False otherwise
        """
        return bool(self.shared_circles_with(other_user))

    def has_conversation_with(self, other_user):
        """
        Check whether self and another user share a message conversation.

        Requesting a loan, expressing interest in a giveaway, and replying to
        an item request all open a conversation, so this covers every way two
        people transact on Meutch — and it keeps working after the item is
        returned or handed off, when they may still need to reach each other.

        Args:
            other_user: User object to check against

        Returns:
            True if the two users are participants in the same conversation
        """
        if not other_user:
            return False

        my_conversation_ids = select(ConversationParticipant.conversation_id).where(
            ConversationParticipant.user_id == self.id
        )
        return db.session.query(
            ConversationParticipant.query.filter(
                ConversationParticipant.user_id == other_user.id,
                ConversationParticipant.conversation_id.in_(my_conversation_ids),
            ).exists()
        ).scalar()

    def administers_pending_join_request_from(self, other_user):
        """
        Check whether other_user is waiting to join a circle self administers.

        A circle admin has to size up a stranger before approving them, and the
        join-request email already points admins at the requester's profile, so
        a pending request grants profile access for as long as it is pending.

        Args:
            other_user: User object to check against

        Returns:
            True if other_user has a pending join request to a circle self
            administers
        """
        if not other_user:
            return False

        my_admin_circle_ids = select(circle_members.c.circle_id).where(
            circle_members.c.user_id == self.id,
            circle_members.c.is_admin.is_(True),
        )
        return db.session.query(
            CircleJoinRequest.query.filter(
                CircleJoinRequest.user_id == other_user.id,
                CircleJoinRequest.status == "pending",
                CircleJoinRequest.circle_id.in_(my_admin_circle_ids),
            ).exists()
        ).scalar()

    def get_shared_circle_user_ids_query(self):
        """
        Get a SQL select statement for user IDs who share circles with this user.

        This method returns a SQLAlchemy select statement that can be used in queries
        to filter items or other data to only those from users who share at least one
        circle with the current user.

        Returns:
            SQLAlchemy select statement that yields user IDs, or None if user has no circles
        """
        from sqlalchemy import select

        user_circle_ids = [circle.id for circle in self.circles]

        if not user_circle_ids:
            return None

        return (
            select(circle_members.c.user_id)
            .where(circle_members.c.circle_id.in_(user_circle_ids))
            .distinct()
        )

    def can_update_location(self):
        """Check if user can update their location (limited to one successful geolocation per day)"""
        # If no previous geocoding attempt, allow update
        if not self.geocoded_at:
            return True

        # If last geocoding failed, allow retry regardless of timing
        if self.geocoding_failed:
            return True

        # If last geocoding succeeded, enforce daily limit
        from datetime import timedelta

        # Ensure geocoded_at is timezone-aware for comparison
        geocoded_at_utc = (
            self.geocoded_at.replace(tzinfo=UTC)
            if self.geocoded_at.tzinfo is None
            else self.geocoded_at
        )
        time_since_last_successful_update = datetime.now(UTC) - geocoded_at_utc
        return time_since_last_successful_update >= timedelta(days=1)

    def get_active_loans_as_borrower(self):
        """Returns items user is currently borrowing"""
        return (
            Item.query.join(LoanRequest)
            .filter(LoanRequest.borrower_id == self.id, LoanRequest.status == "approved")
            .all()
        )

    def get_active_loans_as_owner(self):
        """Returns items user is currently lending"""
        return (
            Item.query.join(LoanRequest)
            .filter(Item.owner_id == self.id, LoanRequest.status == "approved")
            .all()
        )

    def generate_confirmation_token(self):
        """Generate a secure token for email confirmation"""
        self.email_confirmation_token = secrets.token_urlsafe(32)
        self.email_confirmation_sent_at = datetime.now(UTC)
        return self.email_confirmation_token

    def confirm_email(self, token):
        """Confirm email with the provided token"""
        if self.email_confirmation_token and secrets.compare_digest(
            self.email_confirmation_token, token
        ):
            self.email_confirmed = True
            self.email_confirmation_token = None
            self.email_confirmation_sent_at = None
            return True
        return False

    def is_confirmed(self):
        """Check if email is confirmed"""
        return self.email_confirmed

    def generate_password_reset_token(self):
        """Generate a secure token for password reset"""
        self.password_reset_token = secrets.token_urlsafe(32)
        self.password_reset_sent_at = datetime.now(UTC)
        return self.password_reset_token

    def reset_password(self, token, new_password):
        """Reset password with the provided token"""
        if self.password_reset_token and secrets.compare_digest(self.password_reset_token, token):
            # Check if token is not too old (1 hour)
            if self.password_reset_sent_at:
                from datetime import timedelta

                # Ensure password_reset_sent_at is timezone-aware for comparison
                reset_sent_at_utc = (
                    self.password_reset_sent_at.replace(tzinfo=UTC)
                    if self.password_reset_sent_at.tzinfo is None
                    else self.password_reset_sent_at
                )
                token_age = datetime.now(UTC) - reset_sent_at_utc
                if token_age > timedelta(hours=1):
                    return False

            self.set_password(new_password)
            self.password_reset_token = None
            self.password_reset_sent_at = None
            return True
        return False

    def set_password(self, password):
        """Set password hash"""
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        """Check password against hash"""
        return check_password_hash(self.password_hash, password)

    def get_outstanding_loans_summary(self):
        """Get summary of outstanding loans for account deletion warning"""
        # Active loans as borrower (overdue approved loans count too)
        borrowing = LoanRequest.query.filter_by(borrower_id=self.id, status="approved").count()

        # Active loans as owner
        lending = (
            LoanRequest.query.join(Item)
            .filter(Item.owner_id == self.id, LoanRequest.status == "approved")
            .count()
        )

        # Pending requests as borrower
        pending_borrowing = LoanRequest.query.filter_by(
            borrower_id=self.id, status="pending"
        ).count()

        # Pending requests as owner
        pending_lending = (
            LoanRequest.query.join(Item)
            .filter(Item.owner_id == self.id, LoanRequest.status == "pending")
            .count()
        )

        return {
            "active_borrowing": borrowing,
            "active_lending": lending,
            "pending_borrowing": pending_borrowing,
            "pending_lending": pending_lending,
            "has_outstanding": borrowing + lending + pending_borrowing + pending_lending > 0,
        }

    def delete_account(self):
        """Compatibility wrapper for the shared account deletion workflow."""
        from app.services.account_service import delete_user_account

        delete_user_account(self)

    # Relationships
    items = db.relationship("Item", foreign_keys="Item.owner_id", backref="owner", lazy=True)
    circles = db.relationship("Circle", secondary=circle_members, back_populates="members")

    # Friendships will go here later
    def __repr__(self):
        return f"<User {self.email}>"


class ApiTokenFamily(db.Model):
    __tablename__ = "api_token_family"

    id = db.Column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, unique=True, nullable=False
    )
    user_id = db.Column(
        UUID(as_uuid=True), db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    current_refresh_jti = db.Column(db.String(36), nullable=False, unique=True, index=True)
    current_refresh_expires_at = db.Column(db.DateTime, nullable=False)
    revoked_at = db.Column(db.DateTime, nullable=True)
    revoke_reason = db.Column(db.String(50), nullable=True)
    created_at = db.Column(db.DateTime, default=func.now(), nullable=False)

    user = db.relationship("User", backref="api_token_families")

    def revoke(self, reason):
        """Mark the token family revoked once."""
        if self.revoked_at is not None:
            return

        self.revoked_at = datetime.now(UTC)
        self.revoke_reason = reason


class ApiTokenBlocklist(db.Model):
    __tablename__ = "api_token_blocklist"

    id = db.Column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, unique=True, nullable=False
    )
    jti = db.Column(db.String(36), nullable=False, unique=True, index=True)
    user_id = db.Column(
        UUID(as_uuid=True), db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    family_id = db.Column(
        UUID(as_uuid=True), db.ForeignKey("api_token_family.id", ondelete="CASCADE"), nullable=True
    )
    token_type = db.Column(db.String(20), nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    revoked_at = db.Column(db.DateTime, default=func.now(), nullable=False)
    reason = db.Column(db.String(50), nullable=True)

    user = db.relationship("User", backref="api_revoked_tokens")
    family = db.relationship("ApiTokenFamily", backref="revoked_tokens")


class PushDevice(db.Model):
    """Where to send push notifications for one app login session."""

    __tablename__ = "push_device"
    PLATFORM_CHOICES = ["ios", "android"]

    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Tied to the session so that ending it, however that happens, ends its notifications.
    family_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey("api_token_family.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    token = db.Column(db.String(255), nullable=False, unique=True)
    platform = db.Column(db.String(10), nullable=False)
    created_at = db.Column(db.DateTime, server_default=func.now(), nullable=False)


class PushTicket(db.Model):
    """A sent push notification whose delivery receipt has not been checked yet."""

    __tablename__ = "push_ticket"

    id = db.Column(db.String(64), primary_key=True)
    token = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, server_default=func.now(), nullable=False, index=True)


class Item(db.Model):
    __tablename__ = "item"
    id = db.Column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, unique=True, nullable=False
    )
    name = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text)
    owner_id = db.Column(UUID(as_uuid=True), db.ForeignKey("users.id"), nullable=False)
    available = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=func.now())
    creation_token = db.Column(UUID(as_uuid=True), unique=True, nullable=True)
    category_id = db.Column(UUID(as_uuid=True), db.ForeignKey("category.id"), nullable=False)
    loan_requests = db.relationship("LoanRequest", backref="item")
    is_giveaway = db.Column(db.Boolean, nullable=False, default=False, server_default="false")
    giveaway_visibility = db.Column(db.String(20), nullable=True)  # 'default' or 'public'
    claim_status = db.Column(
        db.String(20), nullable=True
    )  # 'unclaimed', 'pending_pickup', 'claimed'
    claimed_by_id = db.Column(
        UUID(as_uuid=True), db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    claimed_at = db.Column(
        db.DateTime, nullable=True
    )  # Only set when handoff confirmed (pending_pickup → claimed)

    # Relationships
    claimed_by = db.relationship("User", foreign_keys=[claimed_by_id], backref="claimed_giveaways")
    images = db.relationship(
        "ItemImage",
        backref="item",
        order_by="ItemImage.position",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="select",
    )
    appraisal = db.relationship(
        "ItemAppraisal",
        back_populates="item",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    @property
    def photo_url(self):
        """The item's first real photo, or None (no placeholder)."""
        return self.images[0].url if self.images else None

    @property
    def image(self):
        return self.photo_url or url_for("static", filename="img/default_item_photo.png")

    @property
    def current_loan(self):
        return (
            LoanRequest.query.filter_by(item_id=self.id, status="approved")
            .order_by(LoanRequest.end_date.desc())
            .first()
        )

    @property
    def owner_name(self):
        """Returns owner name or 'Deleted User' if owner is None"""
        return self.owner.full_name if self.owner else "Deleted User"

    @property
    def claimed_by_name(self):
        """Returns claimed giveaway recipient name or 'Deleted User' if unavailable."""
        if self.claimed_by and not self.claimed_by.is_deleted:
            return self.claimed_by.full_name
        return "Deleted User"

    @property
    def messages(self):
        """Return all messages about this item, looked up through conversations."""
        return (
            Message.query.join(Conversation)
            .filter(
                Conversation.context_type == "item",
                Conversation.context_id == self.id,
            )
            .all()
        )

    def __repr__(self):
        return f"<Item {self.name}>"


class ItemImage(db.Model):
    """Images associated with an item, supporting multiple photos per item."""

    __tablename__ = "item_image"

    id = db.Column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, unique=True, nullable=False
    )
    item_id = db.Column(
        UUID(as_uuid=True), db.ForeignKey("item.id", ondelete="CASCADE"), nullable=False
    )
    url = db.Column(db.String(500), nullable=False)
    position = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, default=func.now())

    def __repr__(self):
        return f"<ItemImage item_id={self.item_id} position={self.position}>"


class ItemAppraisal(db.Model):
    """The current item_appraiser estimate for an item. Derived values come from the library."""

    __tablename__ = "item_appraisal"

    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    item_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey("item.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    new_price_usd = db.Column(db.Numeric(12, 2), nullable=False)
    unit_new_price_usd = db.Column(db.Numeric(12, 4), nullable=True)
    quantity = db.Column(db.Integer, nullable=True)
    condition = db.Column(db.String(16), nullable=False)
    resale_demand = db.Column(db.String(16), nullable=False)
    confidence = db.Column(db.String(16), nullable=True)
    footprint_category = db.Column(db.String(64), nullable=True)
    release_year = db.Column(db.Integer, nullable=True)
    assumption = db.Column(db.Text, nullable=False, default="")
    # Sorted, comma-separated Impact values, e.g. "climate,money".
    impacts = db.Column(db.String(64), nullable=False)
    fingerprint = db.Column(db.String(64), nullable=False, index=True)
    model_version = db.Column(db.String(100), nullable=False)
    model_fingerprint = db.Column(db.String(100), nullable=True)
    estimated_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(db.DateTime, default=func.now(), nullable=False)
    updated_at = db.Column(db.DateTime, default=func.now(), onupdate=func.now(), nullable=False)

    item = db.relationship("Item", back_populates="appraisal")

    def update_from_appraisal(self, appraisal):
        """Copy an item_appraiser.Appraisal's raw fields onto this row."""
        data = appraisal.to_dict()
        self.new_price_usd = data["new_price_usd"]
        self.unit_new_price_usd = data["unit_new_price_usd"]
        self.quantity = data["quantity"]
        self.condition = data["condition"]
        self.resale_demand = data["resale_demand"]
        self.confidence = data["confidence"]
        self.footprint_category = data["footprint_category"]
        self.release_year = data["release_year"]
        self.assumption = data["assumption"]
        self.impacts = ",".join(data["impacts"])
        self.fingerprint = data["fingerprint"]
        self.model_version = data["model_version"]
        self.model_fingerprint = data["model_fingerprint"]
        self.estimated_at = appraisal.estimated_at

    def to_appraisal(self):
        """Rebuild the item_appraiser.Appraisal this row was stored from."""
        unit_price = self.unit_new_price_usd
        return Appraisal.from_dict(
            {
                "new_price_usd": float(self.new_price_usd),
                "unit_new_price_usd": float(unit_price) if unit_price is not None else None,
                "quantity": self.quantity,
                "condition": self.condition,
                "resale_demand": self.resale_demand,
                "confidence": self.confidence,
                "footprint_category": self.footprint_category,
                "release_year": self.release_year,
                "assumption": self.assumption,
                "impacts": self.impacts.split(",") if self.impacts else [],
                "fingerprint": self.fingerprint,
                "model_version": self.model_version,
                "model_fingerprint": self.model_fingerprint,
                "estimated_at": self.estimated_at,
            }
        )

    def __repr__(self):
        return f"<ItemAppraisal item_id={self.item_id}>"


class ImpactEvent(db.Model):
    """One completed loan or giveaway. Rows outlive the item, loan and users they point to."""

    __tablename__ = "impact_event"
    __table_args__ = (
        db.CheckConstraint("kind IN ('loan', 'giveaway')", name="ck_impact_event_kind"),
        db.Index(
            "uq_impact_event_giveaway_item",
            "item_id",
            unique=True,
            postgresql_where=db.text("kind = 'giveaway'"),
        ),
    )

    KIND_LOAN = "loan"
    KIND_GIVEAWAY = "giveaway"

    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    kind = db.Column(db.String(16), nullable=False)
    occurred_at = db.Column(db.DateTime(timezone=True), nullable=False, index=True)
    item_id = db.Column(
        UUID(as_uuid=True), db.ForeignKey("item.id", ondelete="SET NULL"), nullable=True, index=True
    )
    loan_request_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey("loan_request.id", ondelete="SET NULL"),
        nullable=True,
        unique=True,
    )
    beneficiary_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    provider_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    item_name = db.Column(db.String(100), nullable=False)
    category_name = db.Column(db.String(50), nullable=False)
    # Appraisal inputs, NULL until the event is filled.
    new_price_usd = db.Column(db.Numeric(12, 2), nullable=True)
    quantity = db.Column(db.Integer, nullable=True)
    condition = db.Column(db.String(16), nullable=True)
    resale_demand = db.Column(db.String(16), nullable=True)
    footprint_category = db.Column(db.String(64), nullable=True)
    release_year = db.Column(db.Integer, nullable=True)
    model_version = db.Column(db.String(100), nullable=True)
    usd_saved = db.Column(db.Numeric(12, 2), nullable=True)
    kg_co2e_avoided = db.Column(db.Numeric(12, 3), nullable=True)
    policy_version = db.Column(db.String(32), nullable=True)
    created_at = db.Column(db.DateTime, default=func.now(), nullable=False)

    # No backrefs, so ORM deletes of these rows leave events to the database's SET NULL.
    item = db.relationship("Item")
    loan_request = db.relationship("LoanRequest")
    beneficiary = db.relationship("User", foreign_keys=[beneficiary_id])
    provider = db.relationship("User", foreign_keys=[provider_id])

    def __repr__(self):
        return f"<ImpactEvent {self.kind} item_id={self.item_id}>"


class GiveawayInterest(db.Model):
    """Track users who have expressed interest in claiming a giveaway item"""

    __tablename__ = "giveaway_interest"

    id = db.Column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, unique=True, nullable=False
    )
    item_id = db.Column(
        UUID(as_uuid=True), db.ForeignKey("item.id", ondelete="CASCADE"), nullable=False
    )
    user_id = db.Column(
        UUID(as_uuid=True), db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    created_at = db.Column(db.DateTime, nullable=False, default=func.now())
    message = db.Column(db.Text, nullable=True)  # Optional "why I want this" message
    status = db.Column(db.String(20), nullable=False, default="active")  # 'active' or 'selected'

    # Relationships - passive_deletes tells SQLAlchemy to let the database handle CASCADE
    item = db.relationship("Item", backref="giveaway_interests", passive_deletes=True)
    user = db.relationship("User", backref="giveaway_interests", passive_deletes=True)

    # Unique constraint - one interest per user per item
    __table_args__ = (
        db.UniqueConstraint("item_id", "user_id", name="uq_giveaway_interest_item_user"),
    )

    def __repr__(self):
        return (
            f"<GiveawayInterest item_id={self.item_id} user_id={self.user_id} status={self.status}>"
        )


class Circle(db.Model):
    __table_args__ = (
        db.CheckConstraint(
            "(NOT is_regional AND regional_radius_miles IS NULL) OR "
            "(is_regional AND regional_radius_miles BETWEEN 1 AND 100)",
            name="ck_circle_regional_radius",
        ),
        db.CheckConstraint(
            "NOT is_regional OR circle_type = 'open'",
            name="ck_circle_regional_requires_open",
        ),
        db.CheckConstraint(
            "NOT is_regional OR (latitude IS NOT NULL AND longitude IS NOT NULL)",
            name="ck_circle_regional_requires_coordinates",
        ),
    )

    id = db.Column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, unique=True, nullable=False
    )
    name = db.Column(db.String(100), nullable=False, unique=True)
    description = db.Column(db.Text, nullable=True)
    circle_type = db.Column(db.String(20), default="open", nullable=False)  # open, closed, secret
    created_at = db.Column(db.DateTime, default=func.now())
    image_url = db.Column(db.String(500), nullable=True)
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)
    is_regional = db.Column(db.Boolean, default=False, nullable=False)
    regional_radius_miles = db.Column(db.Integer, nullable=True)

    members = db.relationship("User", secondary=circle_members, back_populates="circles")

    def __repr__(self):
        return f"<Circle {self.name}>"

    def membership_of(self, user):
        """Return *user*'s ``circle_members`` row for this circle, or ``None``.

        One lookup answers both "is a member" and "is an admin"; callers that
        need both should take the row once rather than asking twice.
        """
        if user is None or getattr(user, "id", None) is None:
            return None
        return (
            db.session.query(circle_members).filter_by(user_id=user.id, circle_id=self.id).first()
        )

    def is_admin(self, user):
        member = self.membership_of(user)
        return bool(member.is_admin) if member else False

    def has_member(self, user):
        """Return whether *user* belongs to this circle.

        Prefer this over ``user in circle.members`` for a read-only check: the
        relationship loads every member row to answer it, which turns a list of
        circles into one full membership load apiece.
        """
        return self.membership_of(user) is not None

    @property
    def image(self):
        return self.image_url or url_for("static", filename="img/default_item_photo.png")

    @property
    def is_geocoded(self):
        """Returns True if circle has valid latitude and longitude"""
        return self.latitude is not None and self.longitude is not None

    def distance_to_user(self, user):
        """Calculate distance in miles from circle center to a user using Haversine formula"""
        if not (self.is_geocoded and user.is_geocoded):
            return None

        from app.utils.geocoding import calculate_distance

        return calculate_distance(self.latitude, self.longitude, user.latitude, user.longitude)

    @property
    def requires_join_approval(self):
        return self.circle_type in ["closed", "secret"]


# Taking ``len(circle.members)`` loads every member row just to count it, so any
# list of circles becomes an N+1.  A correlated subquery rides along with the
# circle's own SELECT instead.  Note that it reflects committed membership, not
# pending changes in the session, so mutation code that adds or removes members
# and then checks the size should keep using ``circle.members``.
Circle.member_count = db.column_property(
    select(func.count(circle_members.c.user_id))
    .where(circle_members.c.circle_id == Circle.id)
    .correlate_except(circle_members)
    .scalar_subquery()
)


class Category(db.Model):
    __tablename__ = "category"
    id = db.Column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, unique=True, nullable=False
    )

    name = db.Column(db.String(50), unique=True, nullable=False, index=True)

    items = db.relationship("Item", backref="category", lazy=True)

    def __repr__(self):
        return f"<Category {self.name}>"


class Tag(db.Model):
    __tablename__ = "tag"
    id = db.Column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, unique=True, nullable=False
    )
    name = db.Column(db.String(50), unique=True, nullable=False, index=True)
    items = db.relationship("Item", secondary=item_tags, backref=db.backref("tags"))

    def __repr__(self):
        return f"<Tag {self.name}>"


class LoanRequest(db.Model):
    id = db.Column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, unique=True, nullable=False
    )
    item_id = db.Column(UUID(as_uuid=True), db.ForeignKey("item.id"), nullable=False)
    borrower_id = db.Column(UUID(as_uuid=True), db.ForeignKey("users.id"), nullable=True)
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)
    status = db.Column(
        db.String(20), default="pending"
    )  # pending, approved, canceled, denied, completed
    created_at = db.Column(db.DateTime, default=func.now())

    # Email reminder tracking fields
    due_soon_reminder_sent = db.Column(db.DateTime, nullable=True)
    due_date_reminder_sent = db.Column(db.DateTime, nullable=True)
    last_overdue_reminder_sent = db.Column(db.DateTime, nullable=True)
    overdue_reminder_count = db.Column(db.Integer, default=0, nullable=False)

    borrower = db.relationship("User", foreign_keys=[borrower_id], backref="loan_requests")

    @property
    def borrower_name(self):
        """Returns borrower name or 'Deleted User' if borrower is None"""
        return self.borrower.full_name if self.borrower else "Deleted User"

    def days_until_due(self):
        """Returns number of days until due date (negative if overdue)"""
        from datetime import date

        today = date.today()
        return (self.end_date - today).days

    def is_due_soon(self):
        """Returns True if loan is due within 3 days (including today)"""
        days = self.days_until_due()
        return 0 <= days <= 3

    def is_overdue(self):
        """Returns True if loan is past due date"""
        return self.days_until_due() < 0

    def days_overdue(self):
        """Returns number of days overdue (0 if not overdue)"""
        days = self.days_until_due()
        return abs(days) if days < 0 else 0

    @property
    def due_state(self):
        """Returns a string representing the due state of the loan.

        Returns None for non-approved loans. For approved loans, returns one of:
        'overdue', 'due_today', 'due_soon', 'on_time'.
        """
        if self.status != "approved":
            return None

        if self.is_overdue():
            return "overdue"

        days = self.days_until_due()
        if days == 0:
            return "due_today"
        if self.is_due_soon():
            return "due_soon"
        return "on_time"

    @property
    def pending_extension_request(self):
        """Returns the pending extension request for this loan, if any.

        The partial unique index allows at most one pending request per loan.
        """
        return next((req for req in self.extension_requests if req.status == "pending"), None)

    @property
    def has_pending_extension(self):
        """Returns True when this loan has a pending extension request."""
        return self.pending_extension_request is not None

    def __repr__(self):
        return f"<LoanRequest {self.id} for Item {self.item_id} by User {self.borrower_id}>"


class LoanExtensionRequest(db.Model):
    id = db.Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        unique=True,
        nullable=False,
    )
    loan_request_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey("loan_request.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # The loan's due date when the request was made.  Approving the request
    # overwrites loan.end_date, so the thread needs this to show what changed.
    previous_end_date = db.Column(db.Date, nullable=False)
    proposed_end_date = db.Column(db.Date, nullable=False)
    message = db.Column(db.Text, nullable=False)
    # pending, approved, denied, canceled (the loan ended before the owner answered)
    status = db.Column(db.String(20), default="pending", nullable=False)
    created_at = db.Column(db.DateTime, default=func.now(), nullable=False)
    responded_at = db.Column(db.DateTime, nullable=True)

    # At most one pending request per loan.  Without this, two simultaneous
    # submissions both pass the has_pending_extension check and insert; the
    # owner then resolves one and the other stays pending forever, which
    # permanently blocks the borrower from asking again.
    __table_args__ = (
        db.Index(
            "uq_loan_extension_request_pending",
            "loan_request_id",
            unique=True,
            postgresql_where=db.text("status = 'pending'"),
        ),
    )

    # passive_deletes lets the database-level ON DELETE CASCADE clean these up,
    # which also covers the bulk LoanRequest deletes in item and account teardown.
    loan_request = db.relationship(
        "LoanRequest",
        backref=db.backref("extension_requests", passive_deletes=True),
    )

    def __repr__(self):
        return f"<LoanExtensionRequest {self.id} for LoanRequest {self.loan_request_id}>"


class Feedback(db.Model):
    id = db.Column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, unique=True, nullable=False
    )
    loan_request_id = db.Column(
        UUID(as_uuid=True), db.ForeignKey("loan_request.id"), nullable=False
    )
    reviewer_id = db.Column(UUID(as_uuid=True), db.ForeignKey("users.id"), nullable=False)
    rating = db.Column(db.String(10))  # good, neutral, bad
    comment = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=func.now())


class Conversation(db.Model):
    __tablename__ = "conversations"
    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    context_type = db.Column(db.String(20), nullable=False)  # 'item', 'request', 'circle'
    context_id = db.Column(UUID(as_uuid=True), nullable=False)
    created_at = db.Column(db.DateTime, default=func.now())
    participants = db.relationship(
        "ConversationParticipant", backref="conversation", lazy="dynamic"
    )
    messages = db.relationship("Message", backref="conversation", lazy="dynamic")

    @property
    def item(self):
        if self.context_type == "item":
            return db.session.get(Item, self.context_id)
        return None

    @property
    def request(self):
        if self.context_type == "request":
            return db.session.get(ItemRequest, self.context_id)
        return None

    @property
    def circle(self):
        if self.context_type == "circle":
            return db.session.get(Circle, self.context_id)
        return None

    def other_participant(self, viewer_id):
        """Return the ConversationParticipant row for the user who is NOT viewer_id."""
        return ConversationParticipant.query.filter(
            ConversationParticipant.conversation_id == self.id,
            ConversationParticipant.user_id != viewer_id,
        ).first()

    @property
    def can_reply(self):
        """Whether participants may write back; nobody reads the system account's inbox."""
        return not any(participant.user.is_system for participant in self.participants)

    def __repr__(self):
        return f"<Conversation {self.id} {self.context_type}:{self.context_id}>"


class ConversationParticipant(db.Model):
    __tablename__ = "conversation_participants"
    __table_args__ = (
        db.UniqueConstraint("conversation_id", "user_id", name="uq_conversation_participant"),
    )
    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    conversation_id = db.Column(
        UUID(as_uuid=True), db.ForeignKey("conversations.id"), nullable=False
    )
    user_id = db.Column(UUID(as_uuid=True), db.ForeignKey("users.id"), nullable=False)
    is_archived = db.Column(db.Boolean, nullable=False, default=False, server_default="false")
    archived_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=func.now())
    user = db.relationship("User", backref="conversation_participants")

    def __repr__(self):
        return (
            f"<ConversationParticipant conv={self.conversation_id} "
            f"user={self.user_id} archived={self.is_archived}>"
        )


class Message(db.Model):
    __tablename__ = "messages"

    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    sender_id = db.Column(UUID(as_uuid=True), db.ForeignKey("users.id"), nullable=False)
    recipient_id = db.Column(UUID(as_uuid=True), db.ForeignKey("users.id"), nullable=False)
    conversation_id = db.Column(
        UUID(as_uuid=True), db.ForeignKey("conversations.id"), nullable=False
    )
    body = db.Column(db.Text, nullable=False)
    timestamp = db.Column(db.DateTime, default=func.now())
    is_read = db.Column(db.Boolean, default=False)
    parent_id = db.Column(UUID(as_uuid=True), db.ForeignKey("messages.id"), nullable=True)
    loan_request_id = db.Column(UUID(as_uuid=True), db.ForeignKey("loan_request.id"), nullable=True)
    # Set on the borrower's extension request message, so the thread can show
    # the request's dates and live status instead of the plain message body.
    loan_extension_request_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey("loan_extension_request.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    loan_request = db.relationship("LoanRequest", backref="messages")
    loan_extension_request = db.relationship(
        "LoanExtensionRequest",
        backref=db.backref("messages", passive_deletes=True),
    )

    sender = db.relationship("User", foreign_keys=[sender_id], backref="sent_messages")
    recipient = db.relationship("User", foreign_keys=[recipient_id], backref="received_messages")
    parent = db.relationship("Message", remote_side=[id], backref="replies")

    @property
    def is_loan_request_message(self):
        """Returns True if this message is related to a loan request"""
        return self.loan_request_id is not None

    @property
    def is_request_message(self):
        """Returns True if this message belongs to a request conversation."""
        return self.conversation.context_type == "request"

    @property
    def is_circle_message(self):
        """Returns True if this message belongs to a circle conversation."""
        return self.conversation.context_type == "circle"

    @property
    def has_pending_action(self):
        """Returns True if message needs action (pending request or unread)"""
        if self.loan_request and self.loan_request.status == "pending":
            # For owner: show pending if they haven't responded
            if self.recipient_id == self.conversation.item.owner_id:
                return not self.is_read
            # For borrower: show pending until request is processed
            return True
        return not self.is_read

    def __repr__(self):
        return f"<Message from {self.sender_id} to {self.recipient_id} at {self.timestamp}>"


class CircleJoinRequest(db.Model):
    __tablename__ = "circle_join_requests"
    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    circle_id = db.Column(UUID(as_uuid=True), db.ForeignKey("circle.id"), nullable=False)
    user_id = db.Column(UUID(as_uuid=True), db.ForeignKey("users.id"), nullable=False)
    message = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(20), default="pending")  # pending, approved, rejected
    created_at = db.Column(db.DateTime, default=func.now())
    # For support only. Never show the requester who decided.
    decided_by_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey("users.id", name="fk_circle_join_requests_decided_by_id_users"),
        nullable=True,
    )
    decided_at = db.Column(db.DateTime, nullable=True)
    decision_message = db.Column(db.Text, nullable=True)

    circle = db.relationship(
        "Circle", backref=db.backref("join_requests", cascade="all, delete-orphan")
    )
    user = db.relationship("User", foreign_keys=[user_id], backref="circle_join_requests")
    decided_by = db.relationship("User", foreign_keys=[decided_by_id])


class UserWebLink(db.Model):
    __tablename__ = "user_web_links"
    id = db.Column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, unique=True, nullable=False
    )
    user_id = db.Column(
        UUID(as_uuid=True), db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    platform_type = db.Column(db.String(50), nullable=False)
    platform_name = db.Column(db.String(50), nullable=True)  # For custom "other" platforms
    url = db.Column(db.String(500), nullable=False)
    display_order = db.Column(db.Integer, nullable=False)
    created_at = db.Column(db.DateTime, default=func.now())

    user = db.relationship("User", backref="web_links")

    __table_args__ = (
        db.CheckConstraint("display_order >= 1 AND display_order <= 5"),
        db.UniqueConstraint("user_id", "display_order"),
    )

    # Platform choices - organized by category
    PLATFORM_CHOICES = [
        # Major social media platforms (alphabetical)
        ("bluesky", "Bluesky"),
        ("facebook", "Facebook"),
        ("instagram", "Instagram"),
        ("linkedin", "LinkedIn"),
        ("mastodon", "Mastodon"),
        ("threads", "Threads"),
        ("tiktok", "TikTok"),
        ("x", "X (Twitter)"),
        # Content/publishing platforms
        ("blog", "Blog"),
        ("website", "Website"),
        # Custom option
        ("other", "Other"),
    ]

    @property
    def display_name(self):
        """Returns the display name for the platform"""
        if self.platform_type == "other" and self.platform_name:
            return self.platform_name

        # Find the display name from PLATFORM_CHOICES
        for value, label in self.PLATFORM_CHOICES:
            if value == self.platform_type:
                return label

        # This should never happen if platform_type is properly validated
        raise ValueError(f"Unknown platform type: {self.platform_type}")

    @property
    def icon_class(self):
        """Returns the Font Awesome icon class for the platform"""
        platform_icons = {
            "facebook": "fab fa-facebook",
            "instagram": "fab fa-instagram",
            "linkedin": "fab fa-linkedin",
            "tiktok": "fab fa-tiktok",
            "x": "fab fa-x-twitter",  # Updated X/Twitter icon (available in 6.4.2+)
            "mastodon": "fab fa-mastodon",
            "bluesky": "fas fa-cloud",  # No specific Bluesky icon, using cloud
            "threads": "fas fa-comments",  # Use comments icon for Threads (threading concept)
            "blog": "fas fa-blog",
            "website": "fas fa-globe",
            "other": "fas fa-link",  # Generic link icon for other
        }
        return platform_icons.get(self.platform_type, "fas fa-link")

    def __repr__(self):
        return f"<UserWebLink {self.user_id}: {self.platform_type} - {self.url}>"


class ItemRequest(db.Model):
    """A community request/ask for an item that someone needs."""

    __tablename__ = "item_request"

    id = db.Column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, unique=True, nullable=False
    )
    user_id = db.Column(
        UUID(as_uuid=True), db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    title = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text, nullable=True)
    expires_at = db.Column(db.DateTime, nullable=False)
    seeking = db.Column(
        db.String(20), nullable=False, default="either"
    )  # 'loan', 'giveaway', 'either'
    visibility = db.Column(db.String(20), nullable=False, default="public")  # 'circles', 'public'
    status = db.Column(
        db.String(20), nullable=False, default="open"
    )  # 'open', 'fulfilled', 'deleted'
    fulfilled_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=func.now())
    updated_at = db.Column(db.DateTime, default=func.now(), onupdate=func.now())

    # Relationships
    user = db.relationship("User", backref="requests", passive_deletes=True)

    @property
    def is_expired(self):
        """Returns True if the request has passed its expiration date."""
        if self.expires_at is None:
            return False
        expires_at_utc = (
            self.expires_at.replace(tzinfo=UTC)
            if self.expires_at.tzinfo is None
            else self.expires_at
        )
        # Compare dates (not datetimes) so items are available through the entire expiration day
        today = datetime.now(UTC).date()
        return today > expires_at_utc.date()

    @classmethod
    def not_expired_clause(cls):
        """SQL filter matching `not is_expired`: open through the whole expiration day (UTC)."""
        start_of_today = datetime.now(UTC).replace(
            hour=0, minute=0, second=0, microsecond=0, tzinfo=None
        )
        return cls.expires_at >= start_of_today

    @property
    def is_active(self):
        """Returns True if the request is open and not expired."""
        return self.status == "open" and not self.is_expired

    @property
    def is_fulfilled(self):
        """Returns True if the request has been marked fulfilled."""
        return self.status == "fulfilled"

    @property
    def show_in_feed(self):
        """Returns True if this request should appear in the feed.

        Active requests always show. Fulfilled requests show for 7 days
        after fulfillment as social proof. Deleted/expired requests don't show.
        """
        if self.status == "deleted":
            return False
        if self.status == "open":
            return not self.is_expired
        if self.status == "fulfilled" and self.fulfilled_at:
            fulfilled_at_utc = (
                self.fulfilled_at.replace(tzinfo=UTC)
                if self.fulfilled_at.tzinfo is None
                else self.fulfilled_at
            )
            return (datetime.now(UTC) - fulfilled_at_utc).days < 7
        return False

    SEEKING_CHOICES = [
        ("either", "Loan or giveaway"),
        ("loan", "Loan only"),
        ("giveaway", "Giveaway only"),
    ]

    VISIBILITY_CHOICES = [
        ("circles", "My circles"),
        ("public", "Public"),
    ]

    def __repr__(self):
        return f'<ItemRequest {self.id} "{self.title}" by user {self.user_id}>'


class AdminAction(db.Model):
    """Audit log for admin actions"""

    __tablename__ = "admin_action"
    id = db.Column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, unique=True, nullable=False
    )
    action_type = db.Column(db.String(50), nullable=False)  # 'promote', 'demote', 'delete'
    target_user_id = db.Column(UUID(as_uuid=True), db.ForeignKey("users.id"), nullable=False)
    admin_user_id = db.Column(UUID(as_uuid=True), db.ForeignKey("users.id"), nullable=False)
    timestamp = db.Column(db.DateTime, default=func.now(), nullable=False)
    details = db.Column(db.JSON, nullable=True)  # Additional context like reason, email, etc.

    # Relationships
    target_user = db.relationship("User", foreign_keys=[target_user_id], backref="actions_received")
    admin_user = db.relationship("User", foreign_keys=[admin_user_id], backref="actions_performed")

    def __repr__(self):
        return f"<AdminAction {self.action_type} by {self.admin_user_id} on {self.target_user_id}>"


class ActivityLog(db.Model):
    """Structured record of a single thing that happened on the platform.

    One row per event: what happened, when, who did it, whose account it was about,
    and where the request came from. Meant as a recent-history view that gets pruned
    on a retention window, not a permanent archive. The writer and the admin page
    that reads it land in follow-up changes.
    """

    __tablename__ = "activity_log"

    SOURCE_WEB = "web"
    SOURCE_API = "api"
    SOURCE_CLI = "cli"

    # Users are never targets: they go in actor_user_id / subject_user_id.
    TARGET_TYPE_CIRCLE = "circle"
    TARGET_TYPE_REPORT = "report"

    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    event_type = db.Column(db.String(64), nullable=False)
    occurred_at = db.Column(
        db.DateTime, default=func.now(), server_default=func.now(), nullable=False
    )
    source = db.Column(db.String(16), nullable=False)

    # Who did it, and whose account it is about. They are usually the same person, but
    # not always: an admin deleting someone else's account is the actor, that someone
    # is the subject. Both are nullable -- an anonymous sign-in attempt has no actor,
    # and a CLI job has neither. SET NULL so the row outlives a hard-deleted user
    # instead of blocking the delete.
    actor_user_id = db.Column(
        UUID(as_uuid=True), db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    subject_user_id = db.Column(
        UUID(as_uuid=True), db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    # Polymorphic reference to whatever else the event was about, mirroring the
    # Conversation.context_type / context_id pair. Deliberately not a foreign key: an
    # audit row should outlive the object it describes, so a target_id left dangling
    # by a delete is the intended behavior rather than a bug.
    target_type = db.Column(db.String(32), nullable=True)
    target_id = db.Column(UUID(as_uuid=True), nullable=True)

    ip_address = db.Column(INET, nullable=True)
    user_agent = db.Column(db.String(400), nullable=True)
    request_id = db.Column(db.String(64), nullable=True)

    # Flat scalars explaining *why* the event happened. Anything identifying who or
    # what belongs in the columns above.
    context = db.Column(JSONB, nullable=True)

    actor = db.relationship("User", foreign_keys=[actor_user_id])
    subject = db.relationship("User", foreign_keys=[subject_user_id])

    __table_args__ = (
        # Newest-first browsing, and the range scan the prune job walks. The id
        # tiebreak is what keeps pagination stable when several events share a
        # timestamp, which a single sign-in routinely produces.
        db.Index("ix_activity_log_occurred_at_id", "occurred_at", "id"),
        db.Index("ix_activity_log_event_type_occurred_at", "event_type", "occurred_at"),
        # Partial on the nullable lead columns: every query that uses these supplies a
        # concrete id, so rows with a NULL there can never match and are not worth
        # storing in the index.
        db.Index(
            "ix_activity_log_actor_occurred_at",
            "actor_user_id",
            "occurred_at",
            postgresql_where=db.text("actor_user_id IS NOT NULL"),
        ),
        db.Index(
            "ix_activity_log_subject_occurred_at",
            "subject_user_id",
            "occurred_at",
            postgresql_where=db.text("subject_user_id IS NOT NULL"),
        ),
        db.Index(
            "ix_activity_log_target_occurred_at",
            "target_type",
            "target_id",
            "occurred_at",
            postgresql_where=db.text("target_id IS NOT NULL"),
        ),
        # The one sanctioned lookup into `context`: finding every sign-in attempt
        # against a typed address, including addresses that match no account. The
        # address is stored as typed, so the index is on lower() and the search must
        # compare lower() to lower(), the way every other email match in the app does.
        db.Index(
            "ix_activity_log_attempted_email",
            db.text("lower(context->>'attempted_email')"),
            postgresql_where=db.text("(context->>'attempted_email') IS NOT NULL"),
        ),
    )

    def __repr__(self):
        return f"<ActivityLog {self.event_type} at {self.occurred_at}>"


def utc_now_naive():
    return datetime.now(UTC).replace(tzinfo=None)


class Announcement(db.Model):
    """A site-wide banner an admin posts for logged-in members.

    Datetimes are naive UTC. Announcements are never deleted or edited; ending one
    sets ends_at.
    """

    __tablename__ = "announcement"

    LEVEL_INFO = "info"
    LEVEL_WARNING = "warning"
    LEVEL_CHOICES = [(LEVEL_INFO, "Info"), (LEVEL_WARNING, "Warning")]

    STATUS_SCHEDULED = "scheduled"
    STATUS_ACTIVE = "active"
    STATUS_ENDED = "ended"

    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    message = db.Column(db.String(280), nullable=False)
    link_url = db.Column(db.String(500), nullable=True)
    link_text = db.Column(db.String(60), nullable=True)
    level = db.Column(db.String(16), nullable=False, default=LEVEL_INFO)
    starts_at = db.Column(db.DateTime, nullable=False, default=utc_now_naive)
    ends_at = db.Column(db.DateTime, nullable=True)
    dismissible = db.Column(db.Boolean, nullable=False, default=True)
    created_by_id = db.Column(
        UUID(as_uuid=True), db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at = db.Column(
        db.DateTime, default=func.now(), server_default=func.now(), nullable=False
    )

    created_by = db.relationship("User", foreign_keys=[created_by_id])

    @classmethod
    def active_clause(cls, now):
        return db.and_(cls.starts_at <= now, db.or_(cls.ends_at.is_(None), cls.ends_at > now))

    @property
    def status(self):
        now = utc_now_naive()
        # Ended wins: "End now" on a scheduled announcement leaves ends_at before starts_at.
        if self.ends_at is not None and self.ends_at <= now:
            return self.STATUS_ENDED
        if self.starts_at > now:
            return self.STATUS_SCHEDULED
        return self.STATUS_ACTIVE

    @property
    def is_active(self):
        return self.status == self.STATUS_ACTIVE

    def __repr__(self):
        return f"<Announcement {self.id} {self.status}>"


class AnnouncementDismissal(db.Model):
    __tablename__ = "announcement_dismissal"

    user_id = db.Column(
        UUID(as_uuid=True), db.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    announcement_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey("announcement.id", ondelete="CASCADE"),
        primary_key=True,
    )
    dismissed_at = db.Column(
        db.DateTime, default=func.now(), server_default=func.now(), nullable=False
    )

    user = db.relationship("User")
    announcement = db.relationship("Announcement")

    def __repr__(self):
        return f"<AnnouncementDismissal {self.user_id} {self.announcement_id}>"


class Report(db.Model):
    """A member's report of a post, message, circle or person, for admins to review."""

    __tablename__ = "report"

    TARGET_ITEM = "item"
    TARGET_REQUEST = "request"
    TARGET_MESSAGE = "message"
    TARGET_CIRCLE = "circle"
    TARGET_USER = "user"
    TARGET_TYPES = (TARGET_ITEM, TARGET_REQUEST, TARGET_MESSAGE, TARGET_CIRCLE, TARGET_USER)

    REASONS = {
        "harassment": "Harassment or hate",
        "sexual_content": "Sexual content",
        "prohibited_item": "Something that isn't allowed on Meutch",
        "scam": "Scam or misleading",
        "spam": "Spam",
        "other": "Something else",
    }

    STATUS_OPEN = "open"
    STATUS_RESOLVED = "resolved"

    OUTCOME_ACTION_TAKEN = "action_taken"
    OUTCOME_NO_ACTION = "no_action"

    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    reporter_id = db.Column(UUID(as_uuid=True), db.ForeignKey("users.id"), nullable=False)
    # Null only for circles, which belong to no single member.
    reported_user_id = db.Column(
        UUID(as_uuid=True), db.ForeignKey("users.id"), nullable=True, index=True
    )
    # Not a foreign key, so the report outlives the post.
    target_type = db.Column(db.String(32), nullable=False)
    target_id = db.Column(UUID(as_uuid=True), nullable=False)
    reason = db.Column(db.String(32), nullable=False)
    details = db.Column(db.Text, nullable=True)
    snapshot = db.Column(JSONB, nullable=False)
    status = db.Column(
        db.String(16), default=STATUS_OPEN, server_default=STATUS_OPEN, nullable=False
    )
    outcome = db.Column(db.String(32), nullable=True)
    resolution_note = db.Column(db.Text, nullable=True)
    resolved_by_id = db.Column(UUID(as_uuid=True), db.ForeignKey("users.id"), nullable=True)
    created_at = db.Column(
        db.DateTime, default=func.now(), server_default=func.now(), nullable=False
    )
    resolved_at = db.Column(db.DateTime, nullable=True)

    reporter = db.relationship("User", foreign_keys=[reporter_id])
    reported_user = db.relationship("User", foreign_keys=[reported_user_id])
    resolved_by = db.relationship("User", foreign_keys=[resolved_by_id])

    __table_args__ = (
        db.Index(
            "uq_report_open_per_target",
            "reporter_id",
            "target_type",
            "target_id",
            unique=True,
            postgresql_where=db.text("status = 'open'"),
        ),
        db.Index("ix_report_status_created_at", "status", "created_at"),
    )

    @property
    def reason_label(self):
        return self.REASONS[self.reason]

    def __repr__(self):
        return f"<Report {self.target_type}:{self.target_id} {self.status}>"
