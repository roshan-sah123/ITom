"""Read-only Ivanti Neurons People and Device Inventory source."""

import json
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit

import requests

from app.core.config import settings
from app.services.inventory_fields import source_device_type, source_email, source_text
from app.services.telemetry_sources import SourceUnavailableError, validated_snapshot
from src.sync.source_transport import proxy_request_options

PATH = "/api/apigatewaydataservices/v1/devices"
TOKEN_PATH = "/api/apigatewaydataservices/v1/token"
SELECT_FIELDS = ("DiscoveryId,DeviceName,DisplayName,OS,Type,System,Owner,LDAPUser,"
                 "LastSeenDate,PatchCompliancePercentage,ComplianceStatus,LoginName")
RETRYABLE_STATUSES = {429, 500, 502, 503, 504}
MAX_ATTEMPTS = 3
MAX_AUTH_REFRESHES = 3
PROGRESS_INTERVAL_SECONDS = 60
logger = logging.getLogger("itom.sources")

# DEX Health Thresholds for Ivanti devices
DEVICE_CHECKIN_FRESH_HOURS = 24
DEVICE_CHECKIN_STALE_HOURS = 7 * 24
PATCH_COMPLIANCE_HEALTHY_PCT = 90.0
PATCH_COMPLIANCE_WARNING_PCT = 75.0


def _retry_delay(attempt, response=None):
    try:
        # HTTP errors are falsey Response objects but still carry retry headers.
        retry_after = float(response.headers.get("Retry-After", "")) if response is not None else 0
    except (TypeError, ValueError):
        retry_after = 0
    time.sleep(min(retry_after, 10) if retry_after > 0 else min(2 ** attempt, 4))


def _strip_ivanti_padding(value):
    if not isinstance(value, str):
        return value
    cleaned = value.strip().rstrip("\x00").strip()
    return None if "\x00" in cleaned else cleaned


