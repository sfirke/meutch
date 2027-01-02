import pytest
from sqlalchemy.exc import IntegrityError

from app.models import Report
from tests.factories import ReportFactory


def test_a_member_can_report_again_once_the_first_report_is_resolved(db_session):
    first = ReportFactory(status=Report.STATUS_RESOLVED)
    ReportFactory(reporter=first.reporter, target_id=first.target_id)
    db_session.commit()

    with pytest.raises(IntegrityError):
        ReportFactory(reporter=first.reporter, target_id=first.target_id)
    db_session.rollback()
