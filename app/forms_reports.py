"""Forms for reporting content."""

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
