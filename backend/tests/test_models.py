from app.models.entities import UserPreferences


def test_user_preferences_model_includes_salary_period_column() -> None:
    assert "salary_period" in UserPreferences.__table__.columns
