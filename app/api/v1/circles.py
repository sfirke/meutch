"""Circle read and write endpoints for API v1."""

from flask import abort, request
from flask_jwt_extended import jwt_required
from sqlalchemy.orm import joinedload

from app import db
from app.api.v1 import bp
from app.api.v1.jwt_auth import current_user
from app.api.v1.operational import mutation_limit, read_limit
from app.api.v1.parsing import load_query_data, load_request_data
from app.api.v1.profile_flags import dump_with_viewable_profiles
from app.api.v1.responses import build_collection_response
from app.api.v1.schemas.circles import (
    CircleAdminToggleResponseSchema,
    CircleCancelJoinRequestResponseSchema,
    CircleDetailResponseSchema,
    CircleJoinRequestActionResponseSchema,
    CircleJoinRequestCreateSchema,
    CircleJoinRequestRejectSchema,
    CircleJoinRequestSummarySchema,
    CircleJoinResponseSchema,
    CircleLeaveResponseSchema,
    CircleMemberRemovalResponseSchema,
    CircleMutationResponseSchema,
    CircleRecommendationListResponseSchema,
    CircleSummarySchema,
    CircleWritePayloadSchema,
)
from app.api.v1.schemas.query import (
    CircleJoinRequestListQuerySchema,
    CircleListQuerySchema,
    CircleRecommendationQuerySchema,
)
from app.models import Circle, CircleJoinRequest, User
from app.services import circle_service
from app.services.exceptions import AuthorizationError
from app.utils.circle_queries import (
    build_circle_recommendations,
    get_admin_circle_pending_counts,
    get_listed_circles,
    get_paginated_circle_members,
    get_sorted_user_circles,
    get_user_circle_memberships,
    should_show_circle_members,
)
from app.utils.pagination import ListPagination

CIRCLE_LIST_QUERY_SCHEMA = CircleListQuerySchema()
CIRCLE_SUMMARY_SCHEMA = CircleSummarySchema(many=True)
CIRCLE_RECOMMENDATION_QUERY_SCHEMA = CircleRecommendationQuerySchema()
CIRCLE_RECOMMENDATION_LIST_RESPONSE_SCHEMA = CircleRecommendationListResponseSchema()
CIRCLE_DETAIL_RESPONSE_SCHEMA = CircleDetailResponseSchema()
CIRCLE_WRITE_PAYLOAD_SCHEMA = CircleWritePayloadSchema()
CIRCLE_MUTATION_RESPONSE_SCHEMA = CircleMutationResponseSchema()
CIRCLE_JOIN_REQUEST_CREATE_SCHEMA = CircleJoinRequestCreateSchema()
CIRCLE_JOIN_REQUEST_REJECT_SCHEMA = CircleJoinRequestRejectSchema()
CIRCLE_JOIN_REQUEST_LIST_QUERY_SCHEMA = CircleJoinRequestListQuerySchema()
CIRCLE_JOIN_REQUEST_SUMMARY_SCHEMA = CircleJoinRequestSummarySchema(many=True)
CIRCLE_JOIN_RESPONSE_SCHEMA = CircleJoinResponseSchema()
CIRCLE_JOIN_REQUEST_ACTION_RESPONSE_SCHEMA = CircleJoinRequestActionResponseSchema()
CIRCLE_CANCEL_JOIN_REQUEST_RESPONSE_SCHEMA = CircleCancelJoinRequestResponseSchema()
CIRCLE_LEAVE_RESPONSE_SCHEMA = CircleLeaveResponseSchema()
CIRCLE_MEMBER_REMOVAL_RESPONSE_SCHEMA = CircleMemberRemovalResponseSchema()
CIRCLE_ADMIN_TOGGLE_RESPONSE_SCHEMA = CircleAdminToggleResponseSchema()


def _fetch_pending_requests_by_circle(user_id, circle_ids):
    """Return a dict mapping circle_id -> pending CircleJoinRequest for the user."""
    if not circle_ids:
        return {}
    requests = CircleJoinRequest.query.filter(
        CircleJoinRequest.user_id == user_id,
        CircleJoinRequest.circle_id.in_(circle_ids),
        CircleJoinRequest.status == "pending",
    ).all()
    return {req.circle_id: req for req in requests}


