import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models.ci import ConfigurationItem
from app.services.falcon_source import FalconSource
from app.services.sync_service import SyncService
from app.services.telemetry_sources import build_sources, SourceUnavailableError


def page(ids, total, cursor=None):
    return {"resources": [{"device_id": i, "hostname": " test-" + i, "agent_version": "test-version"} for i in ids],
            "meta": {"pagination": {"total": total, "next": cursor}}, "errors": []}


def adapter(monkeypatch, *pages):
    for k, v in {"FALCON_ENABLED": True, "FALCON_CLIENT_ID": "fixture",
                 "FALCON_CLIENT_SECRET": "fixture"}.items():
        monkeypatch.setattr(settings, k, v)
    instance = build_sources("CROWDSTRIKE")[0]
    responses = iter([{"access_token": "fixture-token"}, *pages])
    monkeypatch.setattr(instance, "_request", lambda *args, **kwargs: next(responses))
    return instance


@pytest.mark.asyncio
async def test_complete_followed_by_incomplete_does_not_retire(session, monkeypatch):
    service = SyncService(session)
    good = adapter(monkeypatch, page(["a"], 2, "cursor"), page(["b"], 2))
    assert (await service.sync_single_source(good))["status"] == "SUCCESS"
    await session.commit()
    bad = adapter(monkeypatch, page(["a"], 2))
    assert (await service.sync_single_source(bad))["status"] == "FAILED"
    await session.commit()
    rows = (await session.scalars(select(ConfigurationItem))).all()
    assert {row.name for row in rows} == {"TEST-A", "TEST-B"}
    assert all(row.attributes["agent_version"] == "test-version" and row.health_tier == "Unknown" for row in rows)


@pytest.mark.parametrize("pages", [
    [page(["a"], 3, "loop"), page(["b"], 3, "loop")],
    [page(["a", "a"], 2)], [page([], 0)], [{**page(["a"], 1), "errors": [{"code": 403}]}],
])
def test_invalid_snapshots(monkeypatch, pages):
    a = adapter(monkeypatch, *pages)
    with pytest.raises(SourceUnavailableError):
        a.fetch()
    assert not a.snapshot_complete


def test_disabled_never_fetches(monkeypatch):
    monkeypatch.setattr(settings, "FALCON_ENABLED", False)
    assert "CROWDSTRIKE" not in [s.name for s in build_sources("ALL")]
    with pytest.raises(SourceUnavailableError):
        FalconSource().fetch()
