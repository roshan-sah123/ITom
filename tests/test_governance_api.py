from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from fastapi import APIRouter, FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event
from sqlalchemy.exc import SQLAlchemyError

from app.api.v1.router import mount_governance
from app.core.config import settings
from app.models.ci import ConfigurationItem
from app.models.sync import SyncRun


BASE = "/api/v1/governance"
SOURCES = ("INTUNE", "IVANTI", "CROWDSTRIKE")
SEEN = "2024-01-02T03:04:05+00:00"


@pytest.fixture
def portal(api_environment, monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "GOVERNANCE_POC_ENABLED", True)
    monkeypatch.setattr(settings, "GOVERNANCE_FULL_INVENTORY", False)
    app = FastAPI()
    routes = APIRouter()
    mount_governance(routes)
    app.include_router(routes, prefix="/api/v1")
    app.dependency_overrides.update(api_environment.dependency_overrides)
    return app


@pytest_asyncio.fixture
async def client(portal):
    async with AsyncClient(transport=ASGITransport(app=portal), base_url="http://localhost:8081") as http:
        yield http


def ci(source, key, *, name="WS-1234", active=True, **attrs):
    return ConfigurationItem(source_system=source, source_id=key, name=name, is_active=active,
                             ci_type="Endpoint", health_tier="Unknown", status="Unknown",
                             operating_system="Windows", serial_number="SECRET1234", attributes=attrs)


def test_routes_fail_closed(monkeypatch):
    for enabled, environment in [(False, "development"), (True, "production")]:
        monkeypatch.setattr(settings, "ENVIRONMENT", environment)
        monkeypatch.setattr(settings, "GOVERNANCE_POC_ENABLED", enabled)
        router = APIRouter()
        mount_governance(router)
        assert not router.routes


def test_worksheet_routes_mounted(portal):
    assert set(portal.openapi()["paths"]) == {
        BASE + "/sources", BASE + "/records", BASE + "/platform-coverage",
        BASE + "/platform-coverage-export",
    }


@pytest.mark.asyncio
async def test_full_hostname_worksheet(client, session, monkeypatch):
    monkeypatch.setattr(settings, "GOVERNANCE_FULL_INVENTORY", True)
    session.add_all([ci("CROWDSTRIKE", "c1", name=" cfg-linux-001 "),
                     ci("IVANTI", "i1", name="CFG-LINUX-001"),
                     ci("IVANTI", "i2", name="site-host.example"), ci("INTUNE", "i3"),
                     ci("IVANTI", "i4", name=" SITE-HOST.EXAMPLE\t"), ci("IVANTI", "i5", name=" \t "),
                     ci("CROWDSTRIKE", "c2", name="old-host.example", active=False)])
    await session.commit()
    response = await client.get(BASE + "/platform-coverage", params={"filter": "missing_crowdstrike"})
    assert response.status_code == 200
    data = response.json()
    assert data["summary"] == {"names": 3, "ivanti": 2, "crowdstrike": 1, "intune": 1, "zscaler": 0}
    assert [r["name"] for r in data["items"]] == ["SITE-HOST.EXAMPLE", "WS-1234"]

    export = await client.get(BASE + "/platform-coverage-export", params={"filter": "all"})
    assert export.status_code == 200 and export.headers["cache-control"] == "no-store"
    presence = dict(intune=False, zscaler=False)
    assert export.json() == {"total": 3, "items": [
        {"name": "CFG-LINUX-001", "crowdstrike": True, "ivanti": True, **presence, "os": "Windows", "serial": "SECRET1234"},
        {"name": "SITE-HOST.EXAMPLE", "crowdstrike": False, "ivanti": True, **presence, "os": "Windows", "serial": "SECRET1234"},
        {"name": "WS-1234", "crowdstrike": False, "ivanti": False, "intune": True, "zscaler": False,
         "os": "Windows", "serial": "SECRET1234"},
    ]}
    monkeypatch.setattr(settings, "GOVERNANCE_FULL_INVENTORY", False)
    masked = await client.get(BASE + "/platform-coverage-export", params={"filter": "all"})
    assert masked.json()["items"] == [
        {"name": "[withheld]", "crowdstrike": True, "ivanti": True, **presence},
        {"name": "[withheld]", "crowdstrike": False, "ivanti": True, **presence},
        {"name": "WS-1234", "crowdstrike": False, "ivanti": False, "intune": True, "zscaler": False,
         "serial": "****1234"},
    ]


