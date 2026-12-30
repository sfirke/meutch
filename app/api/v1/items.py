"""Item read and write endpoints for API v1."""

from datetime import UTC, datetime, timedelta

from flask import abort
from flask_jwt_extended import jwt_required

from app import db
from app.api.v1 import bp
from app.api.v1.jwt_auth import current_user
from app.api.v1.operational import mutation_limit, read_limit
from app.api.v1.parsing import load_query_data, load_request_data
from app.api.v1.profile_flags import dump_with_viewable_profiles
from app.api.v1.responses import build_collection_response
from app.api.v1.schemas.items import (
    GiveawayInterestCollectionResponseSchema,
    GiveawayItemResponseSchema,
    GiveawayRecipientChangeSchema,
    GiveawayRecipientMutationResponseSchema,
    GiveawayRecipientSelectionSchema,
    ItemDeleteResponseSchema,
    ItemDetailResponseSchema,
    ItemDetailSchema,
    ItemImageOrderSchema,
    ItemImagesUploadSchema,
    ItemShareLinkResponseSchema,
    ItemSummarySchema,
    ItemUpdatePayloadSchema,
    ItemWritePayloadSchema,
)
from app.api.v1.schemas.query import (
    ItemListQuerySchema,
    ItemShareTokenQuerySchema,
    MyItemsQuerySchema,
    SharedItemQuerySchema,
)
from app.models import Item, ItemImage
from app.services import giveaway_service, item_service
from app.services.exceptions import AuthorizationError, ConflictError, InformationalError
from app.utils.item_queries import build_find_results
from app.utils.item_share import (
    ITEM_SHARE_TOKEN_MAX_AGE_DAYS,
    build_item_share_url,
    item_supports_share_links,
    verify_item_share_token,
)
from app.utils.item_visibility import build_item_access_state
from app.utils.pagination import ListPagination

ITEM_LIST_QUERY_SCHEMA = ItemListQuerySchema()
MY_ITEMS_QUERY_SCHEMA = MyItemsQuerySchema()
ITEM_SHARE_TOKEN_QUERY_SCHEMA = ItemShareTokenQuerySchema()
SHARED_ITEM_QUERY_SCHEMA = SharedItemQuerySchema()
ITEM_SHARE_LINK_RESPONSE_SCHEMA = ItemShareLinkResponseSchema()
ITEM_SUMMARY_SCHEMA = ItemSummarySchema(many=True)
ITEM_DETAIL_SCHEMA = ItemDetailSchema()
ITEM_DETAIL_RESPONSE_SCHEMA = ItemDetailResponseSchema()
ITEM_CREATE_PAYLOAD_SCHEMA = ItemWritePayloadSchema()
ITEM_UPDATE_PAYLOAD_SCHEMA = ItemUpdatePayloadSchema()
ITEM_IMAGES_UPLOAD_SCHEMA = ItemImagesUploadSchema()
ITEM_IMAGE_ORDER_SCHEMA = ItemImageOrderSchema()
ITEM_DELETE_RESPONSE_SCHEMA = ItemDeleteResponseSchema()
GIVEAWAY_INTEREST_COLLECTION_RESPONSE_SCHEMA = GiveawayInterestCollectionResponseSchema()
GIVEAWAY_RECIPIENT_SELECTION_SCHEMA = GiveawayRecipientSelectionSchema()
GIVEAWAY_RECIPIENT_CHANGE_SCHEMA = GiveawayRecipientChangeSchema()
GIVEAWAY_RECIPIENT_MUTATION_RESPONSE_SCHEMA = GiveawayRecipientMutationResponseSchema()
GIVEAWAY_ITEM_RESPONSE_SCHEMA = GiveawayItemResponseSchema()


def _build_item_access_state_or_raise(item, share_token=None):
    access_state = build_item_access_state(item, current_user, share_token=share_token)
    if not access_state["can_view"]:
        if access_state["claimed_unavailable"]:
            abort(404)
        raise AuthorizationError("You are not allowed to view this item.")

    return access_state