def _annotate_circle(circle, admin_pending_counts, pending_requests_by_circle, memberships):
    """Attach the caller's view of a circle without re-querying per circle.

    ``memberships`` is the caller's ``{circle_id: is_admin}`` map from
    :func:`get_user_circle_memberships`; reading membership from it keeps a list
    of circles at a fixed number of queries.
    """
    circle.api_is_member = circle.id in memberships
    circle.api_is_admin = memberships.get(circle.id, False)
    circle.api_pending_join_request = pending_requests_by_circle.get(circle.id)
    circle.api_pending_join_request_count = admin_pending_counts.get(str(circle.id), 0)
    circle.api_distance_miles = circle.distance_to_user(current_user)
    return circle


def _annotate_circle_detail(circle, members_page=1, members_per_page=20):
    admin_pending_counts = get_admin_circle_pending_counts(current_user.id)
    pending_requests_by_circle = _fetch_pending_requests_by_circle(current_user.id, [circle.id])
    membership = circle.membership_of(current_user)
    memberships = {circle.id: bool(membership.is_admin)} if membership else {}
    circle = _annotate_circle(circle, admin_pending_counts, pending_requests_by_circle, memberships)
    circle.api_can_view_members = should_show_circle_members(
        circle, current_user, is_member=circle.api_is_member
    )
    # A caller who can't see the member list gets null paging fields rather
    # than 0, so "hidden" can't be mistaken for "no members". member_count
    # still gives the circle's size.
    circle.api_members = []
    circle.api_members_total = None
    circle.api_members_page = None
    circle.api_members_pages = None
    if circle.api_can_view_members:
        circle.api_members_page = members_page
        pagination = get_paginated_circle_members(
            circle.id, page=members_page, per_page=members_per_page
        )
        circle.api_members = [
            {
                "user": member.User,
                "joined_at": member.joined_at,
                "is_admin": member.is_admin,
            }
            for member in pagination.items
        ]
        circle.api_members_total = pagination.total
        circle.api_members_pages = pagination.pages
    circle.api_is_last_member = circle.api_is_member and circle.api_members_total == 1
    return circle


def _circle_member_ids(circle):
    """User ids of an annotated circle's members, for profile-viewable candidates."""
    return [member["user"].id for member in getattr(circle, "api_members", [])]


@bp.get("/circles")
@jwt_required()
@read_limit()
def list_circles():
    """Return paginated circle summaries for the authenticated user."""
    query_data = load_query_data(CIRCLE_LIST_QUERY_SCHEMA)
    if query_data["membership"] == "mine":
        circles = list(get_sorted_user_circles(current_user))
    else:
        circles = list(
            get_listed_circles(
                current_user,
                search_query=query_data["q"],
                radius=query_data["radius"],
            )
        )

    pagination = ListPagination(
        items=circles,
        page=query_data["page"],
        per_page=query_data["per_page"],
    )
    # Only the circles on this page get serialized, so only they need the
    # caller's per-circle context looked up.
    page_circles = pagination.items
    admin_pending_counts = get_admin_circle_pending_counts(current_user.id)
    memberships = get_user_circle_memberships(current_user.id)
    pending_requests_by_circle = _fetch_pending_requests_by_circle(
        current_user.id, [circle.id for circle in page_circles]
    )
    for circle in page_circles:
        _annotate_circle(circle, admin_pending_counts, pending_requests_by_circle, memberships)

    return build_collection_response(
        "circles",
        CIRCLE_SUMMARY_SCHEMA.dump(page_circles),
        pagination=pagination,
    )


@bp.get("/circles/recommendations")
@jwt_required()
@read_limit()
def list_circle_recommendations():
    """Return circles recommended to the authenticated user, best first.

    Uses the same ranking as the website's circle onboarding (pinned regional
    circles first). Secret circles and circles the user already belongs to are
    never recommended. Whether to show onboarding is left to the client.
    """
    query_data = load_query_data(CIRCLE_RECOMMENDATION_QUERY_SCHEMA)
    recommendations = build_circle_recommendations(current_user, limit=query_data["limit"])

    circles = [recommendation["circle"] for recommendation in recommendations]
    pending_requests_by_circle = _fetch_pending_requests_by_circle(
        current_user.id, [circle.id for circle in circles]
    )
    # Recommendations never include a circle the user belongs to (admins are
    # members too), so there are no memberships or admin counts to look up.
    for circle in circles:
        _annotate_circle(
            circle,
            admin_pending_counts={},
            pending_requests_by_circle=pending_requests_by_circle,
            memberships={},
        )

    return CIRCLE_RECOMMENDATION_LIST_RESPONSE_SCHEMA.dump({"recommendations": recommendations})


