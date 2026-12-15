"""Opt-in Falcon US-2 visible-host inventory adapter."""

from app.core.config import settings
from app.services.falcon_host_mapping import normalize_falcon_host
from app.services.inventory_fields import source_device_type, source_email, source_text
from app.services.telemetry_sources import SourceUnavailableError, validated_snapshot
from src.sync.inventory_http import inventory_session, request_json


ROOT = "https://api.us-2.crowdstrike.com"
_WORKSTATION_SUBTYPES = {"laptop": "Laptop", "desktop": "Desktop"}


def _ci(raw):
    """Map a host observation to a CI keyed by Falcon device_id; presence alone is not health."""
    row = normalize_falcon_host(raw)
    if len(row["id"]) > 128 or len(row["hostname"]) > 255:
        raise SourceUnavailableError("Falcon device identity exceeds CMDB limits")
    attrs = {"agent_version": source_text(row.get("agent_version"), 128),
             "last_seen": source_text(row.get("last_seen"), 64)}
    attrs["product_type_desc"] = source_text(raw.get("product_type_desc"), 128)
    attrs["device_type"] = source_device_type(raw.get("product_type_desc"))
    chassis = raw.get("chassis_type_desc")
    # Keep chassis evidence untrimmed so only exact source labels qualify.
    if not (isinstance(chassis, str) and len(chassis) <= 128 and chassis.isprintable() and chassis.strip()):
        chassis = None
    attrs["chassis_type_desc"] = chassis
    attrs["workstation_subtype"] = (
        _WORKSTATION_SUBTYPES.get(chassis.lower())
        if attrs["device_type"] == "Workstation" and chassis is not None and chassis.isascii()
        else None
    )
    attrs["user_email"] = source_email(raw.get("email")) if settings.GOVERNANCE_FULL_INVENTORY else None
    attrs["last_signed_in_user"] = (
        source_text(raw.get("last_login_user"), 256) if settings.GOVERNANCE_FULL_INVENTORY else None
    )
    return {"external_id": row["id"], "name": row["hostname"], "ci_type": "Endpoint",
            "status": "Unknown", "health_tier": "Unknown", "serial_number": row.get("serial_number"),
            "operating_system": row.get("os_version"),
            "attributes": attrs}


class FalconSource:
    name = "CROWDSTRIKE"
    snapshot_complete = False

    @staticmethod
    def _request(session, method, path, **kwargs):
        url = ROOT + path
        result = request_json(session, method, url, **kwargs)
        if not isinstance(result, dict) or result.get("errors"):
            raise SourceUnavailableError("Falcon reported a response error")
        return result

    def fetch(self):
        """Read the visible US-2 host inventory; SyncService owns persistence.

        Exchange client credentials once, then follow the opaque next cursor
        as the offset. A repeated cursor or malformed page fails the scan.
        If the reported total changes, return validated observations with
        snapshot_complete false so missing hosts cannot be retired.
        """
        self.snapshot_complete = False
        self.snapshot_evidence = {}
        if not settings.SYNC_EXECUTION_ENABLED or not settings.FALCON_ENABLED:
            raise SourceUnavailableError("Falcon extraction disabled")
        if not settings.FALCON_CLIENT_ID or not settings.FALCON_CLIENT_SECRET:
            raise SourceUnavailableError("Falcon app registration is not configured")
        with inventory_session() as session:
            token = self._request(session, "POST", "/oauth2/token", data={
                "client_id": settings.FALCON_CLIENT_ID, "client_secret": settings.FALCON_CLIENT_SECRET,
            }).get("access_token")
            if not isinstance(token, str) or not token or any(c.isspace() for c in token):
                raise SourceUnavailableError("Invalid Falcon access token")
            rows, cursors = [], set()
            params, expected = {"limit": 100}, None
            count_changed = False
            initial_total = None
            pages = 0
            for _ in range(1000):
                page = self._request(session, "GET", "/devices/combined/devices/v1",
                                     headers={"Authorization": f"Bearer {token}"}, params=params)
                meta = page.get("meta")
                pagination = meta.get("pagination") if isinstance(meta, dict) else None
                if page.get("errors") or not isinstance(pagination, dict):
                    raise SourceUnavailableError("Falcon page lacks validated pagination")
                total, batch = pagination.get("total"), page.get("resources")
                if (type(total) is not int or not 0 < total <= 100000 or
                        not isinstance(batch, list) or len(batch) > 100 or
                        len(rows) + len(batch) > 100000):
                    raise SourceUnavailableError("Invalid Falcon snapshot count")
                if expected is not None and total != expected:
                    count_changed = True
                if initial_total is None:
                    initial_total = total
                expected = total
                pages += 1
                rows.extend(batch)
                cursor = pagination.get("next")
                if cursor is None:
                    if len(rows) != expected and not count_changed:
                        raise SourceUnavailableError("Incomplete Falcon host snapshot")
                    break
                if not batch or not isinstance(cursor, str) or not 0 < len(cursor) <= 8192 or cursor in cursors:
                    raise SourceUnavailableError("Incomplete Falcon host snapshot")
                cursors.add(cursor)
                params = {"limit": 100, "offset": cursor}
            else:
                raise SourceUnavailableError("Falcon pagination limit exceeded")
        result = validated_snapshot(rows, _ci)
        self.snapshot_complete = not count_changed
        self.fetched_count = len(rows)
        self.snapshot_evidence = {
            "complete": self.snapshot_complete,
            "pages": pages,
            "initial_total": initial_total,
            "final_total": expected,
            "observed_rows": len(rows),
            "total_changes": 1 if count_changed else 0,
            "terminal_page": True,
        }
        return result
