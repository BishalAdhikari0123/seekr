from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

from app.api import tracker
from app.api.schemas import ApplicationUpdate
from app.models.entities import ApplicationStatus


def test_application_update_records_status_history_and_follow_up(monkeypatch) -> None:
    application = SimpleNamespace(
        id=uuid4(),
        user_id=uuid4(),
        job_id=uuid4(),
        job=SimpleNamespace(
            id=uuid4(),
            title="Data Analyst",
            company_name="Example Ltd",
            canonical_url="https://example.test/jobs/1",
        ),
        status=ApplicationStatus.SAVED,
        notes_encrypted=None,
        applied_at=None,
        follow_up_at=None,
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        status_events=[],
    )
    follow_up_at = datetime(2026, 12, 10, tzinfo=timezone.utc)

    class FakeSession:
        added = []

        def add(self, item):
            self.added.append(item)

        def commit(self):
            for item in self.added:
                item.created_at = datetime(2026, 12, 2, tzinfo=timezone.utc)

        def refresh(self, item):
            pass

    session = FakeSession()

    def owned_application(_session, _user_id, _application_id):
        if session.added:
            application.status_events = list(session.added)
        return application

    monkeypatch.setattr(tracker, "_owned_application", owned_application)
    monkeypatch.setattr(tracker, "encrypt_text", lambda value: f"encrypted:{value}")
    monkeypatch.setattr(tracker, "decrypt_text", lambda value: value.removeprefix("encrypted:"))

    response = tracker.update_application(
        application.id,
        ApplicationUpdate(
            status=ApplicationStatus.APPLIED,
            notes="Follow up after interview",
            follow_up_at=follow_up_at,
        ),
        user=SimpleNamespace(id=application.user_id),
        session=session,
    )

    assert application.status == ApplicationStatus.APPLIED
    assert application.follow_up_at == follow_up_at
    assert response.notes == "Follow up after interview"
    assert len(response.status_history) == 1
    assert response.status_history[0].from_status == ApplicationStatus.SAVED
    assert response.status_history[0].to_status == ApplicationStatus.APPLIED


def test_application_update_does_not_duplicate_unchanged_status(monkeypatch) -> None:
    application = SimpleNamespace(
        id=uuid4(),
        user_id=uuid4(),
        job_id=uuid4(),
        job=SimpleNamespace(
            id=uuid4(),
            title="Data Analyst",
            company_name="Example Ltd",
            canonical_url="https://example.test/jobs/1",
        ),
        status=ApplicationStatus.SAVED,
        notes_encrypted=None,
        applied_at=None,
        follow_up_at=None,
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        status_events=[],
    )

    class FakeSession:
        added = []

        def add(self, item):
            self.added.append(item)

        def commit(self):
            pass

        def refresh(self, item):
            pass

    session = FakeSession()
    monkeypatch.setattr(tracker, "_owned_application", lambda *_args: application)
    monkeypatch.setattr(tracker, "encrypt_text", lambda value: value)
    monkeypatch.setattr(tracker, "decrypt_text", lambda value: value)

    tracker.update_application(
        application.id,
        ApplicationUpdate(status=ApplicationStatus.SAVED),
        user=SimpleNamespace(id=application.user_id),
        session=session,
    )

    assert session.added == []


def test_delete_application_removes_only_the_owned_tracker_record(monkeypatch) -> None:
    application_id = uuid4()
    user_id = uuid4()
    application = SimpleNamespace(id=application_id, user_id=user_id)

    class FakeSession:
        deleted = None
        committed = False

        def delete(self, item):
            self.deleted = item

        def commit(self):
            self.committed = True

    session = FakeSession()
    monkeypatch.setattr(
        tracker,
        "_owned_application",
        lambda _session, _user_id, _application_id: application,
    )

    response = tracker.delete_application(
        application_id,
        user=SimpleNamespace(id=user_id),
        session=session,
    )

    assert response.status_code == 204
    assert session.deleted is application
    assert session.committed