@bp.get("/circles/<uuid:circle_id>")
@jwt_required()
@read_limit()
def get_circle(circle_id):
    """Return circle details for the authenticated user.

    Like the website, a signed-in non-member may open a secret circle by its
    id (shared out of band); they see its summary but not its members. Secret
    circles still never appear in any list.
    """
    circle = db.get_or_404(Circle, circle_id)
    members_page = request.args.get("members_page", 1, type=int)
    members_per_page = request.args.get("members_per_page", 20, type=int)
    circle = _annotate_circle_detail(
        circle, members_page=members_page, members_per_page=members_per_page
    )
    return dump_with_viewable_profiles(
        CIRCLE_DETAIL_RESPONSE_SCHEMA, {"circle": circle}, _circle_member_ids(circle)
    )


@bp.post("/circles")
@jwt_required()
@mutation_limit()
def create_circle():
    """Create a new circle owned by the authenticated user."""
    data = load_request_data(CIRCLE_WRITE_PAYLOAD_SCHEMA)
    result = circle_service.create_circle(
        current_user,
        name=data["name"],
        description=data.get("description"),
        circle_type=data["circle_type"],
        image_file=data.get("image"),
        location_method=data["location_method"],
        latitude=data.get("latitude"),
        longitude=data.get("longitude"),
        street=data.get("street"),
        city=data.get("city"),
        state=data.get("state"),
        zip_code=data.get("zip_code"),
        country=data.get("country"),
    )
    result["circle"] = _annotate_circle_detail(result["circle"])
    return (
        dump_with_viewable_profiles(
            CIRCLE_MUTATION_RESPONSE_SCHEMA, result, _circle_member_ids(result["circle"])
        ),
        201,
    )


@bp.patch("/circles/<uuid:circle_id>")
@jwt_required()
@mutation_limit()
def update_circle(circle_id):
    """Update an existing circle managed by the authenticated user."""
    circle = db.get_or_404(Circle, circle_id)
    data = load_request_data(CIRCLE_WRITE_PAYLOAD_SCHEMA)
    result = circle_service.update_circle(
        circle,
        current_user,
        name=data["name"],
        description=data.get("description"),
        circle_type=data["circle_type"],
        image_file=data.get("image"),
        delete_image=data["delete_image"],
        location_method=data["location_method"],
        latitude=data.get("latitude"),
        longitude=data.get("longitude"),
        street=data.get("street"),
        city=data.get("city"),
        state=data.get("state"),
        zip_code=data.get("zip_code"),
        country=data.get("country"),
    )
    result["circle"] = _annotate_circle_detail(result["circle"])
    return dump_with_viewable_profiles(
        CIRCLE_MUTATION_RESPONSE_SCHEMA, result, _circle_member_ids(result["circle"])
    )


@bp.post("/circles/<uuid:circle_id>/join")
@jwt_required()
@mutation_limit()
def join_circle(circle_id):
    """Join an open circle or submit a join request for a gated circle."""
    circle = db.get_or_404(Circle, circle_id)
    data = load_request_data(CIRCLE_JOIN_REQUEST_CREATE_SCHEMA)
    join_request = circle_service.join_circle(circle, current_user, data.get("message"))
    return CIRCLE_JOIN_RESPONSE_SCHEMA.dump(
        {
            "membership_status": "pending" if join_request else "member",
            "join_request": join_request,
        }
    )


@bp.get("/circles/<uuid:circle_id>/join-requests")
@jwt_required()
@read_limit()
def list_join_requests(circle_id):
    """Return a circle's pending join requests, oldest first, for its admins."""
    circle = db.get_or_404(Circle, circle_id)
    if circle.circle_type == "secret" and not circle.has_member(current_user):
        abort(404)
    if not circle.is_admin(current_user):
        raise AuthorizationError("You must be an admin to view join requests.")
    query_data = load_query_data(CIRCLE_JOIN_REQUEST_LIST_QUERY_SCHEMA)
    pagination = (
        CircleJoinRequest.query.options(joinedload(CircleJoinRequest.user))
        .filter(
            CircleJoinRequest.circle_id == circle.id,
            CircleJoinRequest.status == "pending",
        )
        .order_by(CircleJoinRequest.created_at.asc(), CircleJoinRequest.id)
        .paginate(
            page=query_data["page"],
            per_page=query_data["per_page"],
            error_out=False,
        )
    )
    return build_collection_response(
        "join_requests",
        dump_with_viewable_profiles(
            CIRCLE_JOIN_REQUEST_SUMMARY_SCHEMA,
            pagination.items,
            [join_request.user_id for join_request in pagination.items],
        ),
        pagination=pagination,
    )


