"""The form for reporting a post, message, circle or person."""

from flask import abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app import limiter
from app.forms_reports import ReportForm
from app.main import bp as main_bp
from app.models import Report
from app.services import report_service
from app.services.exceptions import AuthorizationError, ServiceError

HEADINGS = {
    Report.TARGET_ITEM: "Report this post",
    Report.TARGET_REQUEST: "Report this post",
    Report.TARGET_MESSAGE: "Report this message",
    Report.TARGET_CIRCLE: "Report this circle",
    Report.TARGET_USER: "Report this person",
}


@main_bp.route("/report/<target_type>/<uuid:target_id>", methods=["GET", "POST"])
@login_required
@limiter.limit(
    lambda: current_app.config["REPORT_RATE_LIMIT"],
    methods=["POST"],
    key_func=lambda: f"report:{current_user.id}",
)
def report_content(target_type, target_id):
    """Show the report form and save a report."""
    if target_type not in Report.TARGET_TYPES:
        abort(404)

    form = ReportForm()
    try:
        target = report_service.get_reportable_target(
            current_user,
            target_type,
            target_id,
            share_token=request.args.get("share_token"),
        )
        if target is None:
            abort(404)
        if form.validate_on_submit():
            report_service.create_report(
                current_user, target_type, target, form.reason.data, form.details.data
            )
            flash("Thanks for telling us. An admin will take a look.", "success")
            return redirect(url_for("main.index"))
    except AuthorizationError:
        abort(403)
    except ServiceError as exc:
        flash(str(exc), exc.flash_category)
        return redirect(url_for("main.index"))

    return render_template(
        "main/report.html",
        form=form,
        heading=HEADINGS[target_type],
        is_message=target_type == Report.TARGET_MESSAGE,
    )
