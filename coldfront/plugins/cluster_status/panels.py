"""Shape filtered query results into what each panel on the page shows.

Series are grouped by their ``__name__`` label (the queries select several
metrics at once with ``{__name__=~"..."}``). Trends become lists of
[milliseconds, value] pairs, the form ECharts' time axis takes.
"""


def _metric(series, prefix):
    """Return the metric name with ``prefix`` removed, e.g.
    slurm_partition_cpus_idle -> "idle" for prefix "slurm_partition_cpus_"."""
    return series.labels.get("__name__", "").removeprefix(prefix)


def _trend(series):
    return [[int(ts * 1000), value] for ts, value in series.values]


def _percent(part, whole):
    if part is None or not whole:
        return None
    return round(100 * part / whole, 1)


def _usable(allocated, idle):
    """Allocated plus idle: capacity that isn't down or drained. Percentages
    use this rather than the total, matching the Slurm Overview dashboard."""
    if allocated is None or idle is None:
        return None
    return allocated + idle


def partition_rows(results):
    """One row per partition: CPU capacity, job counts and the 24h pending
    trend, sorted by partition name."""
    rows = {}

    def row(name):
        return rows.setdefault(
            name,
            {
                "name": name,
                "cpus_total": None,
                "cpus_idle": None,
                "cpus_allocated": None,
                "cpus_other": None,
                "jobs_pending": None,
                "pending_trend": [],
            },
        )

    for series in results["partition_cpus"].series:
        name = series.labels.get("partition")
        if name:
            row(name)["cpus_" + _metric(series, "slurm_partition_cpus_")] = series.value
    for series in results["partition_jobs"].series:
        name = series.labels.get("partition")
        if name:
            row(name)["jobs_" + _metric(series, "slurm_partition_jobs_")] = series.value
    for series in results["partition_jobs_pending_trend"].series:
        name = series.labels.get("partition")
        if name:
            row(name)["pending_trend"] = _trend(series)

    for item in rows.values():
        item["cpus_usable"] = _usable(item["cpus_allocated"], item["cpus_idle"])
        item["cpus_allocated_percent"] = _percent(
            item["cpus_allocated"], item["cpus_usable"]
        )
    return [rows[name] for name in sorted(rows)]


def gpu_summary(results):
    """Cluster-wide GPU counts and the 24h allocated/idle trend, or None
    when there are no GPU series."""
    counts = {
        _metric(series, "slurm_gpus_"): series.value
        for series in results["gpus"].series
    }
    if not counts:
        return None
    trend = {
        _metric(series, "slurm_gpus_"): _trend(series)
        for series in results["gpus_trend"].series
    }
    return {
        "idle": counts.get("idle"),
        "alloc": counts.get("alloc"),
        "other": counts.get("other"),
        "total": counts.get("total"),
        "alloc_percent": _percent(
            counts.get("alloc"), _usable(counts.get("alloc"), counts.get("idle"))
        ),
        "trend": {"alloc": trend.get("alloc", []), "idle": trend.get("idle", [])},
    }


# Probed services, in display order: (blackbox job, label).
_SERVICES = (
    ("blackbox_login", "Login nodes"),
    ("blackbox_dtn", "Data transfer node"),
    ("blackbox_ood", "Open OnDemand"),
)


def service_rows(results):
    """Up/down per probed service. Login nodes are counted together rather
    than named: users reach them round-robin and shouldn't pick one."""
    counts = {job: [0, 0] for job, _ in _SERVICES}
    for series in results["reachability"].series:
        job = series.labels.get("job")
        if job in counts and series.value is not None:
            counts[job][1] += 1
            counts[job][0] += series.value == 1
    rows = []
    for job, label in _SERVICES:
        up, total = counts[job]
        if not total:
            state = "unknown"
        elif up == total:
            state = "up"
        elif up:
            state = "degraded"
        else:
            state = "down"
        rows.append({"name": label, "state": state, "up": up, "total": total})
    return rows