def _handle_join_request_action(circle_id, request_id, action, message_text=None):
    circle = db.get_or_404(Circle, circle_id)
    join_request = CircleJoinRequest.query.filter_by(
        id=request_id, circle_id=circle_id
    ).first_or_404()
    handled_action = circle_service.handle_join_request(
        circle, join_request, current_user, action, message_text
    )
    return CIRCLE_JOIN_REQUEST_ACTION_RESPONSE_SCHEMA.dump(
        {
            "action": handled_action,
            "join_request": {
                "id": join_request.id,
                "status": join_request.status,
            },
        }
    )


@bp.post("/circles/<uuid:circle_id>/cancel-request")
@jwt_required()
@mutation_limit()
def cancel_join_request(circle_id):
    """Cancel the authenticated user's pending join request for a circle."""
    db.get_or_404(Circle, circle_id)
    canceled = circle_service.cancel_join_request(circle_id, current_user.id)
    return CIRCLE_CANCEL_JOIN_REQUEST_RESPONSE_SCHEMA.dump({"canceled": canceled})


@bp.post("/circles/<uuid:circle_id>/join-requests/<uuid:request_id>/approve")
@jwt_required()
@mutation_limit()
def approve_join_request(circle_id, request_id):
    """Approve a pending circle join request."""
    return _handle_join_request_action(circle_id, request_id, "approve")


@bp.post("/circles/<uuid:circle_id>/join-requests/<uuid:request_id>/reject")
@jwt_required()
@mutation_limit()
def reject_join_request(circle_id, request_id):
    """Reject a pending circle join request, optionally with a message to the requester."""
    data = load_request_data(CIRCLE_JOIN_REQUEST_REJECT_SCHEMA)
    return _handle_join_request_action(circle_id, request_id, "reject", data["message"])


@bp.post("/circles/<uuid:circle_id>/leave")
@jwt_required()
@mutation_limit()
def leave_circle(circle_id):
    """Leave a circle, deleting it when the last member exits."""
    circle = db.get_or_404(Circle, circle_id)
    result = circle_service.leave_circle(circle, current_user)
    return CIRCLE_LEAVE_RESPONSE_SCHEMA.dump(result)


@bp.delete("/circles/<uuid:circle_id>/members/<uuid:user_id>")
@jwt_required()
@mutation_limit()
def remove_member(circle_id, user_id):
    """Remove another member from a circle as an admin."""
    circle = db.get_or_404(Circle, circle_id)
    member_user = db.get_or_404(User, user_id)
    removed_user = circle_service.remove_member(circle, member_user, current_user)
    return CIRCLE_MEMBER_REMOVAL_RESPONSE_SCHEMA.dump({"removed_user_id": removed_user.id})


def _toggle_circle_admin(circle_id, user_id, action):
    circle = db.get_or_404(Circle, circle_id)
    is_admin = circle_service.toggle_admin(circle, user_id, current_user, action)
    return CIRCLE_ADMIN_TOGGLE_RESPONSE_SCHEMA.dump(
        {
            "user_id": user_id,
            "is_admin": is_admin,
        }
    )


@bp.post("/circles/<uuid:circle_id>/admins/<uuid:user_id>")
@jwt_required()
@mutation_limit()
def add_circle_admin(circle_id, user_id):
    """Promote a circle member to admin."""
    return _toggle_circle_admin(circle_id, user_id, "add")


@bp.delete("/circles/<uuid:circle_id>/admins/<uuid:user_id>")
@jwt_required()
@mutation_limit()
def remove_circle_admin(circle_id, user_id):
    """Demote a circle admin back to a regular member."""
    return _toggle_circle_admin(circle_id, user_id, "remove")
