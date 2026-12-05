"""Bounded JSON transport for vendor inventory adapters."""
import json

import requests

from app.core.config import settings
from app.services.telemetry_sources import SourceUnavailableError
from src.sync.source_transport import proxy_request_options


def inventory_session():
    session = requests.Session()
    session.trust_env = bool(settings.SOURCE_PROXY_INHERIT and settings.SOURCE_PROXY_MODE == "inherit")
    for scheme, proxy in (("http", settings.SOURCE_HTTP_PROXY), ("https", settings.SOURCE_HTTPS_PROXY)):
        if proxy:
            session.proxies[scheme] = proxy
    return session


def request_json(session, method, url, **kwargs):
    try:
        with session.request(method, url, timeout=(5, 25), allow_redirects=False, verify=True,
                             stream=True, **kwargs, **proxy_request_options(url, settings)) as res:
            if res.status_code not in (200, 201):
                raise SourceUnavailableError(f"Inventory provider returned HTTP {res.status_code}")
            buf = bytearray()
            for chunk in res.iter_content(65536):
                if len(buf) + len(chunk) > 8 * 1024 * 1024:
                    raise SourceUnavailableError("Inventory response exceeds page limit")
                buf.extend(chunk)
            return json.loads(buf)
    except (requests.RequestException, UnicodeError, ValueError):
        raise SourceUnavailableError("Invalid inventory response or request failure") from None
