"""Category and tag endpoints for API v1."""

from flask_jwt_extended import jwt_required

from app import db
from app.api.v1 import bp
from app.api.v1.jwt_auth import current_user
from app.api.v1.operational import read_limit
from app.api.v1.parsing import load_query_data
from app.api.v1.profile_flags import dump_with_viewable_profiles
from app.api.v1.responses import build_collection_response
from app.api.v1.schemas.items import ItemSummarySchema
from app.api.v1.schemas.query import BrowseItemsQuerySchema
from app.api.v1.schemas.reference import CategorySchema, TagSchema
from app.models import Category, Tag
from app.utils.item_queries import build_category_items_pagination, build_tag_items_pagination
from app.utils.pagination import ListPagination

CATEGORY_SCHEMA = CategorySchema(many=True)
TAG_SCHEMA = TagSchema(many=True)
BROWSE_ITEMS_QUERY_SCHEMA = BrowseItemsQuerySchema()
ITEM_SUMMARY_SCHEMA = ItemSummarySchema(many=True)


def _build_browse_items_response(build_pagination, reference_id):
    """Return a page of circle items, using the website's category and tag query."""
    query_data = load_query_data(BROWSE_ITEMS_QUERY_SCHEMA)
    if current_user.circles:
        pagination = build_pagination(
            current_user,
            reference_id,
            item_type=query_data["item_type"],
            page=query_data["page"],
            per_page=query_data["per_page"],
        )
    else:
        pagination = ListPagination(
            items=[], page=query_data["page"], per_page=query_data["per_page"]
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


@bp.get("/categories")
@jwt_required()
@read_limit()
def list_categories():
    """Return categories for authenticated API clients."""
    categories = Category.query.order_by(Category.name.asc()).all()
    return build_collection_response("categories", CATEGORY_SCHEMA.dump(categories))


@bp.get("/tags")
@jwt_required()
@read_limit()
def list_tags():
    """Return tags for authenticated API clients."""
    tags = Tag.query.order_by(Tag.name.asc()).all()
    return build_collection_response("tags", TAG_SCHEMA.dump(tags))


@bp.get("/categories/<uuid:category_id>/items")
@jwt_required()
@read_limit()
def list_category_items(category_id):
    """Return the items in one category shared in the user's circles."""
    category = db.get_or_404(Category, category_id)
    return {
        "category": CATEGORY_SCHEMA.dump(category, many=False),
        **_build_browse_items_response(build_category_items_pagination, category.id),
    }


@bp.get("/tags/<uuid:tag_id>/items")
@jwt_required()
@read_limit()
def list_tag_items(tag_id):
    """Return the items with one tag shared in the user's circles."""
    tag = db.get_or_404(Tag, tag_id)
    return {
        "tag": TAG_SCHEMA.dump(tag, many=False),
        **_build_browse_items_response(build_tag_items_pagination, tag.id),
    }
