from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

from app.api import account
from app.models.entities import ApplicationStatus


def test_account_export_includes_application_reminder_and_history(monkeypatch) -> None:
    event_time = datetime(2026, 11, 20, tzinfo=timezone.utc)
    follow_up_at = datetime(2026, 12, 10, tzinfo=timezone.utc)
    application = SimpleNamespace(
        id=uuid4(),
        job_id=uuid4(),
        job=SimpleNamespace(
            title="Data Analyst",
            company_name="Example Ltd",
        ),
        status=ApplicationStatus.APPLIED,
        notes_encrypted=None,
        applied_at=event_time,
        follow_up_at=follow_up_at,
        created_at=event_time,
        updated_at=event_time,
        status_events=[
            SimpleNamespace(
                from_status=None,
                to_status=ApplicationStatus.SAVED,
                created_at=event_time,
            ),
            SimpleNamespace(
                from_status=ApplicationStatus.SAVED,
                to_status=ApplicationStatus.APPLIED,
                created_at=event_time,
            ),
        ],
    )
    user = SimpleNamespace(
        id=uuid4(),
        email_encrypted="encrypted-email",
        consented_at=None,
        consent_version=None,
        created_at=event_time,
        preferences=None,
        skills=[],
        cv_documents=[],
        applications=[application],
        feedback_events=[],
    )

    class FakeSession:
        def scalar(self, statement):
            return user

    monkeypatch.setattr(account, "decrypt_text", lambda value: value.removeprefix("encrypted-"))

    exported = account.export_account_data(
        user=SimpleNamespace(id=user.id),
        session=FakeSession(),
    )

    exported_application = exported["applications"][0]
    assert exported_application["follow_up_at"] == follow_up_at.isoformat()
    assert [item["to_status"] for item in exported_application["status_history"]] == [
        "saved",
        "applied",
    ]
