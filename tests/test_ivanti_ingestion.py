import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models.ci import ConfigurationItem
from app.services.ivanti_source import IvantiSource, PATH
from app.services.sync_service import SyncService
from app.services.telemetry_sources import SourceUnavailableError, build_sources


HOST = "test.ivanticloud.com"
URL = "https://" + HOST + PATH
NEXT = URL + "?$scrollID=test"
ROW = {"DiscoveryId": "id-1", "DeviceName": " demo ", "OS": {"Version": "demo-os"}}


def source(monkeypatch, *pages):
    for k, v in {"IVANTI_ENABLED": True, "IVANTI_HOST": HOST, "IVANTI_TENANT_ID": "test",
                 "IVANTI_CLIENT_ID": "test", "IVANTI_CLIENT_SECRET": "fake"}.items():
        monkeypatch.setattr(settings, k, v)
    adapter = IvantiSource()
    responses = iter([{"access_token": "test-token"}, *pages])
    monkeypatch.setattr(adapter, "_get", lambda session, url, headers: next(responses))
    return adapter


@pytest.mark.parametrize("next_url", ["https://other.invalid" + PATH, URL + "?other=x", NEXT + "#fragment"])
def test_invalid_continuation_rejected(monkeypatch, next_url):
    adapter = source(monkeypatch, {"@odata.count": 2, "value": [ROW], "@odata.nextLink": next_url})
    with pytest.raises(SourceUnavailableError):
        adapter.fetch()
    assert not adapter.snapshot_complete


@pytest.mark.asyncio
async def test_ivanti_sync_and_partial_snapshot(session, monkeypatch):
    service = SyncService(session)
    first = {"@odata.count": 2, "value": [ROW], "@odata.nextLink": NEXT}
    complete = source(monkeypatch, first, {"value": [{**ROW, "DiscoveryId": "id-2"}]})
    assert (await service.sync_single_source(complete))["status"] == "SUCCESS"
    await session.commit()
    incomplete = source(monkeypatch, {"@odata.count": 2, "value": [ROW]})
    assert (await service.sync_single_source(incomplete))["status"] == "FAILED"
    await session.commit()
    items = (await session.scalars(select(ConfigurationItem))).all()
    assert [(ci.name, ci.health_tier) for ci in items] == [("DEMO", "Unknown")] * 2
    assert complete.snapshot_complete and not incomplete.snapshot_complete


def test_plain_text_token_response_is_wrapped(monkeypatch):
    class Response:
        status_code = 200
        headers = {"Content-Type": "text/plain"}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def iter_content(self, _size):
            return [b"test-bearer-token"]

    class Session:
        def get(self, *_args, **_kwargs):
            return Response()

    result = IvantiSource._get(Session(), "https://test.ivanticloud.com/api/apigatewaydataservices/v1/token", {})
    assert result == {"access_token": "test-bearer-token"}


def test_factory_is_opt_in(monkeypatch):
    monkeypatch.setattr(settings, "IVANTI_ENABLED", False)
    assert "IVANTI" not in [s.name for s in build_sources("ALL")]
    with pytest.raises(ValueError, match="disabled"):
        build_sources("IVANTI")


def test_enabled_factory_and_execution_gate(monkeypatch):
    source(monkeypatch)
    assert isinstance(build_sources("IVANTI")[0], IvantiSource)
    assert "IVANTI" in [s.name for s in build_sources("ALL")]
    monkeypatch.setattr(settings, "SYNC_EXECUTION_ENABLED", False)
    with pytest.raises(SourceUnavailableError, match="disabled"):
        build_sources("IVANTI")[0].fetch()
