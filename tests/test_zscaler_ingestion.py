import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models.ci import ConfigurationItem
from app.services.sync_service import SyncService
from app.services.telemetry_sources import SourceUnavailableError, build_sources

TOKEN_URL = "https://fixture.zslogin.net/oauth2/v1/token"
DEVICES_URL = "https://zsapi.zscalerthree.net/api/v1/devices"


def adapter(monkeypatch, *pages, page_size=2, **overrides):
    for k, v in {"ZSCALER_ENABLED": True, "SYNC_EXECUTION_ENABLED": True,
                 "ZSCALER_PORTAL_TOKEN_URL": TOKEN_URL, "ZSCALER_PORTAL_BASE_URL": "zsapi.zscalerthree.net",
                 "ZSCALER_PORTAL_CLIENT_ID": "fixture", "ZSCALER_PORTAL_CLIENT_SECRET": "fixture",
                 "GOVERNANCE_FULL_INVENTORY": True, **overrides}.items():
        monkeypatch.setattr(settings, k, v)
    instance = build_sources("ZSCALER")[0]
    monkeypatch.setattr(instance, "PAGE_SIZE", page_size)
    responses = iter([{"access_token": "fixture"}, *pages])
    calls = []

    def request(session, method, url, **kwargs):
        calls.append((method, url, kwargs))
        return next(responses)

    monkeypatch.setattr(instance, "_request", request)
    return instance, calls


def row(udid, id_=None, user="user@example.test", active=True, last=1700000000, **extra):
    return {"id": id_ or hash(udid) % 10**6, "udid": udid, "hostname": " host-" + udid, "os": "Windows 11",
            "version": "4.8.0.126", "vendor": "Dell", "model": "Latitude", "active": active, "deleted": False,
            "user": {"id": 1, "name": user}, "lastRegistrationTimestamp": last, **extra}


@pytest.mark.asyncio
async def test_zscaler_pipeline_merges_user_registrations(session, monkeypatch):
    source, calls = adapter(monkeypatch,
                            [row("a", 1, "old@example.test", active=False, last=1600000000),
                             row("a", 2, "new@example.test", last=1700000000)],
                            [row("b", 3)])
    assert (await SyncService(session).sync_single_source(source))["status"] == "SUCCESS"
    await session.commit()
    assert calls[0][:2] == ("POST", TOKEN_URL)
    assert "audience" not in calls[0][2]["data"]
    assert [(c[1], c[2]["params"]) for c in calls[1:]] == [
        (DEVICES_URL, {"page": 1, "pageSize": 2}), (DEVICES_URL, {"page": 2, "pageSize": 2})]
    assert calls[1][2]["headers"] == {"Authorization": "Bearer fixture"}
    records = {r.source_id: r for r in (await session.scalars(select(ConfigurationItem))).all()}
    assert set(records) == {"a", "b"} and records["a"].name == "HOST-A"
    assert records["a"].operating_system == "Windows 11"
    assert records["a"].attributes == {
        "registered_user": "new@example.test", "agent_version": "4.8.0.126",
        "registration_state": "Active", "device_vendor": "Dell", "device_model": "Latitude",
        "last_registration": "2023-11-14T22:13:20Z"}


def test_inactive_only_device_and_privacy(monkeypatch):
    source, _ = adapter(monkeypatch, [row("a", active=False)], GOVERNANCE_FULL_INVENTORY=False)
    [item] = source.fetch()
    assert item["attributes"]["registration_state"] == "Inactive"
    assert item["attributes"]["registered_user"] is None
    assert source.snapshot_complete


def test_deleted_registrations_are_excluded(monkeypatch):
    source, _ = adapter(monkeypatch, [row("a"), row("b", deleted=True)], [])
    assert [i["external_id"] for i in source.fetch()] == ["a"]


@pytest.mark.asyncio
async def test_malformed_identity_rows_are_rejected_not_fatal(session, monkeypatch):
    bad = row("x")
    bad["udid"] = "x\r\ny"
    source, _ = adapter(monkeypatch, [row("a"), bad], [{**row("b"), "hostname": "\n"}])
    result = await SyncService(session).sync_single_source(source)
    assert result["status"] == "SUCCESS"
    assert result["items_extracted"] == 3 and result["items_normalized"] == 1
    assert source.snapshot_evidence["rejected_rows"] == 2


@pytest.mark.parametrize("pages", [
    ([],),                                  # empty inventory
    ([row("a"), row("b")], [row("a"), row("b")]),  # repeated page
    ([{"udid": "only-bad", "hostname": "\n"}],),  # nothing valid
    ({"error": "failed"},),                 # non-list page
    ([row("a"), row("b"), row("c")],),      # oversized page
])
def test_invalid_snapshot(monkeypatch, pages):
    source, _ = adapter(monkeypatch, *pages)
    with pytest.raises(SourceUnavailableError):
        source.fetch()
    assert not source.snapshot_complete


@pytest.mark.parametrize("overrides", [
    {"SYNC_EXECUTION_ENABLED": False},
    {"ZSCALER_PORTAL_CLIENT_SECRET": ""},
    {"ZSCALER_PORTAL_TOKEN_URL": "https://evil.example/oauth2/v1/token"},
    {"ZSCALER_PORTAL_TOKEN_URL": "http://fixture.zslogin.net/oauth2/v1/token"},
    {"ZSCALER_PORTAL_BASE_URL": "https://zsapi.zscalerthree.net.evil.example"},
    {"ZSCALER_PORTAL_BASE_URL": "http://zsapi.zscalerthree.net"},
])
def test_unsafe_configuration_blocks_authentication(monkeypatch, overrides):
    source, calls = adapter(monkeypatch, **overrides)
    with pytest.raises(SourceUnavailableError):
        source.fetch()
    assert not calls