@pytest.mark.asyncio
async def test_master_filters_combine_before_pagination_and_export(client, session):
    seen = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    session.add_all([
        ci("CROWDSTRIKE", "c1", name="WS-0001", device_type="Workstation", workstation_subtype="Laptop", last_seen=seen),
        ci("IVANTI", "i1", name="ws-0001"),
        ci("CROWDSTRIKE", "c2", name="WS-0002", device_type="Server", last_seen=seen),
        ci("CROWDSTRIKE", "c3", name="WS-0003", device_type="Workstation", workstation_subtype="Desktop", last_seen=seen),
        ci("IVANTI", "i4", name="WS-0004", device_type="Server", last_checkin_datetime=seen),
        ci("CROWDSTRIKE", "c5", name="WS-0005", device_type="Workstation", workstation_subtype="Laptop", last_seen=seen),
        ci("IVANTI", "i5", name="WS-0005", device_type="Server"),
        ci("CROWDSTRIKE", "c6", name="WS-0006", device_type="Server",
           last_seen=(datetime.now(timezone.utc) - timedelta(days=31)).isoformat()),
        ci("CROWDSTRIKE", "c7", name="WS-0007", device_type="Workstation", last_seen=seen),
    ])
    await session.commit()
    filters = [("filter", "all"), ("device_type", "laptop"), ("device_type", "server"),
               ("platform", "both"), ("platform", "crowdstrike_only"), ("last_seen", "5")]
    page = (await client.get(BASE + "/platform-coverage", params=filters + [("page_size", 1), ("page", 2)])).json()
    assert page["total"] == 2 and page["summary"] == {"names": 7, "crowdstrike": 6, "ivanti": 3, "intune": 0, "zscaler": 0}
    assert len(page["items"]) == 1 and page["items"][0]["name"] == "WS-0002"
    export = (await client.get(BASE + "/platform-coverage-export", params=filters)).json()
    assert export["total"] == 2
    assert [row["name"] for row in export["items"]] == ["WS-0001", "WS-0002"]
    workstations = await client.get(BASE + "/platform-coverage", params={"device_type": "workstation"})
    assert [row["name"] for row in workstations.json()["items"]] == ["WS-0001", "WS-0003", "WS-0007"]
    assert (await client.get(BASE + "/platform-coverage?device_type=vm")).status_code == 422


@pytest.mark.asyncio
async def test_reporting_and_gap_scopes_accept_filters_without_widening_or_disclosing(client, session, monkeypatch):
    now = datetime.now(timezone.utc)
    recent, stale = (now - timedelta(days=2)).isoformat(), (now - timedelta(days=40)).isoformat()
    session.add_all([
        ci("CROWDSTRIKE", "c1", name="WS-0001", device_type="Server", last_seen=recent),
        ci("INTUNE", "n1", name="WS-0001"),
        # Intune saw WS-0002 recently, but CrowdStrike's own observation is stale.
        ci("CROWDSTRIKE", "c2", name="WS-0002", device_type="Server", last_seen=stale),
        ci("INTUNE", "n2", name="WS-0002", last_sync_date_time=recent),
        ci("CROWDSTRIKE", "c3", name="WS-0003", device_type="Workstation", last_seen=recent),
        ci("IVANTI", "i3", name="WS-0003"),
        ci("IVANTI", "i4", name="WS-0004", device_type="Server", last_checkin_datetime=recent),
        ci("ZSCALER", "z5", name="WS-0005"),
    ])
    await session.commit()

    def names(response):
        assert response.status_code == 200, response.text
        return [row["name"] for row in response.json()["items"]]

    reporting = [("filter", "crowdstrike"), ("device_type", "server"), ("last_seen", "5")]
    assert names(await client.get(BASE + "/platform-coverage", params=reporting)) == ["WS-0001"]
    export = await client.get(BASE + "/platform-coverage-export", params=reporting)
    assert names(export) == ["WS-0001"] and export.json()["total"] == 1
    page = (await client.get(BASE + "/platform-coverage", params=reporting)).json()
    assert page["summary"] == {"names": 5, "crowdstrike": 3, "ivanti": 2, "intune": 2, "zscaler": 1}
    stale_view = [("filter", "crowdstrike"), ("last_seen", "over_30")]
    assert names(await client.get(BASE + "/platform-coverage", params=stale_view)) == ["WS-0002"]
    # A platform option outside the scope narrows to nothing rather than widening it.
    outside = [("filter", "crowdstrike"), ("platform", "ivanti_only")]
    assert names(await client.get(BASE + "/platform-coverage", params=outside)) == []

    monkeypatch.setattr(settings, "GOVERNANCE_FULL_INVENTORY", True)
    gaps = [("filter", "missing_crowdstrike"), ("platform", "ivanti_only"), ("device_type", "server")]
    rows = (await client.get(BASE + "/platform-coverage", params=gaps)).json()["items"]
    assert [row["name"] for row in rows] == ["WS-0004"]
    assert set(rows[0]) == {"name", "crowdstrike", "ivanti", "intune", "zscaler"}
    gap_export = (await client.get(BASE + "/platform-coverage-export", params=gaps)).json()
    assert gap_export == {"total": 1, "items": rows}


