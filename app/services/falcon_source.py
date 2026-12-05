"""Opt-in Falcon US-2 visible-host inventory adapter."""

from app.core.config import settings
from app.services.falcon_host_mapping import normalize_falcon_host
from app.services.telemetry_sources import SourceUnavailableError, validated_snapshot
from src.sync.inventory_http import inventory_session, request_json


ROOT = "https://api.us-2.crowdstrike.com"


def _ci(raw):
    row = normalize_falcon_host(raw)
    if len(row["id"]) > 128 or len(row["hostname"]) > 255:
        raise SourceUnavailableError("Falcon device identity exceeds CMDB limits")
    return {"external_id": row["id"], "name": row["hostname"], "ci_type": "Endpoint",
            "status": "Unknown", "health_tier": "Unknown", "serial_number": row.get("serial_number"),
            "operating_system": row.get("os_version"),
            "attributes": {k: row[k] for k in ("agent_version", "last_seen") if k in row}}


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
        self.snapshot_complete = False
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
            for _ in range(1000):
                page = self._request(session, "GET", "/devices/combined/devices/v1",
                                     headers={"Authorization": f"Bearer {token}"}, params=params)
                meta = page.get("meta")
                pagination = meta.get("pagination") if isinstance(meta, dict) else None
                if page.get("errors") or not isinstance(pagination, dict):
                    raise SourceUnavailableError("Falcon page lacks validated pagination")
                total, batch = pagination.get("total"), page.get("resources")
                if (type(total) is not int or not 0 < total <= 100000 or
                        expected not in (None, total) or not isinstance(batch, list) or
                        len(batch) > 100 or len(rows) + len(batch) > total):
                    raise SourceUnavailableError("Invalid Falcon snapshot count")
                expected = total
                rows.extend(batch)
                if len(rows) == expected:
                    break
                cursor = pagination.get("next")
                if not batch or not isinstance(cursor, str) or not 0 < len(cursor) <= 8192 or cursor in cursors:
                    raise SourceUnavailableError("Incomplete Falcon host snapshot")
                cursors.add(cursor)
                params = {"limit": 100, "offset": cursor}
            else:
                raise SourceUnavailableError("Falcon pagination limit exceeded")
        result = validated_snapshot(rows, _ci)
        self.snapshot_complete = True
        return result
