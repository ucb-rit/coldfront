"""Queue wait time results: the query, its cache key and lifetime, shared by
the wait time views and the refresh task."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

from django.db import connection, transaction

from coldfront.plugins.analytics.filters import (
    cluster_tag,
    cpu_partition_clause,
    cpu_qos_clause,
    gpu_partition_clause,
    gpu_qos_clause,
)

MIN_JOBS = 20  # minimum jobs per partition/QoS bucket to appear
DAYS = (30, 90, 180, 365)

# The refresh task runs hourly; results outlive one missed run.
TTL_SECONDS = 2 * 60 * 60

# Statement timeouts. A page view computing a missing result gives up quickly;
# the refresh task, which runs one query at a time, can take longer.
VIEW_TIMEOUT_MS = 20_000
REFRESH_TIMEOUT_MS = 120_000


@dataclass(frozen=True)
class _Kind:
    partition_clause: Callable[[], tuple[str, list]]
    qos_clause: Callable[[], tuple[str, list]]


KINDS = {
    "cpu": _Kind(cpu_partition_clause, cpu_qos_clause),
    "gpu": _Kind(gpu_partition_clause, gpu_qos_clause),
}

# {partition_clause} and {qos_clause} are filled in with str.format; the SQL
# has no other braces.
_SQL = """
SELECT
    partition,
    qos,
    COUNT(*) AS jobs,
    ROUND(
        percentile_cont(0.5)
            WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (startdate - submitdate)) / 60.0)
        ::numeric, 1
    ) AS p50_wait_min,
    ROUND(
        percentile_cont(0.9)
            WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (startdate - submitdate)) / 60.0)
        ::numeric, 1
    ) AS p90_wait_min
FROM statistics_job
WHERE
    startdate  >= NOW() - INTERVAL %s
    AND submitdate IS NOT NULL
    AND startdate  IS NOT NULL
    AND startdate  > submitdate
    {partition_clause}
    {qos_clause}
GROUP BY partition, qos
HAVING COUNT(*) >= %s
ORDER BY partition, p50_wait_min DESC;
"""


def format_minutes(minutes):
    """Format a float number of minutes as a human-readable duration string."""
    if minutes is None:
        return "N/A"
    minutes = float(minutes)
    if minutes < 1:
        secs = round(minutes * 60)
        return f"{secs}s" if secs > 0 else "~0s"
    m = round(minutes)
    if m < 60:
        return f"{m}m"
    h, rem = divmod(m, 60)
    if h < 24:
        return f"{h}h {rem}m" if rem else f"{h}h"
    d, rh = divmod(h, 24)
    parts = [f"{d}d"]
    if rh:
        parts.append(f"{rh}h")
    if rem:
        parts.append(f"{rem}m")
    return " ".join(parts)


def cache_key(kind, days, show_all_qos):
    """Return the cache key for one kind ("cpu" or "gpu"), window and QoS
    setting."""
    all_tag = "all" if show_all_qos else "filtered"
    # v2: GPU partitions excluded from the CPU page.
    return f"analytics:wait_times:v2:{kind}:{days}:{all_tag}:{cluster_tag()}"


def compute(kind, days, show_all_qos, timeout_ms):
    """Run the wait time query for one kind ("cpu" or "gpu"), window and QoS
    setting, and return the payload the template renders.

    Raises KeyError for an unknown kind, and OperationalError on database
    errors, including the statement timeout.
    """
    spec = KINDS[kind]
    partition_clause, partition_params = spec.partition_clause()
    qos_clause, qos_params = ("", []) if show_all_qos else spec.qos_clause()
    sql = _SQL.format(partition_clause=partition_clause, qos_clause=qos_clause)
    params = [f"{days} days", *partition_params, *qos_params, MIN_JOBS]

    # SET LOCAL scopes the timeout to this transaction.
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(f"SET LOCAL statement_timeout = {timeout_ms:d}")
        cursor.execute(sql, params)
        db_rows = cursor.fetchall()

    rows = [
        {
            "partition": partition or "",
            "qos": qos or "",
            "jobs": int(jobs),
            "p50_wait_min": float(p50) if p50 is not None else 0.0,
            "p90_wait_min": float(p90) if p90 is not None else 0.0,
            "p50_display": format_minutes(p50),
            "p90_display": format_minutes(p90),
        }
        for partition, qos, jobs, p50, p90 in db_rows
    ]
    return {
        "rows": rows,
        "generated_at": datetime.now(tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    }
