"""Synthetic Slurm exporter series for local development.

Generates the series the leaf Prometheus would send with remote_write, in
Prometheus text exposition format with millisecond timestamps, for
VictoriaMetrics' /api/v1/import/prometheus endpoint. Values follow a daily
cycle with per-entity noise, and are deterministic for a given entity name
and timestamp so that re-seeding gives the same picture.

Used only by the seed_cluster_status_dev_data management command.
"""

import math
import random
import zlib

# Every metric name the dev data emits. These are all published by the
# deployed Slurm exporter (a 2022 build). Newer exporter versions publish
# more, e.g. slurm_user_mem_running and slurm_partition_jobs_running, which
# the page must not rely on until the deployed exporter is upgraded.
DEPLOYED_METRICS = frozenset(
    [
        "slurm_partition_cpus_total",
        "slurm_partition_cpus_allocated",
        "slurm_partition_cpus_idle",
        "slurm_partition_cpus_other",
        "slurm_partition_jobs_pending",
        "slurm_nodes_alloc",
        "slurm_nodes_comp",
        "slurm_nodes_down",
        "slurm_nodes_drain",
        "slurm_nodes_err",
        "slurm_nodes_fail",
        "slurm_nodes_idle",
        "slurm_nodes_maint",
        "slurm_nodes_mix",
        "slurm_nodes_resv",
        "slurm_gpus_total",
        "slurm_gpus_alloc",
        "slurm_gpus_idle",
        "slurm_gpus_other",
        "slurm_gpus_utilization",
        "slurm_user_jobs_running",
        "slurm_user_jobs_pending",
        "slurm_user_cpus_running",
        "slurm_user_cpus_pending",
        "slurm_account_jobs_running",
        "slurm_account_jobs_pending",
        "slurm_account_cpus_running",
        "slurm_account_cpus_pending",
        # Blackbox exporter and Lustre exporter.
        "probe_success",
        "lustre_available_kilobytes",
        "lustre_capacity_kilobytes",
        "lustre_inodes_free",
        "lustre_inodes_maximum",
    ]
)

# Labels the leaf adds: job and instance from the scrape, cluster from
# external_labels.
BASE_LABELS = {"job": "slurm", "instance": "slurm-exporter:8080", "cluster": "dev"}

# Generic names: this is dev data and must not imply a real cluster's layout.
PARTITIONS = {
    # name: (total CPUs, base utilization)
    "cpu-standard": (4800, 0.82),
    "cpu-bigmem": (960, 0.65),
    "cpu-htc": (1920, 0.74),
    "gpu-a40": (512, 0.88),
    "gpu-h100": (384, 0.93),
}
GPU_TOTAL = 240
GPU_DOWN = 12

# Users and accounts that exist only in the synthetic data, so that the
# viewer filtering has something to exclude.
OTHER_USERS = ("seed_other_user_1", "seed_other_user_2", "seed_other_user_3")
OTHER_ACCOUNTS = ("seed_other_account_1", "seed_other_account_2")


def _rng(*parts):
    return random.Random(zlib.crc32("|".join(str(p) for p in parts).encode()))


def _daily(ts, phase=0.0):
    """A daily cycle in [-1, 1], peaking mid-afternoon (UTC-8)."""
    return math.sin(2 * math.pi * ((ts / 86400.0) - 0.125 + phase))


def _line(name, labels, value, ts):
    merged = {**BASE_LABELS, **labels}
    label_text = ",".join(f'{key}="{val}"' for key, val in sorted(merged.items()))
    text = str(value) if isinstance(value, int) else repr(float(value))
    return f"{name}{{{label_text}}} {text} {int(ts * 1000)}"