@pytest.mark.asyncio
async def test_master_last_seen_uses_latest_valid_source_timestamp(client, session, monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 3, 15, tzinfo=timezone.utc)

    monkeypatch.setattr("app.repositories.governance_repository.datetime", Clock, raising=False)
    session.add_all([
        ci("CROWDSTRIKE", "c1", name="WS-0001", last_seen="2026-02-01T00:00:00Z"),
        ci("IVANTI", "i1", name="WS-0001", last_checkin_datetime="2026-03-14T01:00:00+01:00"),
        ci("IVANTI", "future", name="WS-0001", last_checkin_datetime="2026-03-16T00:00:00Z"),
        ci("CROWDSTRIKE", "c2", name="WS-0002", last_seen="2026-02-12T23:59:59Z"),
        ci("CROWDSTRIKE", "c3", name="WS-0003", last_seen="2026-02-30T00:00:00Z"),
        ci("IVANTI", "i4", name="WS-0004", last_seen="2026-03-14T12:00:00Z"),
        ci("IVANTI", "i5", name="WS-0005", last_checkin_datetime="2026-03-16T00:00:00Z"),
        ci("CROWDSTRIKE", "c6", name="WS-0006", last_seen="2026-02-13T00:00:00Z"),
        ci("CROWDSTRIKE", "c7", name="WS-0007", last_seen="2026-03-14T12:00:00"),
    ])
    await session.commit()
    for selection, names in [
        ("1", ["WS-0001"]), ("5", ["WS-0001"]), ("15", ["WS-0001"]),
        ("30", ["WS-0001", "WS-0006"]), ("over_30", ["WS-0002"]),
        ("unknown", ["WS-0003", "WS-0004", "WS-0005", "WS-0007"]),
    ]:
        response = await client.get(BASE + "/platform-coverage", params={"last_seen": selection})
        assert response.status_code == 200
        assert [row["name"] for row in response.json()["items"]] == names


@pytest.mark.asyncio
async def test_master_details_use_filter_evidence_and_preserve_conflicts_and_privacy(client, session, monkeypatch):
    monkeypatch.setattr(settings, "GOVERNANCE_FULL_INVENTORY", True)
    session.add_all([
        ci("CROWDSTRIKE", "c1", device_type="Workstation", workstation_subtype="Laptop",
           last_seen="2024-01-01T00:00:00Z", last_signed_in_user="login", user_email="owner@example.test"),
        ci("IVANTI", "i1", device_type="Workstation", last_checkin_datetime=SEEN,
           last_signed_in_user="ivanti-login", user_email="owner@example.test"),
        ci("CROWDSTRIKE", "c2", name="WS-0002", device_type="Workstation", workstation_subtype="Desktop",
           last_seen="2999-01-01T00:00:00Z", user_email="one@example.test"),
        ci("IVANTI", "i2", name="ws-0002", device_type="Server", user_email="two@example.test"),
        ci("IVANTI", "i3", name="private-name", last_seen=SEEN),
        ci("CROWDSTRIKE", "c4", name="WS-0004", device_type="Workstation", workstation_subtype="Laptop"),
        ci("CROWDSTRIKE", "c5", name="WS-0004", device_type="Workstation", workstation_subtype="Desktop"),
    ])
    await session.flush()
    from sqlalchemy import select
    conflict = await session.scalar(select(ConfigurationItem).where(ConfigurationItem.source_id == "i2"))
    conflict.operating_system = "Linux"
    conflict.serial_number = "DIFFERENT"
    await session.commit()

    url = BASE + "/platform-coverage"
    page = (await client.get(url, params={"device_type": "laptop"})).json()
    assert page["total"] == 1
    assert page["items"] == [dict(name="WS-1234", crowdstrike=True, ivanti=True, intune=False, zscaler=False,
        device_type="Workstation", workstation_subtype="Laptop", os="Windows", serial="SECRET1234",
        last_signed_in_user="login", user_email="owner@example.test", last_seen=SEEN)]
    exported = (await client.get(BASE + "/platform-coverage-export?filter=all&device_type=laptop")).json()
    assert exported["items"] == page["items"]
    rows = (await client.get(url)).json()["items"]
    conflicting = next(row for row in rows if row["name"] == "WS-0002")
    assert {key: conflicting[key] for key in ("device_type", "os", "serial", "user_email")} == {
        key: "Multiple values" for key in ("device_type", "os", "serial", "user_email")}
    assert "workstation_subtype" not in conflicting and "last_seen" not in conflicting
    unknown = next(row for row in rows if row["name"] == "PRIVATE-NAME")
    assert "device_type" not in unknown and "last_seen" not in unknown
    subtype_conflict = next(row for row in rows if row["name"] == "WS-0004")
    assert subtype_conflict["device_type"] == "Workstation"
    assert subtype_conflict["workstation_subtype"] == "Multiple values"

    monkeypatch.setattr(settings, "GOVERNANCE_FULL_INVENTORY", False)
    masked = await client.get(url)
    assert all(value not in masked.text for value in ("owner@example.test", "login", "SECRET", "PRIVATE-NAME"))
    approved = next(row for row in masked.json()["items"] if row["name"] == "WS-1234")
    assert approved["serial"] == "****1234" and approved["device_type"] == "Workstation"
    assert "os" not in approved and "user_email" not in approved and "last_signed_in_user" not in approved


