"""Forms for reporting content and reviewing reports."""

from flask_wtf import FlaskForm
from wtforms import RadioField, SubmitField, TextAreaField
from wtforms.validators import DataRequired, Length

from app.models import Report


class ReportForm(FlaskForm):
    """A member's report of a post, message, circle or person."""

    reason = RadioField(
        "What's wrong?",
        choices=list(Report.REASONS.items()),
        validators=[DataRequired(message="Please choose a reason.")],
    )
    details = TextAreaField(
        "Anything else we should know? (optional)",
        validators=[Length(max=2000)],
    )
    submit = SubmitField("Send report")


class ResolveReportForm(FlaskForm):
    """An admin's decision on a report."""

    outcome = RadioField(
        "Outcome",
        choices=[
            (Report.OUTCOME_ACTION_TAKEN, "I took action"),
            (Report.OUTCOME_NO_ACTION, "No action needed"),
        ],
        validators=[DataRequired(message="Please choose an outcome.")],
    )
    note = TextAreaField("Note for other admins (optional)", validators=[Length(max=2000)])
    submit = SubmitField("Resolve report")


class RemovePostForm(FlaskForm):
    """Why an admin is removing a post; the author is emailed this."""

    reason = TextAreaField(
        "Reason",
        validators=[DataRequired(message="Please give a reason."), Length(max=500)],
    )
