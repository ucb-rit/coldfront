"""Deployment-specific SQL filters for the analytics queries."""

from django.core.exceptions import ImproperlyConfigured
from flags.state import flag_enabled

# GPU partition lists — hard-coded per deployment tier rather than a setting,
# since this plugin is a short-lived bridge to the analytics lakehouse.
BRC_GPU_PARTITIONS = ("savio3_gpu", "savio4_gpu")
LRC_GPU_PARTITIONS = ("es0", "es1", "es2")

_MISCONFIGURED = (
    "Analytics plugin requires either BRC_ONLY or LRC_ONLY flag to be enabled."
)


def cluster_tag():
    """Short identifier for cache key scoping."""
    if flag_enabled("BRC_ONLY"):
        return "brc"
    if flag_enabled("LRC_ONLY"):
        return "lrc"
    raise ImproperlyConfigured(_MISCONFIGURED)


def deployment_partition_clause(alias=""):
    """Return (sql_fragment, params) matching the deployment's partition prefix."""
    col = f"{alias}.partition" if alias else "partition"
    if flag_enabled("BRC_ONLY"):
        return f"AND {col} LIKE %s", ["savio%"]
    if flag_enabled("LRC_ONLY"):
        return f"AND {col} LIKE %s", ["lr%"]
    raise ImproperlyConfigured(_MISCONFIGURED)


def cpu_partition_clause():
    """Return (sql_fragment, params) to filter to the deployment's CPU partitions."""
    sql, params = deployment_partition_clause()
    if flag_enabled("BRC_ONLY"):
        # BRC's prefix also matches its GPU partitions.
        placeholders = ", ".join(["%s"] * len(BRC_GPU_PARTITIONS))
        return (
            f"{sql} AND partition NOT IN ({placeholders})",
            [*params, *BRC_GPU_PARTITIONS],
        )
    return sql, params


def gpu_partition_clause():
    """Return (sql_fragment, params) to filter to the deployment's GPU partitions."""
    if flag_enabled("BRC_ONLY"):
        placeholders = ", ".join(["%s"] * len(BRC_GPU_PARTITIONS))
        return f"AND partition IN ({placeholders})", list(BRC_GPU_PARTITIONS)
    if flag_enabled("LRC_ONLY"):
        placeholders = ", ".join(["%s"] * len(LRC_GPU_PARTITIONS))
        return f"AND partition IN ({placeholders})", list(LRC_GPU_PARTITIONS)
    raise ImproperlyConfigured(_MISCONFIGURED)


def cpu_qos_clause():
    """Return (sql_fragment, params) to filter QoS to the deployment's CPU prefix.

    Mirrors the partition filter so condo QoSes running on cluster partitions
    are excluded from the CPU wait-time view by default.
    """
    if flag_enabled("BRC_ONLY"):
        return "AND qos LIKE %s", ["savio%"]
    if flag_enabled("LRC_ONLY"):
        return "AND qos LIKE %s", ["lr%"]
    raise ImproperlyConfigured(_MISCONFIGURED)


def gpu_qos_clause():
    """Return (sql_fragment, params) to filter QoS to the deployment's GPU-native prefix.

    BRC GPU QoSes start with 'savio'; LRC GPU QoSes start with 'es'.
    Condo QoSes (condo_*) are excluded by default; omit to show all.
    """
    if flag_enabled("BRC_ONLY"):
        return "AND qos LIKE %s", ["savio%"]
    if flag_enabled("LRC_ONLY"):
        return "AND qos LIKE %s", ["es%"]
    raise ImproperlyConfigured(_MISCONFIGURED)
