"""Unit tests for the `flask maintenance` commands."""

from datetime import UTC, datetime, timedelta

from app import db
from app.cli import prune
from app.models import ActivityLog
from tests.factories import ActivityLogFactory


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

    def test_refuses_a_retention_window_under_one_day(self, app, runner, monkeypatch):
        monkeypatch.setitem(app.config, "ACTIVITY_LOG_RETENTION_DAYS", 0)
        with app.app_context():
            ActivityLogFactory(occurred_at=datetime.now(UTC) - timedelta(days=1))
            db.session.commit()

            result = runner.invoke(prune)

            assert result.exit_code != 0
            assert ActivityLog.query.count() == 1