def services_overall(rows):
    """The worst state across services: down, then degraded, then unknown,
    otherwise up."""
    states = {row["state"] for row in rows}
    for state in ("down", "degraded", "unknown"):
        if state in states:
            return state
    return "up"


# Scratch thresholds, matching the cluster's Lustre alert rules.
SCRATCH_WARNING_PERCENT = 93
SCRATCH_CRITICAL_PERCENT = 96


def _level(percent):
    if percent is None:
        return None
    if percent > SCRATCH_CRITICAL_PERCENT:
        return "critical"
    if percent > SCRATCH_WARNING_PERCENT:
        return "warning"
    return "ok"


def _targets(series):
    """Count the storage targets over the warning threshold, and find the
    fullest one's level."""
    percents = [item.value for item in series if item.value is not None]
    over = [percent for percent in percents if percent > SCRATCH_WARNING_PERCENT]
    return {
        "total": len(percents),
        "over": len(over),
        "level": _level(max(over)) if over else None,
    }


def scratch_summary(results):
    """Scratch space and file-count use as percentages, each with a level
    ("ok", "warning", "critical"); how many individual targets are over the
    warning threshold; and the space trend. None when there are no Lustre
    series."""
    space = {
        _metric(series, "lustre_"): series.value
        for series in results["scratch_space"].series
    }
    files = {
        _metric(series, "lustre_inodes_"): series.value
        for series in results["scratch_files"].series
    }
    if not space and not files:
        return None

    def used_percent(free, whole):
        if free is None or not whole:
            return None
        return round(100 * (1 - free / whole), 1)

    space_percent = used_percent(
        space.get("available_kilobytes"), space.get("capacity_kilobytes")
    )
    files_percent = used_percent(files.get("free"), files.get("maximum"))
    trend = results["scratch_space_trend"].series
    return {
        "space_percent": space_percent,
        "space_level": _level(space_percent),
        "space_targets": _targets(results["scratch_space_targets"].series),
        "files_percent": files_percent,
        "files_level": _level(files_percent),
        "files_targets": _targets(results["scratch_files_targets"].series),
        "trend": _trend(trend[0]) if trend else [],
    }


# Node states that can't run jobs.
_UNAVAILABLE_NODE_STATES = ("down", "drain", "fail", "err", "maint")


def node_summary(results):
    """Cluster-wide node counts: total, and how many are down, draining,
    failed or in maintenance. None when there are no node series."""
    counts = {
        _metric(series, "slurm_nodes_"): series.value or 0
        for series in results["nodes"].series
    }
    if not counts:
        return None
    total = sum(counts.values())
    unavailable = sum(counts.get(state, 0) for state in _UNAVAILABLE_NODE_STATES)
    return {"total": total, "unavailable": unavailable}


# The exporter emits per-user series only when they are non-zero, so with
# fresh data a missing series means zero.
_MY_LOAD_METRICS = ("jobs_running", "jobs_pending", "cpus_running", "cpus_pending")


def my_load(results):
    """The viewer's running and pending jobs and CPUs."""
    values = dict.fromkeys(_MY_LOAD_METRICS, 0)
    for series in results["my_load"].series:
        name = _metric(series, "slurm_user_")
        if name in values and series.value is not None:
            values[name] = series.value
    return values


def project_rows(results, accounts):
    """One row per project the viewer is an active member of, including
    projects with no current load, sorted by name."""
    rows = {
        account: {
            "name": account,
            "jobs_running": 0,
            "jobs_pending": 0,
            "cpus_running": 0,
            "cpus_pending": 0,
        }
        for account in accounts
    }
    for series in results["my_projects"].series:
        row = rows.get(series.labels.get("account"))
        if row is not None and series.value is not None:
            row[_metric(series, "slurm_account_")] = series.value
    return [rows[name] for name in sorted(rows)]