@pytest.mark.asyncio
async def test_master_user_prefers_crowdstrike_then_ivanti_and_keeps_conflicts(client, session, monkeypatch):
    monkeypatch.setattr(settings, "GOVERNANCE_FULL_INVENTORY", True)
    session.add_all([
        ci("IVANTI", "i1", name="IV-ONLY", last_signed_in_user="iv-user"),
        ci("CROWDSTRIKE", "c2", name="CS-NO-USER"),
        ci("IVANTI", "i2", name="CS-NO-USER", last_signed_in_user="iv-fallback"),
        ci("CROWDSTRIKE", "c3", name="CS-WINS", last_signed_in_user="cs-user"),
        ci("IVANTI", "i3", name="CS-WINS", last_signed_in_user="other-user"),
        ci("CROWDSTRIKE", "c4", name="CS-CONFLICT", last_signed_in_user="one"),
        ci("CROWDSTRIKE", "c5", name="CS-CONFLICT", last_signed_in_user="two"),
        ci("IVANTI", "i4", name="CS-CONFLICT", last_signed_in_user="three"),
        ci("IVANTI", "i5", name="IV-CONFLICT", last_signed_in_user="one"),
        ci("IVANTI", "i6", name="IV-CONFLICT", last_signed_in_user="two"),
    ])
    await session.commit()
    url = BASE + "/platform-coverage"
    users = {row["name"]: row.get("last_signed_in_user") for row in (await client.get(url)).json()["items"]}
    assert users == {"IV-ONLY": "iv-user", "CS-NO-USER": "iv-fallback", "CS-WINS": "cs-user",
                     "CS-CONFLICT": "Multiple values", "IV-CONFLICT": "Multiple values"}
    exported = (await client.get(BASE + "/platform-coverage-export?filter=all")).json()["items"]
    assert {row["name"]: row.get("last_signed_in_user") for row in exported} == users
    ivanti = (await client.get(url, params={"filter": "ivanti"})).json()["items"]
    assert {row["name"]: row.get("last_signed_in_user") for row in ivanti}["IV-ONLY"] == "iv-user"

    monkeypatch.setattr(settings, "GOVERNANCE_FULL_INVENTORY", False)
    assert "iv-user" not in (await client.get(url)).text


@pytest.mark.asyncio
async def test_coverage_compares_all_four_sources(client, session, monkeypatch):
    monkeypatch.setattr(settings, "GOVERNANCE_FULL_INVENTORY", True)
    session.add_all([
        ci("CROWDSTRIKE", "c1", name="WS-0001", last_signed_in_user="cs-user"),
        ci("IVANTI", "i1", name="ws-0001"),
        ci("INTUNE", "n1", name="WS-0001", user_principal_name="intune@example.test"),
        ci("ZSCALER", "z1", name="WS-0002", registered_user="zs@example.test",
           last_registration="2024-01-01T00:00:00Z"),
        ci("INTUNE", "n3", name="ws-0003 ", user_principal_name="only@example.test", last_sync_date_time=SEEN),
        ci("ZSCALER", "z4", name="WS-0004", active=False),
    ])
    await session.commit()
    url = BASE + "/platform-coverage"
    data = (await client.get(url)).json()
    assert data["summary"] == {"names": 3, "crowdstrike": 1, "ivanti": 1, "intune": 2, "zscaler": 1}
    flags = {row["name"]: (row["crowdstrike"], row["ivanti"], row["intune"], row["zscaler"]) for row in data["items"]}
    assert flags == {"WS-0001": (True, True, True, False), "WS-0002": (False, False, False, True),
                     "WS-0003": (False, False, True, False)}
    rows = {row["name"]: row for row in data["items"]}
    assert rows["WS-0001"]["last_signed_in_user"] == "cs-user"
    assert rows["WS-0002"]["last_signed_in_user"] == "zs@example.test" and "last_seen" not in rows["WS-0002"]
    assert rows["WS-0003"]["last_signed_in_user"] == "only@example.test"
    assert rows["WS-0003"]["last_seen"] == SEEN and rows["WS-0003"]["os"] == "Windows"

    async def names(**params):
        response = await client.get(url, params=params)
        assert response.status_code == 200
        return [row["name"] for row in response.json()["items"]]

    assert await names(filter="intune") == ["WS-0001", "WS-0003"]
    assert await names(filter="missing_intune") == ["WS-0002"]
    assert await names(filter="zscaler") == ["WS-0002"]
    assert await names(filter="missing_zscaler") == ["WS-0001", "WS-0003"]
    assert await names(platform="intune_only") == ["WS-0003"]
    assert await names(platform="zscaler_only") == ["WS-0002"]
    assert await names(platform="crowdstrike_only") == []
    assert await names(platform="all_sources") == []
    intune = (await client.get(url, params={"filter": "intune"})).json()["items"]
    assert intune[1]["last_signed_in_user"] == "only@example.test" and intune[1]["last_seen"] == SEEN
    export = await client.get(BASE + "/platform-coverage-export", params={"filter": "zscaler"})
    assert export.status_code == 200
    assert [row["name"] for row in export.json()["items"]] == ["WS-0002"]


@pytest.mark.asyncio
async def test_platform_details_source_fields_and_privacy(client, session, monkeypatch):
    session.add(ci("CROWDSTRIKE", "c1", user_email="user@example.test",
                   device_type="Server"))
    await session.commit()
    url = BASE + "/platform-coverage?filter=crowdstrike"
    masked = (await client.get(url)).json()["items"][0]
    assert masked.get("user_email") is None
    assert masked["device_type"] == "Server"
    monkeypatch.setattr(settings, "GOVERNANCE_FULL_INVENTORY", True)
    full = (await client.get(url)).json()["items"][0]
    assert full["user_email"] == "user@example.test"
    assert full["device_type"] == "Server"
    assert full["os"] == "Windows"


