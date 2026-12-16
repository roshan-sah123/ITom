"""Read-only Zscaler Internet Access device inventory (ZIdentity OAuth + /api/v1/devices)."""
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

from app.core.config import settings
from app.services.inventory_fields import source_email, source_text
from app.services.telemetry_sources import SourceUnavailableError, validated_snapshot
from src.sync.inventory_http import inventory_session, request_json

_TOKEN_HOST = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.zslogin\.net")
_API_HOST = re.compile(r"zsapi\.(?:zscaler|zscalerone|zscalertwo|zscalerthree|zscloud|zscalerbeta"
                       r"|zscalergov|zscalerten|zspreview)\.net")
MAX_PAGES = 500
MAX_ROWS = 200000


def _https_url(value, host_pattern, paths):
    value = (value or "").strip()
    if value and "://" not in value:
        value = "https://" + value
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        return None
    host = parts.hostname or ""
    if (parts.scheme != "https" or port is not None or parts.username or parts.password
            or parts.query or parts.fragment or not host_pattern.fullmatch(host) or parts.path not in paths):
        return None
    return f"https://{host}"


def _timestamp(value):
    if type(value) is not int or not 0 < value < 4102444800:
        return None
    return datetime.fromtimestamp(value, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _rank(row):
    last = row.get("lastRegistrationTimestamp")
    ident = row.get("id")
    return (row.get("active") is True, last if type(last) is int else 0, ident if type(ident) is int else 0)


def _ci(registrations):
    """One CI per UDID; the active, most recent registration supplies the user."""
    row = max(registrations, key=_rank)
    udid = source_text(row.get("udid"), 128)
    hostname = source_text(row.get("hostname"), 255)
    if udid is None or hostname is None:
        raise SourceUnavailableError("Invalid Zscaler device identity")
    user = row.get("user") if isinstance(row.get("user"), dict) else {}
    name = user.get("name")
    registered_user = source_email(name) or source_text(name, 256)
    return {
        "external_id": udid, "name": hostname.upper(), "ci_type": "Endpoint",
        "status": "Unknown", "health_tier": "Unknown",
        "operating_system": source_text(row.get("os"), 128),
        "attributes": {
            "registered_user": registered_user if settings.GOVERNANCE_FULL_INVENTORY else None,
            "agent_version": source_text(row.get("version"), 128),
            "registration_state": "Active" if any(r.get("active") is True for r in registrations) else "Inactive",
            "device_vendor": source_text(row.get("vendor"), 128),
            "device_model": source_text(row.get("model"), 128),
            "last_registration": _timestamp(row.get("lastRegistrationTimestamp")),
        },
    }


class ZscalerSource:
    name = "ZSCALER"
    snapshot_complete = False
    PAGE_SIZE = 1000
    _request = staticmethod(request_json)

    def fetch(self):
        """Read every device registration page; SyncService owns persistence.

        Rows are user registrations, so a device can appear more than once and
        is merged by UDID. Only a terminal short page marks the scan complete.
        """
        self.snapshot_complete = False
        self.snapshot_evidence = {}
        self.fetched_count = 0
        if not settings.ZSCALER_ENABLED or not settings.SYNC_EXECUTION_ENABLED:
            raise SourceUnavailableError("Zscaler extraction disabled")
        token_root = _https_url(settings.ZSCALER_PORTAL_TOKEN_URL, _TOKEN_HOST, {"/oauth2/v1/token"})
        api_root = _https_url(settings.ZSCALER_PORTAL_BASE_URL, _API_HOST, {"", "/", "/api/v1", "/api/v1/"})
        if not token_root or not api_root:
            raise SourceUnavailableError("Invalid Zscaler token or API URL")
        if not settings.ZSCALER_PORTAL_CLIENT_ID or not settings.ZSCALER_PORTAL_CLIENT_SECRET:
            raise SourceUnavailableError("Zscaler API client is not configured")
        with inventory_session() as session:
            auth = self._request(session, "POST", token_root + "/oauth2/v1/token", data={
                "grant_type": "client_credentials", "client_id": settings.ZSCALER_PORTAL_CLIENT_ID,
                "client_secret": settings.ZSCALER_PORTAL_CLIENT_SECRET})
            token = auth.get("access_token") if isinstance(auth, dict) else None
            if not isinstance(token, str) or not token or any(c.isspace() for c in token):
                raise SourceUnavailableError("Zscaler authentication returned no usable token")
            devices, observed, rejected, previous = {}, 0, 0, None
            for page in range(1, MAX_PAGES + 1):
                rows = self._request(session, "GET", api_root + "/api/v1/devices",
                                     headers={"Authorization": f"Bearer {token}"},
                                     params={"page": page, "pageSize": self.PAGE_SIZE})
                if (not isinstance(rows, list) or len(rows) > self.PAGE_SIZE or observed + len(rows) > MAX_ROWS
                        or not all(isinstance(r, dict) for r in rows)):
                    raise SourceUnavailableError("Invalid or oversized Zscaler page")
                if rows and rows == previous:
                    raise SourceUnavailableError("Repeated Zscaler page")
                previous = rows
                observed += len(rows)
                for row in rows:
                    if row.get("deleted") is True:
                        continue
                    udid = source_text(row.get("udid"), 128)
                    if udid is None or source_text(row.get("hostname"), 255) is None:
                        # Some tenant rows carry control characters inside the UDID; skip, don't fail the scan.
                        rejected += 1
                        continue
                    devices.setdefault(udid, []).append(row)
                if len(rows) < self.PAGE_SIZE:
                    break
            else:
                raise SourceUnavailableError("Zscaler pagination limit exceeded")
        result = validated_snapshot([{"registrations": r} for r in devices.values()],
                                    lambda item: _ci(item["registrations"]))
        self.snapshot_complete = True
        self.fetched_count = len(result) + rejected
        self.snapshot_evidence = {"complete": True, "pages": page, "observed_rows": observed,
                                  "devices": len(result), "rejected_rows": rejected, "terminal_page": True}
        return result
