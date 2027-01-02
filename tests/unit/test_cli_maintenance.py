"""Unit tests for the `flask maintenance` commands."""

from datetime import UTC, datetime, timedelta

import pytest

from app import db
from app.cli import prune
from app.models import ActivityLog, Report
from tests.factories import ActivityLogFactory, ReportFactory


class TestPrune:
    def test_deletes_only_entries_past_the_retention_window(self, app, runner):
        with app.app_context():
            now = datetime.now(UTC)
            ActivityLogFactory(occurred_at=now - timedelta(days=91))
            recent_id = ActivityLogFactory(occurred_at=now - timedelta(days=89)).id
            db.session.commit()

            result = runner.invoke(prune)

            assert result.exit_code == 0
            assert {entry.id for entry in ActivityLog.query.all()} == {recent_id}

    @pytest.mark.parametrize("setting", ["ACTIVITY_LOG_RETENTION_DAYS", "REPORT_RETENTION_DAYS"])
    def test_refuses_a_retention_window_under_one_day(self, app, runner, monkeypatch, setting):
        monkeypatch.setitem(app.config, setting, 0)
        with app.app_context():
            ActivityLogFactory(occurred_at=datetime.now(UTC) - timedelta(days=1))
            db.session.commit()

            result = runner.invoke(prune)

            assert result.exit_code != 0
            assert ActivityLog.query.count() == 1

    def test_deletes_reports_a_year_after_they_are_resolved(self, app, runner):
        with app.app_context():
            now = datetime.now(UTC)
            resolved = {"status": Report.STATUS_RESOLVED}
            ReportFactory(resolved_at=now - timedelta(days=366), **resolved)
            kept = {
                ReportFactory(resolved_at=now - timedelta(days=364), **resolved).id,
                ReportFactory(created_at=now - timedelta(days=400)).id,
            }
            db.session.commit()

            result = runner.invoke(prune)

            assert result.exit_code == 0
            assert {report.id for report in Report.query.all()} == kept
