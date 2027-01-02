"""Loan read and write endpoints for API v1."""

from flask_jwt_extended import jwt_required
from sqlalchemy import case
from sqlalchemy.orm import selectinload

from app import db
from app.api.v1 import bp
from app.api.v1.jwt_auth import current_user
from app.api.v1.operational import mutation_limit, read_limit
from app.api.v1.parsing import load_query_data, load_request_data
from app.api.v1.profile_flags import dump_with_viewable_profiles
from app.api.v1.responses import build_collection_response
from app.api.v1.schemas.loans import (
    LoanActivitySummarySchema,
    LoanDetailResponseSchema,
    LoanExtendResponseSchema,
    LoanExtendSchema,
    LoanExtensionRequestCreateSchema,
    LoanMutationResponseSchema,
    LoanRequestCreateSchema,
)
from app.api.v1.schemas.query import LoanListQuerySchema
from app.models import Item, LoanExtensionRequest, LoanRequest
from app.services import loan_service
from app.services.exceptions import AuthorizationError
from app.utils.item_visibility import build_item_access_state

LOAN_LIST_QUERY_SCHEMA = LoanListQuerySchema()
LOAN_ACTIVITY_SUMMARY_SCHEMA = LoanActivitySummarySchema(many=True)
LOAN_DETAIL_RESPONSE_SCHEMA = LoanDetailResponseSchema()
LOAN_MUTATION_RESPONSE_SCHEMA = LoanMutationResponseSchema()
LOAN_EXTEND_RESPONSE_SCHEMA = LoanExtendResponseSchema()
LOAN_REQUEST_CREATE_SCHEMA = LoanRequestCreateSchema()
LOAN_EXTEND_SCHEMA = LoanExtendSchema()
LOAN_EXTENSION_REQUEST_CREATE_SCHEMA = LoanExtensionRequestCreateSchema()


def _base_loan_query():
    return LoanRequest.query.options(
        selectinload(LoanRequest.borrower),
        selectinload(LoanRequest.item).selectinload(Item.owner),
        selectinload(LoanRequest.item).selectinload(Item.images),
        selectinload(LoanRequest.messages),
        selectinload(LoanRequest.extension_requests),
    )


def _annotate_latest_conversation_message_id(loan):
    latest_message = None
    if loan.messages:
        latest_message = max(loan.messages, key=lambda message: message.timestamp)

    loan.api_latest_conversation_message_id = latest_message.id if latest_message else None
    return loan


def _serialize_loan_detail(loan):
    return dump_with_viewable_profiles(
        LOAN_DETAIL_RESPONSE_SCHEMA,
        {"loan": _annotate_latest_conversation_message_id(loan)},
        [loan.item.owner_id, loan.borrower_id],
    )


def _serialize_loan_mutation(loan, message, schema=LOAN_MUTATION_RESPONSE_SCHEMA, **extra):
    loan.api_latest_conversation_message_id = message.id
    return dump_with_viewable_profiles(
        schema,
        {"loan": loan, "message": message, **extra},
        [loan.item.owner_id, loan.borrower_id],
    )


def _ensure_loan_participant(loan):
    if current_user.id not in {loan.borrower_id, loan.item.owner_id}:
        raise AuthorizationError("You are not allowed to view this loan.")


def _ensure_item_is_requestable(item, share_token):
    access_state = build_item_access_state(item, current_user, share_token=share_token)
    if not access_state["can_view"]:
        raise AuthorizationError("You are not allowed to request this item.")


_STATUS_FILTERS = {
    "active": ["approved"],
    "pending": ["pending"],
    "all": ["approved", "pending"],
}


@bp.get("/me/loans")
@jwt_required()
@read_limit()
def list_my_loans():
    """Return paginated borrowing or lending entries for the authenticated user."""
    query_data = load_query_data(LOAN_LIST_QUERY_SCHEMA)
    status_values = _STATUS_FILTERS[query_data["status"]]
    loans_query = _base_loan_query().join(Item).filter(LoanRequest.status.in_(status_values))

    if query_data["role"] == "borrowing":
        loans_query = loans_query.filter(LoanRequest.borrower_id == current_user.id)
    else:
        loans_query = loans_query.filter(Item.owner_id == current_user.id)

    # Pending requests first so clients can group "Requests" above "On loan".
    pagination = loans_query.order_by(
        case((LoanRequest.status == "pending", 0), else_=1),
        LoanRequest.end_date.asc(),
        LoanRequest.id,
    ).paginate(
        page=query_data["page"],
        per_page=query_data["per_page"],
        error_out=False,
    )

    for loan in pagination.items:
        _annotate_latest_conversation_message_id(loan)

    return build_collection_response(
        "loans",
        dump_with_viewable_profiles(
            LOAN_ACTIVITY_SUMMARY_SCHEMA,
            pagination.items,
            [
                user_id
                for loan in pagination.items
                for user_id in (loan.item.owner_id, loan.borrower_id)
            ],
            many=True,
        ),
        pagination=pagination,
    )


