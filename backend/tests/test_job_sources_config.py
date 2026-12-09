from app.connectors.ashby import AshbyConnector
from app.connectors.lever import LeverConnector
from app.services.job_ingestion import configured_connectors


def test_configured_connectors_build_lever_and_ashby_from_environment(monkeypatch) -> None:
    monkeypatch.setenv("LEVER_BOARDS", '{"lever-demo":"Lever Demo"}')
    monkeypatch.setenv("LEVER_REGION", "eu")
    monkeypatch.setenv("ASHBY_BOARDS", '{"ashby-demo":"Ashby Demo"}')

    connectors = configured_connectors(["lever", "ashby"])

    assert len(connectors) == 2
    assert isinstance(connectors[0], LeverConnector)
    assert connectors[0]._region == "eu"
    assert isinstance(connectors[1], AshbyConnector)


def test_default_selection_includes_every_configured_public_source(monkeypatch) -> None:
    monkeypatch.delenv("ADZUNA_APP_ID", raising=False)
    monkeypatch.delenv("ADZUNA_APP_KEY", raising=False)
    monkeypatch.delenv("ADZUNA_COUNTRY", raising=False)
    monkeypatch.setenv("GREENHOUSE_BOARDS", '{"greenhouse-demo":"Greenhouse Demo"}')
    monkeypatch.setenv("LEVER_BOARDS", '{"lever-demo":"Lever Demo"}')
    monkeypatch.setenv("ASHBY_BOARDS", '{"ashby-demo":"Ashby Demo"}')

    connectors = configured_connectors(None)

    assert [connector.source for connector in connectors] == [
        "greenhouse",
        "lever",
        "ashby",
    ]


def test_configured_connectors_reports_missing_new_source_configuration(monkeypatch) -> None:
    monkeypatch.delenv("LEVER_BOARDS", raising=False)

    try:
        configured_connectors(["lever"])
    except ValueError as exc:
        assert "lever is not configured" in str(exc)
    else:
        raise AssertionError("an unconfigured Lever source must be rejected")