def _parse_ivanti_datetime(value):
    """Parse ISO datetime string from Ivanti API."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        value = value.strip()
        # Handle formats: 2026-12-07T14:30:00Z or 2026-12-07T14:30:00+00:00
        if value.endswith("Z"):
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        else:
            dt = datetime.fromisoformat(value)
        # Ensure timezone-aware
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (ValueError, TypeError):
        return None


def _calculate_device_availability(last_checkin_datetime):
    """
    Calculate device availability status and hours since last check-in.
    
    Returns: (status_string, hours_since_checkin)
    - "Up": checked in within 24h
    - "Warning": checked in within 7 days
    - "Down": not checked in for 7+ days
    """
    if not last_checkin_datetime:
        return "Unknown", None
    
    now = datetime.now(timezone.utc)
    if not isinstance(last_checkin_datetime, datetime):
        return "Unknown", None
    
    hours_since = (now - last_checkin_datetime).total_seconds() / 3600
    
    if hours_since < DEVICE_CHECKIN_FRESH_HOURS:
        return "Up", hours_since
    elif hours_since < DEVICE_CHECKIN_STALE_HOURS:
        return "Warning", hours_since
    else:
        return "Down", hours_since


def _calculate_ivanti_health_tier(last_checkin_datetime, patch_compliance_pct=None):
    """
    Calculate health_tier based on device availability and patch compliance.
    
    Returns: "High", "Medium", "Low", or "Unknown"
    """
    if last_checkin_datetime is None:
        # No checkin data available - return Unknown
        return "Unknown"
    
    availability_status, _ = _calculate_device_availability(last_checkin_datetime)
    
    # Device availability is primary health indicator
    if availability_status == "Up":
        base_health = "High"
    elif availability_status == "Warning":
        base_health = "Medium"
    else:
        base_health = "Low"
    
    # Patch compliance can downgrade health
    if patch_compliance_pct is not None:
        if patch_compliance_pct < PATCH_COMPLIANCE_WARNING_PCT:
            base_health = "Low"
        elif patch_compliance_pct < PATCH_COMPLIANCE_HEALTHY_PCT and base_health == "High":
            base_health = "Medium"
    
    return base_health


def _normalize(row):
    """Map one device to a CI keyed by DiscoveryId, not its display name.

    Check-in and patch evidence live in ``attributes``. Missing evidence is
    unknown; the derived health tier is not a vendor vulnerability finding.
    """
    identity = _strip_ivanti_padding(row.get("DiscoveryId"))
    hostname = _strip_ivanti_padding(row.get("DeviceName"))
    if not isinstance(hostname, str) or not hostname.strip():
        hostname = _strip_ivanti_padding(row.get("DisplayName"))
    if not isinstance(identity, str) or not 0 < len(identity.strip()) <= 128:
        raise SourceUnavailableError("Invalid Ivanti discovery ID")
    if not isinstance(hostname, str) or not 0 < len(hostname.strip().upper()) <= 255:
        raise SourceUnavailableError("Invalid Ivanti device name")
    
    os_info = row.get("OS")
    version = _strip_ivanti_padding(os_info.get("Version")) if isinstance(os_info, dict) else None
    if version is not None and (not isinstance(version, str) or len(version) > 128):
        raise SourceUnavailableError("Invalid Ivanti OS version")
    system = row.get("System") if isinstance(row.get("System"), dict) else {}
    owner = row.get("Owner") if isinstance(row.get("Owner"), dict) else {}
    ldap = row.get("LDAPUser") if isinstance(row.get("LDAPUser"), dict) else {}
    primary = ldap.get("PrimaryOwner") if isinstance(ldap.get("PrimaryOwner"), dict) else {}
    owner_email = source_email(owner.get("Email")) if settings.GOVERNANCE_FULL_INVENTORY else None
    primary_email = source_email(primary.get("Email")) if settings.GOVERNANCE_FULL_INVENTORY else None
    emails = {email.casefold(): email for email in (owner_email, primary_email) if email}
    
    # Extract DEX-relevant fields: device availability, patch compliance
    last_checkin_str = _strip_ivanti_padding(row.get("LastSeenDate"))
    last_checkin_datetime = _parse_ivanti_datetime(last_checkin_str)
    
    # Patch compliance percentage (0-100)
    patch_compliance_pct = None
    try:
        patch_pct_raw = row.get("PatchCompliancePercentage")
        if patch_pct_raw is not None and not isinstance(patch_pct_raw, bool):
            patch_pct_float = float(patch_pct_raw)
            if 0 <= patch_pct_float <= 100:
                patch_compliance_pct = patch_pct_float
    except (TypeError, ValueError):
        pass
    
    # Compliance status from Ivanti
    compliance_status = source_text(row.get("ComplianceStatus"), 128)
    
    # Map Ivanti compliance status to standardized compliance_state
    compliance_state = "unknown"
    if compliance_status:
        compliance_lower = compliance_status.lower()
        # Check non-compliant first (to avoid matching "compliant" in "noncompliant")
        if any(x in compliance_lower for x in ["noncompliant", "non-compliant", "fail", "bad", "critical"]):
            compliance_state = "noncompliant"
        elif any(x in compliance_lower for x in ["compliant", "pass", "healthy", "good"]):
            compliance_state = "compliant"
    
    # Determine device availability status
    availability_status, hours_since_checkin = _calculate_device_availability(last_checkin_datetime)
    
    # Calculate health_tier incorporating both availability and patch compliance
    health_tier = _calculate_ivanti_health_tier(last_checkin_datetime, patch_compliance_pct)
    
    result = {
        "external_id": identity.strip(),
        "name": hostname.strip().upper(),
        "ci_type": "Endpoint",
        "status": availability_status,  # "Up", "Warning", "Down", or "Unknown"
        "health_tier": health_tier,     # "High", "Medium", or "Low"
        "operating_system": version,
        "attributes": {
            "source_hostname": hostname.strip(),
            "ivanti_device_name": source_text(row.get("DeviceName"), 255),
            "ivanti_display_name": source_text(row.get("DisplayName"), 255),
            "ivanti_type": source_text(row.get("Type"), 128),
            "ivanti_system_type": source_text(system.get("Type"), 128),
            "ivanti_owner_email": owner_email,
            "ivanti_primary_owner_email": primary_email,
            "device_type": source_device_type(row.get("Type"), system.get("Type")),
            "user_email": next(iter(emails.values())) if len(emails) == 1 else None,
            "last_signed_in_user": (source_text(_strip_ivanti_padding(row.get("LoginName")), 256)
                                    if settings.GOVERNANCE_FULL_INVENTORY else None),
            # DEX metrics
            "last_checkin_datetime": last_checkin_datetime.isoformat() if last_checkin_datetime else None,
            "hours_since_checkin": round(hours_since_checkin, 2) if hours_since_checkin is not None else None,
            "patch_compliance_pct": patch_compliance_pct,
            "compliance_status": compliance_status,
            "compliance_state": compliance_state,
        },
    }
    
    return result


class IvantiSource:
    name = "IVANTI"
    snapshot_complete = False

    @staticmethod
    def _get(session, url, headers):
        for attempt in range(MAX_ATTEMPTS):
            response = None
            try:
                with session.get(url, headers=headers, timeout=(5, 25), verify=True,
                                 allow_redirects=False, stream=True,
                                 **proxy_request_options(url, settings)) as response:
                    if response.status_code != 200:
                        error = SourceUnavailableError(f"Ivanti returned HTTP {response.status_code}")
                        if response.status_code in RETRYABLE_STATUSES and attempt + 1 < MAX_ATTEMPTS:
                            _retry_delay(attempt, response)
                            continue
                        raise error
                    body = bytearray()
                    for chunk in response.iter_content(65536):
                        if len(body) + len(chunk) > 4 * 1024 * 1024:
                            raise SourceUnavailableError("Ivanti page exceeded size limit")
                        body.extend(chunk)
                    content_type = str(response.headers.get("Content-Type") or "").lower()
                    if url.endswith(TOKEN_PATH) and content_type.startswith("text/plain"):
                        token = body.decode("utf-8").strip()
                        result = {"access_token": token} if token else {}
                    else:
                        result = json.loads(body)
            except requests.RequestException:
                if attempt + 1 < MAX_ATTEMPTS:
                    _retry_delay(attempt, response)
                    continue
                raise SourceUnavailableError("Ivanti request or response invalid") from None
            except (ValueError, UnicodeError):
                raise SourceUnavailableError("Ivanti request or response invalid") from None
            if not isinstance(result, dict):
                raise SourceUnavailableError("Invalid Ivanti response shape")
            return result
        raise SourceUnavailableError("Ivanti request failed after bounded retries")

    def fetch(self):
        """Return validated device observations to SyncService without writing to the DB.

        Follow only same-tenant inventory continuations. A changing count on
        an otherwise valid terminal scan yields rows with snapshot_complete
        false: they may update known inventory but cannot retire absent IDs.
        Invalid identities, unsafe continuations or a stable-count mismatch
        fail extraction rather than returning a truncated fleet.
        """
        self.snapshot_complete = False
        self.snapshot_evidence = {"complete": False, "auth_refreshes": 0}
        host = (settings.IVANTI_HOST or "").lower()
        if not settings.IVANTI_ENABLED or not settings.SYNC_EXECUTION_ENABLED:
            raise SourceUnavailableError("Ivanti extraction disabled")
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.ivanticloud\.com", host):
            raise SourceUnavailableError("Expected registered Ivanti Cloud tenant hostname")
        credentials = {"X-ClientId": settings.IVANTI_CLIENT_ID, "X-TenantId": settings.IVANTI_TENANT_ID,
                       "X-ClientSecret": settings.IVANTI_CLIENT_SECRET}
        if not all(credentials.values()):
            raise SourceUnavailableError("Ivanti app registration is not configured")
        root = f"https://{host}"
        with requests.Session() as session:
            session.trust_env = bool(settings.SOURCE_PROXY_INHERIT and settings.SOURCE_PROXY_MODE == "inherit")
            for scheme, proxy in (("http", settings.SOURCE_HTTP_PROXY), ("https", settings.SOURCE_HTTPS_PROXY)):
                if proxy:
                    session.proxies[scheme] = proxy
            auth_refreshes = 0

            def authenticate():
                value = self._get(session, root + TOKEN_PATH, credentials).get("access_token")
                if not isinstance(value, str) or not value or any(char.isspace() for char in value):
                    raise SourceUnavailableError("Ivanti authentication returned no usable token")
                return value

            def page_request(url):
                """On a page-level 401, renew within the scan budget and replay that page, not the scan."""
                nonlocal token, auth_refreshes
                while True:
                    try:
                        return self._get(session, url, {"Authorization": f"Bearer {token}"})
                    except SourceUnavailableError as exc:
                        if str(exc) != "Ivanti returned HTTP 401" or auth_refreshes >= MAX_AUTH_REFRESHES:
                            raise
                        token = authenticate()
                        auth_refreshes += 1
                        self.snapshot_evidence["auth_refreshes"] = auth_refreshes

            logger.info("Ivanti scan started: pages=0 rows=0")
            token = authenticate()
            items, identities, seen = [], set(), set()
            url, expected = root + PATH + "?" + urlencode({"$select": SELECT_FIELDS}), None
            count_changed = False
            initial_total = None
            pages = 0
            last_progress = time.monotonic()
            for _ in range(10000):
                page = page_request(url)
                batch = page.get("value")
                page_count = page.get("@odata.count", expected)
                if type(page_count) is not int or not 0 < page_count <= 100000 or not isinstance(batch, list):
                    raise SourceUnavailableError("Invalid Ivanti snapshot count")
                if expected is not None and page_count != expected:
                    count_changed = True
                if initial_total is None:
                    initial_total = page_count
                expected = page_count
                pages += 1
                if len(items) + len(batch) > 100000:
                    raise SourceUnavailableError("Ivanti inventory exceeds safety limit")
                if batch:
                    normalized = validated_snapshot(batch, _normalize)
                    for item in normalized:
                        if item["external_id"] in identities:
                            raise SourceUnavailableError("Duplicate source identifier")
                        identities.add(item["external_id"])
                    items.extend(normalized)
                    del normalized
                link = page.get("@odata.nextLink")
                now = time.monotonic()
                if link is None:
                    break
                if not batch or not isinstance(link, str) or len(link) > 8192 or link in seen:
                    raise SourceUnavailableError("Invalid Ivanti continuation")
                parts = urlsplit(link)
                query = parse_qsl(parts.query, keep_blank_values=True)
                params = dict(query)
                if (parts.scheme != "https" or parts.netloc.lower() not in (host, host + ":443")
                        or parts.path != PATH or parts.fragment or len(query) != 2 or len(params) != 2
                        or set(params) != {"$select", "$scrollID"}
                        or params["$select"] != SELECT_FIELDS or not params["$scrollID"]):
                    raise SourceUnavailableError("Invalid Ivanti continuation destination")
                seen.add(link)
                url = link
                if pages == 1 or now - last_progress >= PROGRESS_INTERVAL_SECONDS:
                    logger.info("Ivanti scan progress: pages=%d rows=%d", pages, len(items))
                    last_progress = now
                del page, batch
            else:
                raise SourceUnavailableError("Ivanti pagination limit exceeded")
        if len(items) != expected and not count_changed:
            raise SourceUnavailableError("Incomplete Ivanti inventory")
        if not items:
            raise SourceUnavailableError("Empty or invalid source snapshot")
        # Health is time-sensitive: evaluate it after the scan as before, not
        # at the potentially much earlier time each source page was received.
        for item in items:
            attributes = item["attributes"]
            checkin = _parse_ivanti_datetime(attributes["last_checkin_datetime"])
            status, hours = _calculate_device_availability(checkin)
            item["status"] = status
            item["health_tier"] = _calculate_ivanti_health_tier(checkin, attributes["patch_compliance_pct"])
            attributes["hours_since_checkin"] = round(hours, 2) if hours is not None else None
        self.snapshot_complete = not count_changed
        self.fetched_count = len(items)
        self.snapshot_evidence = {
            "complete": self.snapshot_complete,
            "pages": pages,
            "initial_total": initial_total,
            "final_total": expected,
            "observed_rows": len(items),
            "total_changes": 1 if count_changed else 0,
            "auth_refreshes": auth_refreshes,
            "terminal_page": True,
        }
        logger.info("Ivanti scan finished: pages=%d rows=%d", pages, len(items))
        return items
