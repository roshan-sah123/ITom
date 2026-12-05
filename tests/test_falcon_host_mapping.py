import pytest

from app.services.falcon_host_mapping import normalize_falcon_host


def test_falcon_host_uses_vendor_id_and_does_not_infer_health():
    assert normalize_falcon_host({
        "device_id": "sensor-1", "hostname": " test-pc ", "agent_version": "7.0",
        "last_seen": "2026-01-01T12:00:00Z", "status": "normal",
    }) == {
        "id": "sensor-1", "hostname": "TEST-PC", "agent_version": "7.0",
        "last_seen": "2026-01-01T12:00:00Z",
    }


@pytest.mark.parametrize("row", [{}, {"device_id": "sensor-2", "hostname": " "}])
def test_falcon_host_requires_source_identity(row):
    with pytest.raises(ValueError, match="identity"):
        normalize_falcon_host(row)
