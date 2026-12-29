"""Shared HTTP plumbing for the third-party APIs."""

import logging
import time

import requests

logger = logging.getLogger(__name__)
_RETRY_DELAYS = (0.5, 1.5)  # seconds

# One session, so that parallel calls reuse connections instead of repeating TLS handshakes.
_session = requests.Session()
_session.headers["User-Agent"] = "truck-weather-router/1.0"
_session.mount("https://", requests.adapters.HTTPAdapter(pool_maxsize=16))


class UpstreamError(Exception):
    """A third-party API failed. The message is safe to show to the user."""


def fetch_json(service: str, method: str, url: str, *, timeout: float = 25, **kwargs):
    """Return parsed JSON. A 4xx other than 429 returns None: "no answer for this input"."""
    for delay in (*_RETRY_DELAYS, None):
        try:
            response = _session.request(method, url, timeout=timeout, **kwargs)
        except requests.RequestException as error:
            logger.warning("%s request failed: %s", service, error)
        else:
            if response.ok:
                return response.json()
            logger.warning("%s returned %s: %.120r", service, response.status_code, response.text)
            if response.status_code == 429:
                raise UpstreamError(f"The {service} service is busy. Try again in a minute.")
            if response.status_code < 500:
                return None
        if delay:
            time.sleep(delay)
    raise UpstreamError(f"The {service} service is not responding. Try again in a moment.")