@pytest.mark.asyncio
async def test_reporting_export_returns_all_matching_records_and_applies_privacy(client, session, monkeypatch):
    session.add_all([
        ci("CROWDSTRIKE", f"c{i}", name=f"HOST-{i:03}", user_email="user@example.test",
           device_type="Server")
        for i in range(105)
    ] + [ci("IVANTI", "i1", name="HOST-000"), ci("IVANTI", "i2", name="ONLY-IVANTI")])
    await session.commit()
    url = BASE + "/platform-coverage-export?filter=crowdstrike"
    masked = await client.get(url)
    assert masked.status_code == 200 and masked.headers["cache-control"] == "no-store"
    assert masked.json()["total"] == len(masked.json()["items"]) == 105
    assert all("user_email" not in item for item in masked.json()["items"])

    monkeypatch.setattr(settings, "GOVERNANCE_FULL_INVENTORY", True)
    full = (await client.get(url)).json()
    assert full["total"] == len(full["items"]) == 105
    assert full["items"][0]["name"] == "HOST-000"
    assert full["items"][0]["ivanti"] is True
    assert full["items"][-1]["name"] == "HOST-104"
    assert full["items"][0]["user_email"] == "user@example.test"
    ivanti = (await client.get(BASE + "/platform-coverage-export?filter=ivanti")).json()
    assert ivanti["total"] == len(ivanti["items"]) == 2
    assert [item["name"] for item in ivanti["items"]] == ["HOST-000", "ONLY-IVANTI"]
    assert (await client.get(BASE + "/platform-coverage-export?filter=unknown")).status_code == 422


@pytest.mark.asyncio
async def test_gap_export_matches_each_source_gap_view_without_disclosing_details(client, session, monkeypatch):
    sources = ("CROWDSTRIKE", "IVANTI", "INTUNE", "ZSCALER")
    session.add_all([
        row for index, source in enumerate(sources)
        for row in (ci(source, "shared", name="WS-0000"),
                    ci(source, "unique", name=f"PRIVATE-{index}", user_email="user@example.test"))
    ])
    await session.commit()
    export_url = BASE + "/platform-coverage-export"
    monkeypatch.setattr(settings, "GOVERNANCE_FULL_INVENTORY", True)
    for index, source in enumerate(sources):
        key = source.lower()
        params = {"filter": f"missing_{key}"}
        response = await client.get(export_url, params=params)
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        result = response.json()
        view = (await client.get(BASE + "/platform-coverage", params=params)).json()
        assert result == {"total": 3, "items": view["items"]}
        assert [row["name"] for row in result["items"]] == [
            f"PRIVATE-{i}" for i in range(len(sources)) if i != index
        ]
        assert all(not row[key] and set(row) == {"name", *(s.lower() for s in sources)}
                   for row in result["items"])

    params = {"filter": "missing_zscaler"}
    narrowed = await client.get(export_url, params={**params, "platform": "both"})
    assert narrowed.status_code == 200 and narrowed.json() == {"total": 0, "items": []}
    monkeypatch.setattr(settings, "GOVERNANCE_FULL_INVENTORY", False)
    masked = await client.get(export_url, params=params)
    assert masked.status_code == 200
    assert [row["name"] for row in masked.json()["items"]] == ["[withheld]"] * 3


@pytest.mark.asyncio
async def test_reporting_export_of_empty_selection_is_complete(client):
    response = await client.get(BASE + "/platform-coverage-export?filter=ivanti")
    assert response.status_code == 200
    assert response.json() == {"total": 0, "items": []}


@pytest.mark.asyncio
async def test_requested_source_fields_survive_ingestion_and_obey_privacy(client, session, monkeypatch):
    from app.services.falcon_source import _ci
    from app.services.ivanti_source import _normalize
    from app.services.sync_service import SyncService

    monkeypatch.setattr(settings, "GOVERNANCE_FULL_INVENTORY", True)
    ivanti = _normalize({"DiscoveryId": "ivanti-id", "DeviceName": "device",
                         "DisplayName": "display", "OS": {"Version": "Windows 11"},
                         "Type": "Laptop", "System": {"Type": "Workstation"},
                         "Owner": {"Email": "owner@example.test"},
                         "LDAPUser": {"PrimaryOwner": {"Email": "ldap@example.test"}},
                         "LastSeenDate": SEEN, "PatchCompliancePercentage": 87.5,
                         "ComplianceStatus": "Compliant", "LoginName": "ivanti-login"})
    falcon = _ci({"device_id": "falcon-id", "hostname": "host", "serial_number": "serial",
                  "os_version": "Windows 11", "agent_version": "7.0", "last_seen": SEEN,
                  "product_type_desc": "Workstation", "email": "user@example.test",
                  "last_login_user": "login"})
    service = SyncService(session)
    await service.ingest_telemetry_batch([ivanti], "IVANTI")
    await service.ingest_telemetry_batch([falcon], "CROWDSTRIKE")
    await session.commit()

    i = (await client.get(BASE + "/records?source=IVANTI")).json()["items"][0]
    c = (await client.get(BASE + "/records?source=CROWDSTRIKE")).json()["items"][0]
    assert i["source_id"] == "ivanti-id" and i["os"] == "Windows 11" and i["last_seen"] == SEEN
    assert i["user"] == "ivanti-login"
    assert i["source_fields"] == {"device_name": "device", "display_name": "display",
        "type": "Laptop", "system_type": "Workstation", "owner_email": "owner@example.test",
        "primary_owner_email": "ldap@example.test", "patch_compliance_pct": 87.5,
        "compliance_status": "Compliant"}
    assert c["source_id"] == "falcon-id" and c["name"] == "HOST" and c["serial"] == "serial"
    assert c["user"] == "login" and c["last_seen"] == SEEN
    assert c["source_fields"] == {"agent_version": "7.0", "product_type_desc": "Workstation",
                                   "email": "user@example.test"}

    monkeypatch.setattr(settings, "GOVERNANCE_FULL_INVENTORY", False)
    for source in ("IVANTI", "CROWDSTRIKE"):
        response = await client.get(BASE + "/records", params={"source": source})
        assert "example.test" not in response.text
        assert "source_fields" not in response.json()["items"][0]


