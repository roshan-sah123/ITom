import pytest
import requests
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


def test_transient_falcon_transport_errors_retry_before_failing(monkeypatch):
    from src.sync import inventory_http

    attempts = {"count": 0}
    response = requests.Response()
    response.status_code = 200
    response._content_consumed = True
    response.iter_content = lambda _size: [b'{"resources": []}']

    class Session:
        def request(self, *_args, **_kwargs):
            attempts["count"] += 1
            if attempts["count"] < 3:
                raise requests.ConnectionError("temporary")
            return response

    monkeypatch.setattr(inventory_http, "_retry_delay", lambda _attempt, _response=None: None)
    result = inventory_http.request_json(
        Session(), "GET", "https://api.us-2.crowdstrike.com/devices",
    )
    assert result == {"resources": []}
    assert attempts["count"] == 3


def test_falcon_authentication_failures_are_not_retried(monkeypatch):
    from src.sync import inventory_http

    response = requests.Response()
    response.status_code = 401
    response._content_consumed = True

    class Session:
        def request(self, *_args, **_kwargs):
            attempts["count"] += 1
            return response

    attempts = {"count": 0}
    monkeypatch.setattr(inventory_http, "_retry_delay", lambda _attempt, _response=None: None)
    with pytest.raises(SourceUnavailableError, match="HTTP 401"):
        inventory_http.request_json(
            Session(), "GET", "https://api.us-2.crowdstrike.com/devices",
        )
    assert attempts["count"] == 1
