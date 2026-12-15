"""Default commercial OneAPI Client Connector enrolled-device inventory."""
import re

from app.core.config import settings
from app.services.telemetry_sources import SourceUnavailableError
from src.sync.inventory_http import inventory_session, request_json


DEVICES = "https://api.zsapi.net/zcc/papi/public/v1/getDevices"


def _text(row, key, limit, required=False):
    value = row.get(key)
    if not required and (value is None or value == ""):
        return None
    if not isinstance(value, str) or not 0 < len(value.strip()) <= limit:
        raise SourceUnavailableError(f"Invalid ZCC {key}")
    return value.strip()


def _normalize(row):
    if not isinstance(row, dict):
        raise SourceUnavailableError("Invalid ZCC device")
    identity = _text(row, "udid", 128, True)
    hostname = _text(row, "machineHostname", 255, True).upper()
    if len(hostname) > 255:
        raise SourceUnavailableError("Invalid ZCC normalized hostname")
    attributes = {}
    for key, field in (("agentVersion", "agent_version"), ("registrationState", "registration_state"),
                       ("tunnelVersion", "tunnel_version"), ("user", "registered_user")):
        value = _text(row, key, 512)
        if value is not None:
            attributes[field] = value
    return {"external_id": identity, "name": hostname, "status": "Unknown", "health_tier": "Unknown",
            "ci_type": "Endpoint", "operating_system": _text(row, "osVersion", 128), "attributes": attributes}


class ZccSource:
    name = "ZSCALER"
    snapshot_complete = False
    _request = staticmethod(request_json)

    def fetch(self):
        self.snapshot_complete = False
        if not settings.ZCC_ENABLED or not settings.SYNC_EXECUTION_ENABLED:
            raise SourceUnavailableError("ZCC extraction disabled")
        domain = settings.ZCC_VANITY_DOMAIN or ""
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", domain):
            raise SourceUnavailableError("Invalid commercial OneAPI vanity domain label")
        if not settings.ZCC_CLIENT_ID or not settings.ZCC_CLIENT_SECRET:
            raise SourceUnavailableError("ZCC app registration not configured")
        with inventory_session() as session:
            auth = self._request(session, "POST", f"https://{domain}.zslogin.net/oauth2/v1/token",
                                 data={"grant_type": "client_credentials", "client_id": settings.ZCC_CLIENT_ID,
                                       "client_secret": settings.ZCC_CLIENT_SECRET, "audience": "https://api.zscaler.com"})
            token = auth.get("access_token") if isinstance(auth, dict) else None
            if not isinstance(token, str) or not token or any(c.isspace() for c in token):
                raise SourceUnavailableError("ZCC authentication returned no usable token")
            devices, seen = [], set()
            for page in range(1, 2002):
                rows = self._request(session, "GET", DEVICES, headers={"Authorization": f"Bearer {token}"},
                                     params={"page": page, "pageSize": 100})
                if not isinstance(rows, list) or len(rows) > 100 or len(devices) + len(rows) > 100000:
                    raise SourceUnavailableError("Invalid or oversized ZCC page")
                if not rows:
                    if not devices:
                        raise SourceUnavailableError("Empty ZCC inventory")
                    self.snapshot_complete = True
                    return devices
                for row in rows:
                    item = _normalize(row)
                    if item["external_id"] in seen:
                        raise SourceUnavailableError("Repeated ZCC device identity")
                    seen.add(item["external_id"])
                    devices.append(item)
            raise SourceUnavailableError("ZCC pagination limit exceeded")