def _build_giveaway_interest_actions(item, interests):
    active_interest_count = sum(1 for interest in interests if interest.status == "active")
    is_pending_pickup = item.claim_status == "pending_pickup"
    return {
        "select_recipient": item.claim_status in [None, "unclaimed"] and active_interest_count > 0,
        "change_recipient": is_pending_pickup and active_interest_count > 0,
        "release_to_all": is_pending_pickup,
        "confirm_handoff": is_pending_pickup,
    }


def _enrich_giveaway_interests(item, owner_id):
    interests, messaging_info = giveaway_service.get_giveaway_interest_messaging_info(
        item.id, owner_id
    )
    for interest in interests:
        info = messaging_info.get(interest.user_id, {})
        interest.api_conversation_message_id = info.get("conversation_message_id")
        interest.api_unread_count = info.get("unread_count", 0)
        interest.api_message_count = info.get("message_count", 0)

    return interests


def _serialize_giveaway_interest_collection(item):
    interests = _enrich_giveaway_interests(item, current_user.id)
    item.api_interest_pool_count = len(interests)
    return dump_with_viewable_profiles(
        GIVEAWAY_INTEREST_COLLECTION_RESPONSE_SCHEMA,
        {
            "item": item,
            "actions": _build_giveaway_interest_actions(item, interests),
            "interests": interests,
        },
        [interest.user_id for interest in interests],
    )


def _build_item_response_payload(item, access_state=None):
    if access_state is None:
        access_state = _build_item_access_state_or_raise(item)

    interest_state = giveaway_service.get_giveaway_interest_state(item, current_user.id)
    item.api_viewer_id = current_user.id
    item.api_viewer_interest_status = interest_state["viewer_interest_status"]
    item.api_interested_count = interest_state["interested_count"]

    return {
        "item": item,
        "viewer": {
            "is_owner": access_state["is_owner"],
            "shares_circle_with_owner": access_state["shares_circle_with_owner"],
            "is_active_borrower": access_state["is_active_borrower"],
        },
    }


def _serialize_item_response(item, share_token=None):
    access_state = _build_item_access_state_or_raise(item, share_token)
    payload = _build_item_response_payload(item, access_state)
    return dump_with_viewable_profiles(ITEM_DETAIL_RESPONSE_SCHEMA, payload, [item.owner_id])


def _prepare_item_resource(item, access_state=None):
    return _build_item_response_payload(item, access_state=access_state)["item"]


def _ensure_current_user_owns_item(item):
    if item.owner_id != current_user.id:
        raise AuthorizationError("You can only manage your own items.")


def _raise_item_upload_error(error):
    raise InformationalError("One or more image uploads failed.") from error


@bp.get("/items")
@jwt_required()
@read_limit()
def list_items():
    """Return discoverable items for the authenticated user."""
    query_data = load_query_data(ITEM_LIST_QUERY_SCHEMA)
    find_results = build_find_results(
        current_user,
        query=query_data["q"],
        selected_category_ids=query_data["categories"],
        selected_circle_ids=query_data["circles"],
        item_type=query_data["item_type"],
        sort_by=query_data["sort"],
        page=query_data["page"],
        per_page=query_data["per_page"],
    )

    pagination = find_results["pagination"]
    if pagination is None:
        pagination = ListPagination(
            items=find_results["items"],
            page=query_data["page"],
            per_page=query_data["per_page"],
        )

    return build_collection_response(
        "items",
        dump_with_viewable_profiles(
            ITEM_SUMMARY_SCHEMA,
            pagination.items,
            [item.owner_id for item in pagination.items],
            many=True,
        ),
        pagination=pagination,
    )


@bp.get("/me/items")
@jwt_required()
@read_limit()
def list_my_items():
    """Return paginated items owned by the authenticated user."""
    query_data = load_query_data(MY_ITEMS_QUERY_SCHEMA)
    pagination = item_service.list_user_items(
        current_user,
        search_query=query_data["q"] or None,
        page=query_data["page"],
        per_page=query_data["per_page"],
        kind=query_data["kind"],
    )
    return build_collection_response(
        "items",
        ITEM_SUMMARY_SCHEMA.dump(pagination.items),
        pagination=pagination,
    )


