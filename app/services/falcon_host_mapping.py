"""Map a Falcon Hosts device detail to a staging reconciliation record."""

from collections.abc import Mapping


def normalize_falcon_host(row: Mapping[str, object]) -> dict[str, str]:
    device_id, hostname = row.get("device_id"), row.get("hostname")
    if not isinstance(device_id, str) or not device_id.strip():
        raise ValueError("Falcon source identity is missing a device ID.")
    if not isinstance(hostname, str) or not hostname.strip():
        raise ValueError("Falcon source identity is missing a hostname.")
    result = {"id": device_id.strip(), "hostname": hostname.strip().upper()}
    for key in ("serial_number", "os_version", "agent_version", "last_seen"):
        value = row.get(key)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"Unexpected Falcon field type: {key}.")
        if isinstance(value, str) and value.strip():
            result[key] = value.strip()
    return result