@pytest.mark.asyncio
async def test_source_field_projection_rejects_invalid_patch_percentages(client, session, monkeypatch):
    monkeypatch.setattr(settings, "GOVERNANCE_FULL_INVENTORY", True)
    for index, value in enumerate([0, 100, -1, 101, "50", True, None]):
        session.add(ci("IVANTI", str(index), patch_compliance_pct=value))
    await session.commit()
    items = (await client.get(BASE + "/records?source=IVANTI")).json()["items"]
    values = [item.get("source_fields", {}).get("patch_compliance_pct") for item in items]
    assert values == [0, 100, None, None, None, None, None]

@pytest.mark.asyncio
async def test_platform_details_do_not_choose_between_conflicting_source_records(client, session, monkeypatch):
    monkeypatch.setattr(settings, "GOVERNANCE_FULL_INVENTORY", True)
    session.add_all([ci("IVANTI", "i1", user_email="one@example.test", device_type="Server"),
                     ci("IVANTI", "i2", user_email="two@example.test", device_type="Workstation")])
    await session.commit()
    item = (await client.get(BASE + "/platform-coverage?filter=ivanti")).json()["items"][0]
    assert item["user_email"] == "Multiple values"
    assert item["device_type"] == "Multiple values"


@pytest.mark.asyncio
async def test_zscaler_native_inventory_preserves_scope_and_privacy(client, session, monkeypatch):
    session.add(ci("ZSCALER", "id-1", name="private-zcc-device", registered_user="zcc-user",
                   agent_version="4.3", registration_state="Active", device_vendor="Dell",
                   device_model="Latitude", last_registration="2024-01-02T03:04:05Z", last_seen=SEEN))
    await session.commit()

    url = BASE + "/records?source=ZSCALER"
    monkeypatch.setattr(settings, "GOVERNANCE_FULL_INVENTORY", False)
    masked = (await client.get(url)).json()["items"][0]
    assert masked["name"] == "[withheld]" and masked["user"] is None
    assert "source_fields" not in masked
    monkeypatch.setattr(settings, "GOVERNANCE_FULL_INVENTORY", True)
    full = (await client.get(url)).json()["items"][0]
    assert full["name"] == "private-zcc-device" and full["user"] == "zcc-user"
    assert full["last_seen"] is None
    assert full["source_fields"] == dict(agent_version="4.3", registration_state="Active", device_vendor="Dell",
                                         device_model="Latitude", last_registration="2024-01-02T03:04:05Z")
    sources = (await client.get(BASE + "/sources")).json()["sources"]
    assert next(row for row in sources if row["source"] == "ZSCALER") == dict(
        source="ZSCALER", active_records=1, last_success_at=None, last_attempt_status=None)
    assert (await client.get(BASE + "/platform-coverage")).json()["summary"]["zscaler"] == 1


@pytest.mark.asyncio
async def test_sources_count_records_and_separate_attempt_from_success(client, session):
    old = datetime(2024, 1, 1, tzinfo=timezone.utc)
    recent = datetime(2024, 1, 2, tzinfo=timezone.utc)
    session.add_all([
        ci("INTUNE", "1"), ci("INTUNE", "2"), ci("IVANTI", "1", active=False), ci("SOLARWINDS", "1"),
        SyncRun(source_system="ALL", status="SUCCESS", started_at=recent, completed_at=recent),
        SyncRun(source_system="INTUNE", status="SUCCESS", started_at=old, completed_at=old),
        SyncRun(source_system="INTUNE", status="PARTIAL", started_at=recent, completed_at=recent),
        SyncRun(source_system="IVANTI", status="FAILED", started_at=recent, completed_at=recent),
    ])
    await session.commit()
    result = await client.get(BASE + "/sources")
    assert result.status_code == 200 and result.headers["cache-control"] == "no-store"
    assert result.json() == {"sources": [
        dict(source=s, active_records=n, last_success_at=t, last_attempt_status=a)
        for s, n, t, a in zip((*SOURCES, "ZSCALER"), (2, 0, 0, 0), (old.isoformat(), None, None, None),
                              ("PARTIAL", "FAILED", None, None))
    ]}


