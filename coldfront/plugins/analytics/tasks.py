"""Background tasks for the analytics plugin."""

import logging
import time

from django.core.cache import cache
from django.db import OperationalError

from coldfront.plugins.analytics import wait_times

logger = logging.getLogger(__name__)


def refresh_wait_times_cache(ttl_seconds):
    """Recompute every queue wait time kind, window and QoS setting, and
    cache each result for ttl_seconds.

    A failing query is logged and skipped; its previous result stays cached
    until it expires.
    """
    refreshed = 0
    for kind in wait_times.KINDS:
        for days in wait_times.DAYS:
            for show_all_qos in (False, True):
                started = time.monotonic()
                try:
                    payload = wait_times.compute(
                        kind,
                        days,
                        show_all_qos,
                        timeout_ms=wait_times.REFRESH_TIMEOUT_MS,
                    )
                except OperationalError:
                    logger.exception(
                        "analytics: refreshing %s wait times (%sd, all QoS=%s) failed",
                        kind,
                        days,
                        show_all_qos,
                    )
                    continue
                cache.set(
                    wait_times.cache_key(kind, days, show_all_qos),
                    payload,
                    ttl_seconds,
                )
                refreshed += 1
                logger.info(
                    "analytics: refreshed %s wait times (%sd, all QoS=%s) in %.1fs",
                    kind,
                    days,
                    show_all_qos,
                    time.monotonic() - started,
                )
    return refreshed
