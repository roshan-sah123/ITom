"""Exercise the registered ALL job without starting a scheduler or contacting a tenant."""
from datetime import timedelta
from unittest.mock import Mock

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.core.config import settings
from app.core.database import create_engine_for_url
from app.models.base import Base
from app.models.ci import ConfigurationItem
from app.models.sync import SyncRun
from app.services.falcon_source import FalconSource
from app.services.ivanti_source import IvantiSource
from app.services.telemetry_sources import IntuneSource, SolarWindsSource
from app.services.zcc_source import ZccSource
from app.workers import scheduler


@pytest_asyncio.fixture
async def db_engine():
    # Keep the shared session-factory and ASGI fixtures, without a database file.
    engine = create_engine_for_url("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        yield engine
    finally:
        await engine.dispose()


def install_cycle(monkeypatch, cycle):
    name = f"endpoint-{cycle}"
    graph = Mock()
    graph.fetch_managed_devices.return_value = [{"id": "graph-1", "deviceName": name}]
    monkeypatch.setattr(IntuneSource, "_resolve_client", lambda self: graph)

    # SolarWinds is not a Phase 1 endpoint collector, but is always part of ALL.
    orion = Mock()
    orion.fetch_nodes.return_value = [{"NodeID": 1, "Caption": "fixture-node"}]
    orion.fetch_groups.return_value = orion.fetch_group_members.return_value = []
    monkeypatch.setattr(SolarWindsSource, "_resolve_client", lambda self: orion)

    token = {"access_token": "fixture"}
    ivanti = [{"DiscoveryId": "iv-1", "DeviceName": name}]
    if cycle == 1:
        ivanti.append({"DiscoveryId": "iv-2", "DeviceName": "second-device"})
    # On cycle two the claimed total is still two, but there is no second row.
    monkeypatch.setattr(IvantiSource, "_get", Mock(side_effect=[
        token, {"@odata.count": 2, "value": ivanti},
    ]))
    monkeypatch.setattr(FalconSource, "_request", Mock(side_effect=[token, {
        "resources": [{"device_id": "fal-1", "hostname": name}],
        "meta": {"pagination": {"total": 1}}, "errors": [],
    }]))
    monkeypatch.setattr(ZccSource, "_request", Mock(side_effect=[
        token, [{"udid": "zcc-1", "machineHostname": name}], [],
    ]))


@pytest.mark.asyncio
async def test_scheduled_phase_one_partial_cycle(db_session_factory, api_client, monkeypatch, caplog):
    for key, value in {
        "SYNC_EXECUTION_ENABLED": True, "SYNC_INTERVAL_SECONDS": 137,
        "SPLUNK_ASSETS_ENABLED": False, "IVANTI_ENABLED": True,
        "IVANTI_HOST": "fixture.ivanticloud.com", "IVANTI_TENANT_ID": "fixture",
        "IVANTI_CLIENT_ID": "fixture", "IVANTI_CLIENT_SECRET": "fixture",
        "FALCON_ENABLED": True, "FALCON_CLIENT_ID": "fixture", "FALCON_CLIENT_SECRET": "fixture",
        "ZCC_ENABLED": True, "ZCC_VANITY_DOMAIN": "fixture",
        "ZCC_CLIENT_ID": "fixture", "ZCC_CLIENT_SECRET": "fixture",
    }.items():
        monkeypatch.setattr(settings, key, value)
    monkeypatch.setattr(scheduler, "AsyncSessionLocal", db_session_factory)
    job = scheduler.create_scheduler().get_job(scheduler.JOB_ID)
    assert job.trigger.interval == timedelta(seconds=137)
    assert job.max_instances == 1 and job.coalesce
    caplog.set_level("INFO", logger="itom.scheduler")

    sources = {"INTUNE", "SOLARWINDS", "IVANTI", "CROWDSTRIKE", "ZSCALER"}
    previous_runs = set()
    last_success = {}
    for cycle in (1, 2):
        install_cycle(monkeypatch, cycle)
        await job.func()
        overall = "SUCCESS" if cycle == 1 else "PARTIAL"
        assert f"Scheduled sync completed with status: {overall}" in caplog.messages

        async with db_session_factory() as session:
            runs = (await session.scalars(select(SyncRun))).all()
            new = [r for r in runs if r.id not in previous_runs]
            assert len(new) == len(sources)
            assert {r.source_system for r in new} == sources
            previous_runs.update(r.id for r in new)
            items = (await session.scalars(select(ConfigurationItem))).all()
            inventory = {(ci.source_system, ci.source_id): ci.name for ci in items if ci.is_active}
            assert inventory == {
                ("INTUNE", "graph-1"): f"endpoint-{cycle}",
                ("CROWDSTRIKE", "fal-1"): f"ENDPOINT-{cycle}",
                ("ZSCALER", "zcc-1"): f"ENDPOINT-{cycle}",
                ("IVANTI", "iv-1"): "ENDPOINT-1", ("IVANTI", "iv-2"): "SECOND-DEVICE",
                ("SOLARWINDS", "SW-NODE-1"): "fixture-node",
            }

        response = await api_client.get("/api/v1/system/freshness")
        assert response.status_code == 200
        freshness = response.json()["sources"]
        for run in new:
            source = run.source_system
            entry = freshness[source]
            failed = cycle == 2 and source == "IVANTI"
            assert run.status == entry["last_attempt_status"] == ("FAILED" if failed else "SUCCESS")
            timestamp = entry["last_synchronized_at"]
            if failed:
                assert run.items_persisted == run.records_retired == 0
                assert timestamp == last_success[source]
                assert entry["last_attempt_at"] > timestamp
            else:
                assert entry["status"] == "FRESH"
                assert timestamp is not None
                if cycle == 2:
                    assert timestamp > last_success[source]
                last_success[source] = timestamp
