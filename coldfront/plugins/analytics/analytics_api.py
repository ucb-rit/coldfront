"""Client for the analytics API, which serves aggregates of Slurm
accounting data. The portal decides who may see what; the API only answers
for the scope it is given (e.g. one project)."""

import logging
from urllib.parse import urlencode

from django.conf import settings
from django.core.cache import cache
import requests

logger = logging.getLogger(__name__)

# The API's data changes daily; an hour keeps pages fast without going stale.
TTL_SECONDS = 60 * 60
TIMEOUT_SECONDS = 30

# Bump when the API's responses change shape, so cached old ones aren't used.
CACHE_VERSION = 2


class ApiUnavailable(Exception):
    """The analytics API could not be reached or returned an error."""


def get(path, **params):
    """Return the JSON body of GET <api>/<path>, cached for TTL_SECONDS.

    Raises ApiUnavailable if the API can't be reached or answers with an
    error.
    """
    key = f"analytics:api:v{CACHE_VERSION}:{path}?{urlencode(sorted(params.items()))}"
    cached = cache.get(key)
    if cached is not None:
        return cached
    url = settings.ANALYTICS_API_URL.rstrip("/") + path
    headers = {"Authorization": f"Bearer {settings.ANALYTICS_API_KEY}"}
    try:
        response = requests.get(
            url, params=params, headers=headers, timeout=TIMEOUT_SECONDS
        )
        response.raise_for_status()
        body = response.json()
    except (requests.RequestException, ValueError) as e:
        logger.warning("Analytics API request failed: %s: %s", url, e)
        raise ApiUnavailable(str(e)) from e
    cache.set(key, body, TTL_SECONDS)
    return body