@bp.get("/loans/<uuid:loan_id>")
@jwt_required()
@read_limit()
def get_loan(loan_id):
    """Return loan details for the borrower or the item owner."""
    loan = _base_loan_query().filter(LoanRequest.id == loan_id).first_or_404()
    _ensure_loan_participant(loan)
    return _serialize_loan_detail(loan)


@bp.post("/items/<uuid:item_id>/loan-requests")
@jwt_required()
@mutation_limit()
def create_loan_request(item_id):
    """Create a pending loan request for an item the user can access."""
    item = db.get_or_404(Item, item_id)
    data = load_request_data(LOAN_REQUEST_CREATE_SCHEMA)
    _ensure_item_is_requestable(item, data["share_token"])
    message = loan_service.create_loan_request(
        item,
        current_user.id,
        data["start_date"],
        data["end_date"],
        data["message"],
    )
    return _serialize_loan_mutation(message.loan_request, message), 201


@bp.post("/loans/<uuid:loan_id>/approve")
@jwt_required()
@mutation_limit()
def approve_loan(loan_id):
    """Approve a pending loan request as the item owner."""
    loan = db.get_or_404(LoanRequest, loan_id)
    message = loan_service.process_loan_decision(loan, current_user.id, "approve")
    return _serialize_loan_mutation(loan, message)


@bp.post("/loans/<uuid:loan_id>/deny")
@jwt_required()
@mutation_limit()
def deny_loan(loan_id):
    """Deny a pending loan request as the item owner."""
    loan = db.get_or_404(LoanRequest, loan_id)
    message = loan_service.process_loan_decision(loan, current_user.id, "deny")
    return _serialize_loan_mutation(loan, message)


@bp.post("/loans/<uuid:loan_id>/cancel")
@jwt_required()
@mutation_limit()
def cancel_loan(loan_id):
    """Cancel a pending loan request as the borrower."""
    loan = db.get_or_404(LoanRequest, loan_id)
    message = loan_service.cancel_loan_request(loan, current_user.id)
    return _serialize_loan_mutation(loan, message)


@bp.post("/loans/<uuid:loan_id>/owner-cancel")
@jwt_required()
@mutation_limit()
def owner_cancel_loan(loan_id):
    """Cancel an approved loan as the item owner."""
    loan = db.get_or_404(LoanRequest, loan_id)
    message = loan_service.owner_cancel_approved_loan(loan, current_user.id)
    return _serialize_loan_mutation(loan, message)


@bp.post("/loans/<uuid:loan_id>/complete")
@jwt_required()
@mutation_limit()
def complete_loan(loan_id):
    """Mark an approved loan complete as the item owner."""
    loan = db.get_or_404(LoanRequest, loan_id)
    message = loan_service.complete_loan(loan, current_user.id)
    return _serialize_loan_mutation(loan, message)


@bp.post("/loans/<uuid:loan_id>/extend")
@jwt_required()
@mutation_limit()
def extend_loan(loan_id):
    """Update the due date for a pending or approved loan as the item owner."""
    loan = db.get_or_404(LoanRequest, loan_id)
    data = load_request_data(LOAN_EXTEND_SCHEMA)
    extend_result = loan_service.extend_loan(
        loan,
        current_user.id,
        data["new_end_date"],
        data["message"],
    )
    return _serialize_loan_mutation(
        loan,
        extend_result.message,
        LOAN_EXTEND_RESPONSE_SCHEMA,
        is_extension=extend_result.is_extension,
    )


@bp.post("/loans/<uuid:loan_id>/extension-requests")
@jwt_required()
@mutation_limit()
def create_loan_extension_request(loan_id):
    """Ask the owner to move an approved loan's due date as the borrower."""
    loan = db.get_or_404(LoanRequest, loan_id)
    data = load_request_data(LOAN_EXTENSION_REQUEST_CREATE_SCHEMA)
    message = loan_service.request_extension(
        loan,
        current_user.id,
        data["proposed_end_date"],
        data["message"],
    )
    return _serialize_loan_mutation(loan, message), 201


@bp.post("/loan-extension-requests/<uuid:extension_id>/approve")
@jwt_required()
@mutation_limit()
def approve_loan_extension_request(extension_id):
    """Approve a pending extension request as the item owner."""
    extension_request = db.get_or_404(LoanExtensionRequest, extension_id)
    result = loan_service.process_extension_request(extension_request, current_user.id, "approve")
    return _serialize_loan_mutation(extension_request.loan_request, result.message)


@bp.post("/loan-extension-requests/<uuid:extension_id>/deny")
@jwt_required()
@mutation_limit()
def deny_loan_extension_request(extension_id):
    """Deny a pending extension request as the item owner."""
    extension_request = db.get_or_404(LoanExtensionRequest, extension_id)
    result = loan_service.process_extension_request(extension_request, current_user.id, "deny")
    return _serialize_loan_mutation(extension_request.loan_request, result.message)
