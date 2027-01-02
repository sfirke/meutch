"""Query-parameter schemas for API v1 read endpoints."""

from marshmallow import fields, pre_load, validate

from app.api.v1.schemas.base import ApiSchema

DEFAULT_COLLECTION_PER_PAGE = 12
DEFAULT_FEED_PER_PAGE = 20
MAX_COLLECTION_PER_PAGE = 50
FEED_TYPE_CHOICES = ["requests", "giveaways", "circle_joins", "loans"]
ITEM_TYPE_CHOICES = ["loans", "giveaways", "both"]
MY_ITEMS_KIND_CHOICES = ["lending", "active_giveaways", "past_giveaways"]
FEED_DISTANCE_CHOICES = [5, 10, 20, 25, 50]
# Same choices as the website's circle search, so the filter is no finer than it.
CIRCLE_RADIUS_CHOICES = [5, 10, 25, 50, 100]
# Same count the website's circle onboarding shows.
MAX_CIRCLE_RECOMMENDATIONS = 4


class PaginationQuerySchema(ApiSchema):
    """Shared page/per-page query parameters."""

    page = fields.Integer(load_default=1, validate=validate.Range(min=1))
    per_page = fields.Integer(
        load_default=DEFAULT_COLLECTION_PER_PAGE,
        validate=validate.Range(min=1, max=MAX_COLLECTION_PER_PAGE),
    )


class FeedQuerySchema(PaginationQuerySchema):
    """Query parameters for the authenticated activity feed."""

    scope = fields.String(load_default="all", validate=validate.OneOf(["all", "circles"]))
    circles = fields.List(fields.UUID(), load_default=list)
    types = fields.List(
        fields.String(validate=validate.OneOf(FEED_TYPE_CHOICES)),
        load_default=lambda: FEED_TYPE_CHOICES[:],
    )
    distance = fields.Integer(
        load_default=None,
        allow_none=True,
        validate=validate.OneOf(FEED_DISTANCE_CHOICES),
    )
    show_own_activity = fields.Boolean(load_default=True)
    show_claimed_giveaways = fields.Boolean(load_default=True)
    per_page = fields.Integer(
        load_default=DEFAULT_FEED_PER_PAGE,
        validate=validate.Range(min=1, max=MAX_COLLECTION_PER_PAGE),
    )

    @pre_load
    def normalize_distance(self, data, **kwargs):
        if hasattr(data, "copy"):
            mutable_data = data.copy()
        else:
            mutable_data = dict(data)

        if mutable_data.get("distance") == "none":
            mutable_data["distance"] = None

        return mutable_data


class ItemListQuerySchema(PaginationQuerySchema):
    """Query parameters for discoverable item reads."""

    q = fields.String(load_default="")
    categories = fields.List(fields.UUID(), load_default=list)
    circles = fields.List(fields.UUID(), load_default=list)
    item_type = fields.String(
        load_default="both",
        validate=validate.OneOf(ITEM_TYPE_CHOICES),
    )
    sort = fields.String(
        load_default="date",
        validate=validate.OneOf(["date", "distance"]),
    )


class BrowseItemsQuerySchema(PaginationQuerySchema):
    """Query parameters for listing the items in one category or with one tag."""

    item_type = fields.String(
        load_default="both",
        validate=validate.OneOf(ITEM_TYPE_CHOICES),
    )


class MyItemsQuerySchema(PaginationQuerySchema):
    """Query parameters for listing the authenticated user's own items."""

    q = fields.String(load_default="")
    kind = fields.String(
        load_default=None,
        allow_none=True,
        validate=validate.OneOf(MY_ITEMS_KIND_CHOICES),
    )


class MyRequestsQuerySchema(PaginationQuerySchema):
    """Query parameters for listing the authenticated user's own requests."""

    status = fields.String(
        load_default="active",
        validate=validate.OneOf(["active", "fulfilled"]),
    )


class CircleListQuerySchema(PaginationQuerySchema):
    """Query parameters for circle list reads."""

    membership = fields.String(
        load_default="discoverable",
        validate=validate.OneOf(["discoverable", "mine"]),
    )
    q = fields.String(load_default="")
    radius = fields.Integer(
        load_default=None,
        allow_none=True,
        validate=validate.OneOf(CIRCLE_RADIUS_CHOICES),
    )


class CircleRecommendationQuerySchema(ApiSchema):
    """Query parameters for circle recommendations."""

    limit = fields.Integer(
        load_default=MAX_CIRCLE_RECOMMENDATIONS,
        validate=validate.Range(min=1, max=MAX_CIRCLE_RECOMMENDATIONS),
    )


class CircleJoinRequestListQuerySchema(PaginationQuerySchema):
    """Query parameters for an admin's list of a circle's pending join requests."""


class ConversationListQuerySchema(PaginationQuerySchema):
    """Query parameters for paginated inbox summaries."""

    per_page = fields.Integer(
        load_default=DEFAULT_FEED_PER_PAGE,
        validate=validate.Range(min=1, max=MAX_COLLECTION_PER_PAGE),
    )
    status = fields.String(
        load_default="inbox",
        validate=validate.OneOf(["inbox", "archived"]),
    )
    sort = fields.String(
        load_default="newest",
        validate=validate.OneOf(["newest", "oldest", "unread", "name_asc"]),
    )


class LoanListQuerySchema(PaginationQuerySchema):
    """Query parameters for authenticated loan-activity reads."""

    role = fields.String(
        required=True,
        validate=validate.OneOf(["borrowing", "lending"]),
    )
    status = fields.String(
        load_default="active",
        validate=validate.OneOf(["active", "pending", "all"]),
    )


class ItemShareTokenQuerySchema(ApiSchema):
    """Share-link token that opens an item to someone outside the owner's circles."""

    share_token = fields.String(load_default=None)


class SharedItemQuerySchema(ApiSchema):
    """Query parameters for resolving a share link to its item."""

    share_token = fields.String(required=True)