def partition_lines(ts):
    lines = []
    for name, (total, base) in PARTITIONS.items():
        noise = _rng(name, int(ts // 300)).uniform(-0.03, 0.03)
        utilization = min(max(base + 0.08 * _daily(ts) + noise, 0.2), 0.99)
        other = round(total * 0.02)
        allocated = round(total * utilization)
        idle = max(total - allocated - other, 0)
        pending = max(round((utilization - 0.7) * 900 + 40 * noise * 10), 0)
        for metric, value in (
            ("slurm_partition_cpus_total", total),
            ("slurm_partition_cpus_allocated", allocated),
            ("slurm_partition_cpus_idle", idle),
            ("slurm_partition_cpus_other", other),
            ("slurm_partition_jobs_pending", pending),
        ):
            lines.append(_line(metric, {"partition": name}, value, ts))
    return lines


# Node states and their share of NODE_TOTAL; mix and alloc split the rest.
NODE_TOTAL = 640
NODE_FIXED = {"down": 6, "drain": 11, "fail": 0, "err": 0, "maint": 0, "resv": 8}


def node_lines(ts):
    noise = _rng("nodes", int(ts // 300)).uniform(-0.03, 0.03)
    busy = min(max(0.82 + 0.08 * _daily(ts) + noise, 0.2), 0.99)
    usable = NODE_TOTAL - sum(NODE_FIXED.values())
    in_use = round(usable * busy)
    mix = round(in_use * 0.4)
    counts = {
        **NODE_FIXED,
        "alloc": in_use - mix,
        "mix": mix,
        "idle": usable - in_use,
        "comp": 0,
    }
    return [_line(f"slurm_nodes_{state}", {}, n, ts) for state, n in counts.items()]


# Blackbox probes: (job, instance). The portal and cert service probes are
# included so that tests can check the page leaves them out.
PROBES = (
    ("blackbox_login", "login1.example.org:22"),
    ("blackbox_login", "login2.example.org:22"),
    ("blackbox_login", "login3.example.org:22"),
    ("blackbox_login", "login4.example.org:22"),
    ("blackbox_dtn", "dtn.example.org:22"),
    ("blackbox_ood", "https://ood.example.org"),
    ("blackbox_user_portal", "https://portal.example.org"),
    ("blackbox_cert_service", "https://cert.example.org/v1/cert"),
)


def probe_lines(ts):
    """Every probe succeeds, except that now and then one login node fails
    for a 15-minute stretch, so the page shows a degraded state."""
    tick = _rng("probes", int(ts // 900))
    down = tick.choice(PROBES[:4])[1] if tick.random() < 0.2 else None
    return [
        _line(
            "probe_success",
            {"job": job, "instance": instance},
            0 if instance == down else 1,
            ts,
        )
        for job, instance in PROBES
    ]


# Scratch: OST capacity in KB (8 x 250 TB) and MDT inode limits.
OST_COUNT = 8
OST_CAPACITY_KB = 250 * 1024**3
MDT_COUNT = 2
MDT_INODES = 4_000_000_000


def lustre_lines(ts):
    lines = []
    for i in range(OST_COUNT):
        target = f"scratch-OST{i:04x}"
        noise = _rng(target, int(ts // 900)).uniform(-0.01, 0.01)
        used = 0.86 + 0.01 * _daily(ts, 0.3) + noise + 0.005 * (i % 3)
        if i == 5:
            used = 0.955 + noise / 2  # one nearly full target
        labels = {"component": "ost", "target": target}
        lines.append(_line("lustre_capacity_kilobytes", labels, OST_CAPACITY_KB, ts))
        lines.append(
            _line(
                "lustre_available_kilobytes",
                labels,
                round(OST_CAPACITY_KB * (1 - used)),
                ts,
            )
        )
    for i in range(MDT_COUNT):
        target = f"scratch-MDT{i:04x}"
        used = 0.71 + 0.03 * i
        labels = {"component": "mdt", "target": target}
        lines.append(_line("lustre_inodes_maximum", labels, MDT_INODES, ts))
        lines.append(
            _line("lustre_inodes_free", labels, round(MDT_INODES * (1 - used)), ts)
        )
    return lines


def gpu_lines(ts):
    noise = _rng("gpus", int(ts // 300)).uniform(-0.04, 0.04)
    utilization = min(max(0.85 + 0.1 * _daily(ts, 0.05) + noise, 0.3), 1.0)
    available = GPU_TOTAL - GPU_DOWN
    alloc = round(available * utilization)
    return [
        _line("slurm_gpus_total", {}, GPU_TOTAL, ts),
        _line("slurm_gpus_alloc", {}, alloc, ts),
        _line("slurm_gpus_idle", {}, available - alloc, ts),
        _line("slurm_gpus_other", {}, GPU_DOWN, ts),
        _line("slurm_gpus_utilization", {}, alloc / GPU_TOTAL, ts),
    ]


def user_lines(users, ts):
    """Per-user series. Like the exporter, a series is emitted only while
    its value is non-zero."""
    lines = []
    for user in users:
        profile = _rng(user)
        if profile.random() < 0.25:
            continue  # Never runs anything.
        size = profile.choice((1, 4, 16, 64))
        busy = 0.5 + 0.5 * _daily(ts, profile.uniform(-0.2, 0.2))
        tick = _rng(user, int(ts // 900))
        running = round(busy * tick.uniform(0, 6))
        pending = round(max(busy - 0.4, 0) * tick.uniform(0, 10))
        for metric, value in (
            ("slurm_user_jobs_running", running),
            ("slurm_user_cpus_running", running * size),
            ("slurm_user_jobs_pending", pending),
            ("slurm_user_cpus_pending", pending * size),
        ):
            if value:
                lines.append(_line(metric, {"user": user}, value, ts))
    return lines


def account_lines(accounts, ts):
    """Per-account load. Like the exporter, emitted only while non-zero."""
    lines = []
    for account in accounts:
        profile = _rng(account)
        size = profile.choice((8, 32, 128))
        busy = 0.5 + 0.5 * _daily(ts, profile.uniform(-0.2, 0.2))
        tick = _rng(account, int(ts // 900))
        running = round(busy * tick.uniform(0, 12))
        pending = round(max(busy - 0.3, 0) * tick.uniform(0, 20))
        for metric, value in (
            ("slurm_account_jobs_running", running),
            ("slurm_account_cpus_running", running * size),
            ("slurm_account_jobs_pending", pending),
            ("slurm_account_cpus_pending", pending * size),
        ):
            if value:
                lines.append(_line(metric, {"account": account}, value, ts))
    return lines


def history_lines_at(ts):
    """The samples at ``ts`` for cluster-wide series (partitions, nodes,
    GPUs, scratch), which the page shows trends of. Per-user and per-account load is
    only shown as a current value, so it has no history; leaving it out keeps
    a seed from a full database dump small."""
    return partition_lines(ts) + node_lines(ts) + gpu_lines(ts) + lustre_lines(ts)


def lines_at(ts, users, accounts):
    """Every series' sample at ``ts`` (Unix seconds)."""
    return (
        history_lines_at(ts)
        + probe_lines(ts)
        + user_lines([*users, *OTHER_USERS], ts)
        + account_lines([*accounts, *OTHER_ACCOUNTS], ts)
    )