@pytest.mark.asyncio
@pytest.mark.parametrize("source,time_key,user_key", [
    ("INTUNE", "last_sync_date_time", "user_principal_name"),
    ("IVANTI", "last_checkin_datetime", "last_signed_in_user"),
    ("CROWDSTRIKE", "last_seen", "last_signed_in_user"),
])
async def test_records_full_mode_provenance(client, session, monkeypatch, source, time_key, user_key):
    monkeypatch.setattr(settings, "GOVERNANCE_FULL_INVENTORY", True)
    attrs = {key: "2001-01-01T00:00:00Z" for key in ("last_seen", "last_checkin_datetime", "last_sync_date_time")}
    attrs.update({time_key: SEEN, "last_signed_in_user": "wrong", "user_principal_name": "wrong"})
    if user_key:
        attrs[user_key] = "native-user"
    session.add_all([ci(s, "private-key", name="private-name", **(attrs if s == source else {})) for s in SOURCES])
    await session.commit()
    response = await client.get(BASE + "/records", params={"source": source})
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert response.json() == dict(total=1, page=1, page_size=25, items=[
        dict(name="private-name", source_id="private-key", os="Windows", serial="SECRET1234",
             user="native-user" if user_key else None, last_seen=SEEN)])


@pytest.mark.asyncio
async def test_ivanti_preserves_source_spelling_and_absent_evidence(client, session, monkeypatch):
    monkeypatch.setattr(settings, "GOVERNANCE_FULL_INVENTORY", True)
    row = ci("IVANTI", "id-1", name="HOST-NORTH", source_hostname="Host-North",
             last_seen=SEEN, last_login_timestamp=SEEN, last_signed_in_user="ivanti-login")
    row.operating_system = row.serial_number = None
    session.add(row)
    await session.commit()
    result = await client.get(BASE + "/records?source=IVANTI")
    assert result.json()["items"] == [dict(name="Host-North", source_id="id-1", os=None,
                                          serial=None, user="ivanti-login", last_seen=None)]


@pytest.mark.asyncio
async def test_os_allowlist_only_applies_in_masked_mode(client, session, monkeypatch):
    values = ["Windows 11", "macOS 14.4.1", "iOS 17", "Windows 11 - employee@example.test",
              "Windows\nemployee", "Android 14 private", "private@example.test", "Wİndows 11"]
    for i, value in enumerate(values):
        row = ci("INTUNE", str(i))
        row.operating_system = value
        session.add(row)
    await session.commit()
    url = BASE + "/records?source=INTUNE"
    assert [r["os"] for r in (await client.get(url)).json()["items"]] == values[:3] + [None] * 5
    monkeypatch.setattr(settings, "GOVERNANCE_FULL_INVENTORY", True)
    assert (await client.get(url)).json()["items"][3]["os"] == values[3]


@pytest.mark.asyncio
async def test_generated_intune_name_and_minimum_timestamp_are_not_evidence(client, session, monkeypatch):
    session.add_all([ci(s, "abcdef0199", name="Device-abcdef01", last_sync_date_time="0001-01-01T00:00:00Z")
                     for s in ["INTUNE", "CROWDSTRIKE"]])
    session.add(ci("INTUNE", "other", name="Device-abcdef01"))
    await session.commit()
    for full in [False, True]:
        monkeypatch.setattr(settings, "GOVERNANCE_FULL_INVENTORY", full)
        first, second = (await client.get(BASE + "/records?source=INTUNE")).json()["items"]
        assert first["name"] is None and first["last_seen"] is None
        assert second["name"] == ("Device-abcdef01" if full else "[withheld]")
    assert (await client.get(BASE + "/records?source=CROWDSTRIKE")).json()["items"][0]["name"] == "Device-abcdef01"


@pytest.mark.asyncio
async def test_repository_returns_only_bounded_exact_json_strings(session):
    from app.repositories.governance_repository import GovernanceRepository
    from app.schemas.governance import GovernanceSource

    repo = GovernanceRepository(session)
    for source, key, column, limit in [
        ("IVANTI", "source_hostname", "native_name", 255), ("INTUNE", "user_principal_name", "user", 256),
        ("CROWDSTRIKE", "last_signed_in_user", "user", 256), ("CROWDSTRIKE", "last_seen", "last_seen", 64),
    ]:
        # Test below the service layer: these payloads must not reach Python.
        values = ["é" * limit, "x" * limit + " ", True, 42, [key], {"raw": key}, None,
                  "x\0" + "x" * limit]
        prefix = column + "-"
        for i, value in enumerate(values):
            session.add(ci(source, prefix + str(i), **{key: value}))
        session.add(ci(source, prefix + "8", **{key.upper(): "wrong", key + "2": "wrong", "nested": {key: "wrong"}}))
        await session.flush()
        rows = await repo.records(GovernanceSource(source), 1, 100, include_user=True)
        assert [r[column] for r in rows if r["source_id"].startswith(prefix)] == [values[0]] + [None] * 8