@bp.get("/items/<uuid:item_id>")
@jwt_required()
@read_limit()
def get_item(item_id):
    """Return item details when the user, or their share link, can view them."""
    item = db.get_or_404(Item, item_id)
    query_data = load_query_data(ITEM_SHARE_TOKEN_QUERY_SCHEMA)
    return _serialize_item_response(item, query_data["share_token"])


@bp.get("/items/shared")
@jwt_required()
@read_limit()
def get_shared_item():
    """Return the item a share link points to; 404 once the link has expired.

    The token is a query parameter, not part of the path, because API request
    logs record the path.
    """
    share_token = load_query_data(SHARED_ITEM_QUERY_SCHEMA)["share_token"]
    item, error = verify_item_share_token(share_token)
    if error:
        abort(404)
    return _serialize_item_response(item, share_token)


@bp.post("/items/<uuid:item_id>/share-link")
@jwt_required()
@mutation_limit()
def create_item_share_link(item_id):
    """Generate a public link to a loan item. Earlier links keep working."""
    item = db.get_or_404(Item, item_id)
    _ensure_current_user_owns_item(item)
    if not item_supports_share_links(item):
        raise ConflictError("Share links are for items you lend, not giveaways.")

    expires_at = datetime.now(UTC) + timedelta(days=ITEM_SHARE_TOKEN_MAX_AGE_DAYS)
    return ITEM_SHARE_LINK_RESPONSE_SCHEMA.dump(
        {
            "share_link": {
                "url": build_item_share_url(item),
                "expires_at": expires_at,
                "valid_days": ITEM_SHARE_TOKEN_MAX_AGE_DAYS,
            }
        }
    ), 201


@bp.post("/items")
@jwt_required()
@mutation_limit()
def create_item():
    """Create a new item owned by the authenticated user."""
    data = load_request_data(ITEM_CREATE_PAYLOAD_SCHEMA)
    try:
        creation_result = item_service.create_item(
            current_user,
            data["name"],
            data["description"],
            data["category_id"],
            data["is_giveaway"],
            data["giveaway_visibility"],
            data["tags"],
            data["images"],
            creation_token=data["creation_token"],
        )
    except ValueError as error:
        _raise_item_upload_error(error)

    status_code = 201 if creation_result.was_created else 200
    return _serialize_item_response(creation_result.item), status_code


@bp.patch("/items/<uuid:item_id>")
@jwt_required()
@mutation_limit()
def update_item(item_id):
    """Update an existing item owned by the authenticated user."""
    item = db.get_or_404(Item, item_id)
    _ensure_current_user_owns_item(item)
    data = load_request_data(ITEM_UPDATE_PAYLOAD_SCHEMA)
    try:
        item_service.update_item(
            item,
            data["name"],
            data["description"],
            data["category_id"],
            data["is_giveaway"],
            data["giveaway_visibility"],
            data["tags"],
            data["images"],
            [str(image_id) for image_id in data["delete_image_ids"]],
            data["image_order"],
        )
    except ValueError as error:
        _raise_item_upload_error(error)
    return _serialize_item_response(item)


@bp.delete("/items/<uuid:item_id>")
@jwt_required()
@mutation_limit()
def delete_item(item_id):
    """Delete an item owned by the authenticated user."""
    item = db.get_or_404(Item, item_id)
    deleted_item = item_service.delete_item(item, current_user)
    return ITEM_DELETE_RESPONSE_SCHEMA.dump({"deleted": True, "item_id": deleted_item.id})


@bp.post("/items/<uuid:item_id>/images")
@jwt_required()
@mutation_limit("API_V1_IMAGE_WRITE_RATE_LIMIT")
def add_item_images(item_id):
    """Append images to an existing item owned by the authenticated user."""
    item = db.get_or_404(Item, item_id)
    data = load_request_data(ITEM_IMAGES_UPLOAD_SCHEMA)
    try:
        item_service.append_item_images(item, current_user, data["images"])
    except ValueError as error:
        _raise_item_upload_error(error)
    return _serialize_item_response(item)


@bp.patch("/items/<uuid:item_id>/images/order")
@jwt_required()
@mutation_limit("API_V1_IMAGE_WRITE_RATE_LIMIT")
def reorder_item_images(item_id):
    """Persist a new deterministic image order for an existing item."""
    item = db.get_or_404(Item, item_id)
    data = load_request_data(ITEM_IMAGE_ORDER_SCHEMA)
    item_service.reorder_item_images(item, current_user, data["image_ids"])
    return _serialize_item_response(item)


