import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models.ci import ConfigurationItem
from app.services.sync_service import SyncService
from app.services.telemetry_sources import SourceUnavailableError, build_sources


def adapter(monkeypatch, *pages):
    for k, v in {"ZCC_ENABLED": True, "ZCC_VANITY_DOMAIN": "fixture",
                 "ZCC_CLIENT_ID": "fixture", "ZCC_CLIENT_SECRET": "fixture"}.items():
        monkeypatch.setattr(settings, k, v)
    instance = build_sources("ZSCALER")[0]
    responses = iter([{"access_token": "fixture"}, *pages])
    calls = []

    def request(session, method, url, **kwargs):
        calls.append((method, url, kwargs.get("params")))
        return next(responses)

    monkeypatch.setattr(instance, "_request", request)
    return instance, calls


def row(key):
    return {"udid": key, "machineHostname": " test-" + key, "agentVersion": "1", "registrationState": "Registered"}


@pytest.mark.asyncio
async def test_zcc_pipeline(session, monkeypatch):
    service = SyncService(session)
    good, calls = adapter(monkeypatch, [row("a")], [row("b")], [])
    assert (await service.sync_single_source(good))["status"] == "SUCCESS"
    await session.commit()
    assert [c[0] for c in calls] == ["POST", "GET", "GET", "GET"]
    assert [c[2]["page"] for c in calls[1:]] == [1, 2, 3]
    bad, _ = adapter(monkeypatch, [row("a")], {"error": "failed"})
    assert (await service.sync_single_source(bad))["status"] == "FAILED"
    await session.commit()
    records = (await session.scalars(select(ConfigurationItem))).all()
    assert {r.name for r in records} == {"TEST-A", "TEST-B"}
    assert all(r.attributes["registration_state"] == "Registered" and r.health_tier == "Unknown" for r in records)


@pytest.mark.parametrize("pages", [([],), ([row("x")], [row("x")]), ([{"udid": "missing-name"}],)])
def test_invalid_snapshot(monkeypatch, pages):
    source, _ = adapter(monkeypatch, *pages)
    with pytest.raises(SourceUnavailableError):
        source.fetch()
    assert not source.snapshot_complete


def test_isolated_config_blocks_authentication(monkeypatch):
    source, calls = adapter(monkeypatch)
    monkeypatch.setattr(settings, "SYNC_EXECUTION_ENABLED", False)
    with pytest.raises(SourceUnavailableError):
        source.fetch()
    assert not calls