@pytest.mark.asyncio
async def test_native_paging_and_default_masking(client, session, db_engine):
    session.add_all([ci("INTUNE", "id-1", user_principal_name="private-user"),
                     ci("INTUNE", "id-2", last_sync_date_time="2999-01-01T00:00:00Z"),
                     ci("INTUNE", "private-key", name="private-name"),
                     ci("IVANTI", "id-1"), ci("INTUNE", "id-0", active=False)])
    await session.commit()
    statements = []

    def observe(conn, cursor, statement, *args):
        statements.append(statement)

    event.listen(db_engine.sync_engine, "before_cursor_execute", observe)
    try:
        for page, keys in enumerate([["id-1", "id-2"], ["[withheld]"], []], start=1):
            statements.clear()
            response = await client.get(BASE + "/records", params=dict(source="INTUNE", page=page, page_size=2))
            assert response.status_code == 200
            assert len(statements) == 1  # includes the true total even on an empty page
            assert not any(private in response.text for private in ("private-", "SECRET"))
            items = [dict(name="WS-1234" if page == 1 else "[withheld]", source_id=k, os="Windows",
                          serial="****1234" if page == 1 else None, user=None, last_seen=None) for k in keys]
            assert response.json() == dict(total=3, page=page, page_size=2, items=items)
    finally:
        event.remove(db_engine.sync_engine, "before_cursor_execute", observe)


@pytest.mark.asyncio
async def test_governance_shared_access_rejects_untrusted_requests(portal, monkeypatch):
    from httpx import ASGITransport, AsyncClient

    monkeypatch.setattr(settings, "MODULE_NETWORK_ACCESS", False)
    monkeypatch.setattr(settings, "MODULE_SHARED_ORIGIN", "https://shared.example")
    monkeypatch.setattr(settings, "MODULE_SHARED_ACCESS_KEY", "test-shared-key")
    monkeypatch.setattr(settings, "SECRET_KEY", "test-session-secret-at-least-32-characters")
    transport = ASGITransport(app=portal, client=("192.0.2.1", 1234))
    headers = {"Origin": "https://shared.example", "Sec-Fetch-Site": "same-origin"}
    async with AsyncClient(transport=transport, base_url="https://shared.example", headers=headers) as remote:
        for extra in [{"Origin": "https://other.example"}, {"Host": "other.example"},
                      {"Sec-Fetch-Site": "cross-site"}]:
            assert (await remote.get(BASE + "/sources", headers=extra)).status_code == 403
        assert (await remote.get(BASE + "/sources")).status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize("network_access", [False, True])
async def test_shared_master_coverage_and_export_require_module_session(portal, session, monkeypatch, network_access):
    import time
    from app.api.v1.endpoints.module_access import COOKIE, SESSION_SECONDS, signature
    from httpx import ASGITransport, AsyncClient

    monkeypatch.setattr(settings, "MODULE_NETWORK_ACCESS", network_access)
    monkeypatch.setattr(settings, "MODULE_SHARED_ORIGIN", "https://shared.example")
    monkeypatch.setattr(settings, "MODULE_SHARED_ACCESS_KEY", "test-shared-key")
    monkeypatch.setattr(settings, "SECRET_KEY", "test-session-secret-at-least-32-characters")
    transport = ASGITransport(app=portal, client=("192.0.2.10", 1234))
    headers = {"Origin": "https://shared.example", "Sec-Fetch-Site": "same-origin"}
    async with AsyncClient(transport=transport, base_url="https://shared.example", headers=headers) as remote:
        coverage = BASE + "/platform-coverage?filter=all&page_size=1"
        export = BASE + "/platform-coverage-export?filter=all"
        gap_export = BASE + "/platform-coverage-export?filter=missing_zscaler"
        assert (await remote.get(coverage)).status_code == 401
        assert (await remote.get(export)).status_code == 401
        assert (await remote.get(gap_export)).status_code == 401

        payload = f"{int(time.time()) + SESSION_SECONDS}.{'a' * 32}"
        remote.cookies.set(COOKIE, f"{payload}.{signature(payload)}")
        for path in (coverage, export, gap_export):
            response = await remote.get(path)
            assert response.status_code == 200, response.text
            assert response.headers["cache-control"] == "no-store"


@pytest.mark.asyncio
async def test_records_validation(client):
    for query in ["", "source=OTHER", "source=INTUNE&page=0", "source=IVANTI&page_size=101",
                  "source=INTUNE&page=no", "source=INTUNE&page=10001"]:
        assert (await client.get(BASE + "/records?" + query)).status_code == 422


@pytest.mark.asyncio
async def test_database_failure_is_not_empty_success(client, monkeypatch):
    from sqlalchemy.ext.asyncio import AsyncSession

    async def fail(*args, **kwargs):
        raise SQLAlchemyError("private diagnostic")

    monkeypatch.setattr(AsyncSession, "execute", fail)
    for route in ["/sources", "/records?source=IVANTI"]:
        response = await client.get(BASE + route)
        assert response.status_code == 503 and "private diagnostic" not in response.text