@bp.delete("/items/<uuid:item_id>/images/<uuid:image_id>")
@jwt_required()
@mutation_limit("API_V1_IMAGE_WRITE_RATE_LIMIT")
def delete_item_image(item_id, image_id):
    """Delete one image from an existing item owned by the authenticated user."""
    item = db.get_or_404(Item, item_id)
    image = ItemImage.query.filter_by(id=image_id, item_id=item.id).first_or_404()
    item_service.delete_item_image(item, image, current_user)
    return _serialize_item_response(item)


@bp.get("/items/<uuid:item_id>/giveaway-interests")
@jwt_required()
@read_limit()
def list_giveaway_interests(item_id):
    """Return owner-only giveaway interest-management state for one item."""
    item = db.get_or_404(Item, item_id)
    if not item.is_giveaway:
        abort(404)
    if item.owner_id != current_user.id:
        raise AuthorizationError("You do not have permission to manage this giveaway.")

    return _serialize_giveaway_interest_collection(item)


@bp.post("/items/<uuid:item_id>/recipient/select")
@jwt_required()
@mutation_limit()
def select_giveaway_recipient(item_id):
    """Select a giveaway recipient as the item owner."""
    item = db.get_or_404(Item, item_id)
    data = load_request_data(GIVEAWAY_RECIPIENT_SELECTION_SCHEMA)
    selected_interest = giveaway_service.select_recipient(
        item,
        current_user.id,
        data["selection_method"],
        data["user_id"],
    )
    return dump_with_viewable_profiles(
        GIVEAWAY_RECIPIENT_MUTATION_RESPONSE_SCHEMA,
        {
            "item": _prepare_item_resource(item),
            "selected_interest": selected_interest,
        },
        [selected_interest.user_id],
    )


@bp.post("/items/<uuid:item_id>/recipient/change")
@jwt_required()
@mutation_limit()
def change_giveaway_recipient(item_id):
    """Change the currently selected giveaway recipient as the item owner."""
    item = db.get_or_404(Item, item_id)
    data = load_request_data(GIVEAWAY_RECIPIENT_CHANGE_SCHEMA)
    selected_interest = giveaway_service.change_recipient(
        item,
        current_user.id,
        data["selection_method"],
        data["user_id"],
    )
    return dump_with_viewable_profiles(
        GIVEAWAY_RECIPIENT_MUTATION_RESPONSE_SCHEMA,
        {
            "item": _prepare_item_resource(item),
            "selected_interest": selected_interest,
        },
        [selected_interest.user_id],
    )


@bp.post("/items/<uuid:item_id>/release-to-all")
@jwt_required()
@mutation_limit()
def release_giveaway_to_all(item_id):
    """Return a pending-pickup giveaway to the active interest pool."""
    item = db.get_or_404(Item, item_id)
    giveaway_service.release_to_all(item, current_user.id)
    return GIVEAWAY_ITEM_RESPONSE_SCHEMA.dump({"item": _prepare_item_resource(item)})


@bp.post("/items/<uuid:item_id>/confirm-handoff")
@jwt_required()
@mutation_limit()
def confirm_giveaway_handoff(item_id):
    """Mark a pending-pickup giveaway handed off as the item owner."""
    item = db.get_or_404(Item, item_id)
    giveaway_service.confirm_handoff(item, current_user.id)
    return GIVEAWAY_ITEM_RESPONSE_SCHEMA.dump({"item": _prepare_item_resource(item)})


@bp.post("/items/<uuid:item_id>/mark-given-away")
@jwt_required()
@mutation_limit()
def mark_giveaway_given_away(item_id):
    """Mark a giveaway as rehomed without recording a specific recipient.

    Use this for items given away outside the app (no in-app interest or
    messages).  Requires the item to be in an unclaimed state.
    """
    item = db.get_or_404(Item, item_id)

    giveaway_service.mark_given_away(item, current_user.id)

    return GIVEAWAY_ITEM_RESPONSE_SCHEMA.dump({"item": _prepare_item_resource(item)})
