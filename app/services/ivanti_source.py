"""Read-only Ivanti Neurons People and Device Inventory source."""

import json
import re
from urllib.parse import parse_qsl, urlsplit

import requests

from app.core.config import settings
from app.services.telemetry_sources import SourceUnavailableError, validated_snapshot
from src.sync.source_transport import proxy_request_options

PATH = "/api/apigatewaydataservices/v1/devices"
TOKEN_PATH = "/api/apigatewaydataservices/v1/token"


def _normalize(row):
    identity, hostname = row.get("DiscoveryId"), row.get("DeviceName")
    if not isinstance(identity, str) or not 0 < len(identity.strip()) <= 128:
        raise SourceUnavailableError("Invalid Ivanti discovery ID")
    if not isinstance(hostname, str) or not 0 < len(hostname.strip().upper()) <= 255:
        raise SourceUnavailableError("Invalid Ivanti device name")
    os_info = row.get("OS")
    version = os_info.get("Version") if isinstance(os_info, dict) else None
    if version is not None and (not isinstance(version, str) or len(version) > 128):
        raise SourceUnavailableError("Invalid Ivanti OS version")
    return {"external_id": identity.strip(), "name": hostname.strip().upper(),
            "ci_type": "Endpoint", "status": "Unknown", "health_tier": "Unknown",
            "operating_system": version, "attributes": {"source_hostname": hostname.strip()}}


class IvantiSource:
    name = "IVANTI"
    snapshot_complete = False

    @staticmethod
    def _get(session, url, headers):
        try:
            with session.get(url, headers=headers, timeout=(5, 25), verify=True,
                             allow_redirects=False, stream=True,
                             **proxy_request_options(url, settings)) as response:
                if response.status_code != 200:
                    raise SourceUnavailableError(f"Ivanti returned HTTP {response.status_code}")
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
        except (requests.RequestException, ValueError, UnicodeError):
            raise SourceUnavailableError("Ivanti request or response invalid") from None
        if not isinstance(result, dict):
            raise SourceUnavailableError("Invalid Ivanti response shape")
        return result

    def fetch(self):
        self.snapshot_complete = False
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
            token = self._get(session, root + TOKEN_PATH, credentials).get("access_token")
            if not isinstance(token, str) or not token or any(char.isspace() for char in token):
                raise SourceUnavailableError("Ivanti authentication returned no usable token")
            rows, seen = [], set()
            url, expected = root + PATH, None
            for _ in range(10000):
                page = self._get(session, url, {"Authorization": f"Bearer {token}"})
                batch = page.get("value")
                if expected is None:
                    expected = page.get("@odata.count")
                if (type(expected) is not int or not 0 < expected <= 100000 or
                        page.get("@odata.count", expected) != expected or not isinstance(batch, list) or
                        len(rows) + len(batch) > expected):
                    raise SourceUnavailableError("Invalid Ivanti snapshot count")
                rows.extend(batch)
                link = page.get("@odata.nextLink")
                if link is None:
                    break
                if not batch or not isinstance(link, str) or len(link) > 8192 or link in seen:
                    raise SourceUnavailableError("Invalid Ivanti continuation")
                parts = urlsplit(link)
                query = parse_qsl(parts.query, keep_blank_values=True)
                if (parts.scheme != "https" or parts.netloc.lower() not in (host, host + ":443")
                        or parts.path != PATH or parts.fragment or len(query) != 1
                        or query[0][0] != "$scrollID" or not query[0][1]):
                    raise SourceUnavailableError("Invalid Ivanti continuation destination")
                seen.add(link)
                url = link
            else:
                raise SourceUnavailableError("Ivanti pagination limit exceeded")
        if len(rows) != expected:
            raise SourceUnavailableError("Incomplete Ivanti inventory")
        items = validated_snapshot(rows, _normalize)
        self.snapshot_complete = True
        return items
