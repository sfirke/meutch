"""Admin pages for reviewing members' reports."""

from functools import cache

from flask import flash, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy.orm import joinedload

from app.admin import bp
from app.auth.decorators import moderator_required
from app.forms_reports import RemovePostForm, ResolveReportForm
from app.models import Report
from app.services import moderation_service, report_service
from app.services.exceptions import ServiceError

REPORTS_PER_PAGE = 20

ORIGINAL_ENDPOINTS = {
    Report.TARGET_ITEM: ("main.item_detail", "item_id"),
    Report.TARGET_REQUEST: ("requests.detail", "request_id"),
    Report.TARGET_CIRCLE: ("circles.view_circle", "circle_id"),
    Report.TARGET_USER: ("main.user_profile", "user_id"),
}


@bp.context_processor
def inject_open_report_count():
    """Lazy, so only pages that show the tab bar run the query."""
    return {"open_report_count": cache(lambda: report_service.count_open_reports(current_user))}


def _get_report_or_404(report_id):
    return (
        report_service.reports_visible_to(current_user)
        .filter(Report.id == report_id)
        .first_or_404()
    )


@bp.route("/reports")
@moderator_required
def reports():
    """List reports, open ones first."""
    page = request.args.get("page", 1, type=int)
    pagination = (
        report_service.reports_visible_to(current_user)
        .options(joinedload(Report.reporter), joinedload(Report.reported_user))
        .order_by(Report.status != Report.STATUS_OPEN, Report.created_at.desc(), Report.id)
        .paginate(page=page, per_page=REPORTS_PER_PAGE, error_out=False)
    )
    return render_template("admin/reports.html", active_tab="reports", reports=pagination)


def _render_report(report, *, resolve_form=None, remove_form=None):
    original = report_service.get_original(report)
    original_url = None
    if original is not None and report_service.can_open_original(report, original, current_user):
        endpoint, argument = ORIGINAL_ENDPOINTS[report.target_type]
        original_url = url_for(endpoint, **{argument: report.target_id})

    other_reports = []
    if report.reported_user_id is not None:
        other_reports = (
            Report.query.filter(
                Report.reported_user_id == report.reported_user_id, Report.id != report.id
            )
            .order_by(Report.created_at.desc())
            .all()
        )

    return render_template(
        "admin/report_detail.html",
        active_tab="reports",
        report=report,
        original_deleted=original is None,
        original_url=original_url,
        other_reports=other_reports,
        resolve_form=resolve_form or ResolveReportForm(formdata=None),
        remove_form=remove_form or RemovePostForm(formdata=None),
        is_post=original is not None and report.target_type in moderation_service.REMOVABLE_TYPES,
        can_remove=original is not None
        and report.status == Report.STATUS_OPEN
        and moderation_service.can_remove(report, original),
    )


@bp.route("/reports/<uuid:report_id>")
@moderator_required
def report_detail(report_id):
    """Show one report with the copy of what was reported."""
    return _render_report(_get_report_or_404(report_id))


@bp.route("/reports/<uuid:report_id>/resolve", methods=["POST"])
@moderator_required
def resolve_report(report_id):
    """Record what an admin decided."""
    report = _get_report_or_404(report_id)
    form = ResolveReportForm()
    if not form.validate_on_submit():
        return _render_report(report, resolve_form=form)

    try:
        report_service.resolve_report(report, current_user, form.outcome.data, form.note.data)
    except ServiceError as exc:
        flash(str(exc), exc.flash_category)
    else:
        flash("Report resolved.", "success")
    return redirect(url_for("admin.report_detail", report_id=report_id))


@bp.route("/reports/<uuid:report_id>/remove-post", methods=["POST"])
@moderator_required
def remove_reported_post(report_id):
    """Remove the reported item or request."""
    report = _get_report_or_404(report_id)
    form = RemovePostForm()
    if not form.validate_on_submit():
        return _render_report(report, remove_form=form)

    try:
        moderation_service.remove_reported_post(report, current_user, form.reason.data.strip())
    except ServiceError as exc:
        flash(str(exc), exc.flash_category)
    else:
        flash("The post has been removed.", "success")
    return redirect(url_for("admin.report_detail", report_id=report_id))
