"""Bounded JSON transport for vendor inventory adapters."""
import json
import time

import requests

from app.core.config import settings
from app.services.telemetry_sources import SourceUnavailableError
from src.sync.source_transport import proxy_request_options

RETRYABLE_STATUSES = {429, 500, 502, 503, 504}
MAX_ATTEMPTS = 3


def inventory_session():
    session = requests.Session()
    session.trust_env = bool(settings.SOURCE_PROXY_INHERIT and settings.SOURCE_PROXY_MODE == "inherit")
    for scheme, proxy in (("http", settings.SOURCE_HTTP_PROXY), ("https", settings.SOURCE_HTTPS_PROXY)):
        if proxy:
            session.proxies[scheme] = proxy
    return session


def _retry_delay(attempt, response=None):
    if response is not None:
        retry_after = response.headers.get("Retry-After", "")
        try:
            delay = float(retry_after)
        except ValueError:
            delay = 0
        if delay > 0:
            time.sleep(min(delay, 10))
            return
    time.sleep(min(2 ** attempt, 4))


def request_json(session, method, url, **kwargs):
    last_error = None
    for attempt in range(MAX_ATTEMPTS):
        response = None
        try:
            with session.request(method, url, timeout=(5, 25), allow_redirects=False, verify=True,
                                 stream=True, **kwargs, **proxy_request_options(url, settings)) as res:
                response = res
                if res.status_code not in (200, 201):
                    error = SourceUnavailableError(f"Inventory provider returned HTTP {res.status_code}")
                    if res.status_code in RETRYABLE_STATUSES and attempt + 1 < MAX_ATTEMPTS:
                        _retry_delay(attempt, res)
                        continue
                    raise error
                buf = bytearray()
                for chunk in res.iter_content(65536):
                    if len(buf) + len(chunk) > 8 * 1024 * 1024:
                        raise SourceUnavailableError("Inventory response exceeds page limit")
                    buf.extend(chunk)
                return json.loads(buf)
        except requests.RequestException:
            last_error = SourceUnavailableError("Invalid inventory response or request failure")
            if attempt + 1 < MAX_ATTEMPTS:
                _retry_delay(attempt, response)
                continue
        except (UnicodeError, ValueError):
            raise SourceUnavailableError("Invalid inventory response or request failure") from None
    if last_error:
        raise last_error from None
    raise SourceUnavailableError("Inventory request failed after bounded retries")
