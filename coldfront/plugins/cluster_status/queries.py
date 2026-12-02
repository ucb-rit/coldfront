"""Registry of the PromQL queries the cluster status page may run.

Only these queries are ever sent to the backend; the browser never sends
PromQL. Each query declares a scope, which decides how its results are
filtered for the viewer (see selectors.py):

- CLUSTER: cluster-wide data. Results must not carry a ``user`` or
  ``account`` label; any series that does is dropped.
- USER: the expression must select on ``user="$user"`` and keep the ``user``
  label. Results are filtered to the viewer's username.
- ACCOUNT: the expression must select on ``account=~"$accounts"`` and keep
  the ``account`` label. Results are filtered to the viewer's active
  projects.

Placeholders use ``$name`` (string.Template), because PromQL uses braces.
"""

from dataclasses import dataclass
import enum


class Scope(enum.Enum):
    CLUSTER = "cluster"
    USER = "user"
    ACCOUNT = "account"


class Kind(enum.Enum):
    INSTANT = "instant"
    RANGE = "range"


# Default trend window and resolution for range queries.
RANGE_SECONDS = 24 * 60 * 60
RANGE_STEP_SECONDS = 15 * 60


@dataclass(frozen=True)
class Query:
    name: str
    expr: str
    scope: Scope
    kind: Kind = Kind.INSTANT
    range_seconds: int = RANGE_SECONDS
    step_seconds: int = RANGE_STEP_SECONDS


# The series the freshness check reads. The Slurm exporter emits it on
# every scrape, for every partition.
FRESHNESS_QUERY_NAME = "freshness"

QUERIES = {
    query.name: query
    for query in [
        Query(
            FRESHNESS_QUERY_NAME,
            "max(timestamp(slurm_partition_cpus_total))",
            Scope.CLUSTER,
        ),
        # Partition capacity.
        Query(
            "partition_cpus",
            '{__name__=~"slurm_partition_cpus_(idle|allocated|other|total)"}',
            Scope.CLUSTER,
        ),
        Query(
            "partition_jobs",
            "slurm_partition_jobs_pending",
            Scope.CLUSTER,
        ),
        Query(
            "partition_jobs_pending_trend",
            "slurm_partition_jobs_pending",
            Scope.CLUSTER,
            Kind.RANGE,
        ),
        # Service reachability from the leaf's blackbox probes. The portal's
        # own probe is left out (if the page loads, the portal is up), and so
        # is the cert service until we know whether users see it.
        Query(
            "reachability",
            'probe_success{job=~"blackbox_(login|dtn|ood)"}',
            Scope.CLUSTER,
        ),
        # Scratch (Lustre): space across all OSTs, file count (inodes) across
        # all MDTs. Same expressions as the cluster's Lustre alert rules;
        # "available" excludes blocks reserved for root.
        Query(
            "scratch_space",
            'sum by (__name__) ({__name__=~"lustre_(available|capacity)_kilobytes",'
            ' component="ost"})',
            Scope.CLUSTER,
        ),
        Query(
            "scratch_files",
            'sum by (__name__) ({__name__=~"lustre_inodes_(free|maximum)",'
            ' component="mdt"})',
            Scope.CLUSTER,
        ),
        # Scratch fills over days, so its trend covers a week.
        Query(
            "scratch_space_trend",
            '100 * (1 - sum(lustre_available_kilobytes{component="ost"})'
            ' / sum(lustre_capacity_kilobytes{component="ost"}))',
            Scope.CLUSTER,
            Kind.RANGE,
            range_seconds=7 * 24 * 60 * 60,
            step_seconds=60 * 60,
        ),
        # Use per target: one nearly full target can make writes fail while
        # scratch overall has room.
        Query(
            "scratch_space_targets",
            '100 * (1 - lustre_available_kilobytes{component="ost"}'
            ' / lustre_capacity_kilobytes{component="ost"})',
            Scope.CLUSTER,
        ),
        Query(
            "scratch_files_targets",
            '100 * (1 - lustre_inodes_free{component="mdt"}'
            ' / lustre_inodes_maximum{component="mdt"})',
            Scope.CLUSTER,
        ),
        # Node states, cluster-wide. The exporter puts each node in exactly
        # one state.
        Query(
            "nodes",
            '{__name__=~"slurm_nodes_[a-z]+"}',
            Scope.CLUSTER,
        ),
        # GPU availability. Cluster-wide only, and the exporter counts GPUs
        # on drained-but-responding nodes as idle, so idle is overstated.
        Query(
            "gpus",
            '{__name__=~"slurm_gpus_(idle|alloc|other|total)"}',
            Scope.CLUSTER,
        ),
        Query(
            "gpus_trend",
            '{__name__=~"slurm_gpus_(idle|alloc)"}',
            Scope.CLUSTER,
            Kind.RANGE,
        ),
        # My load. The exporter emits these only when non-zero, so a missing
        # series means zero.
        Query(
            "my_load",
            '{__name__=~"slurm_user_(jobs|cpus)_(running|pending)", user="$user"}',
            Scope.USER,
        ),
        # My projects. Fairshare is not shown: under Slurm's Fair Tree
        # algorithm (on at Savio) sshare leaves account-level fairshare blank,
        # so the exporter publishes nothing for accounts. The number that sets
        # a job's priority is each user's fairshare within the account, which
        # the exporter doesn't collect yet.
        Query(
            "my_projects",
            '{__name__=~"slurm_account_(jobs|cpus)_(running|pending)",'
            ' account=~"$accounts"}',
            Scope.ACCOUNT,
        ),
    ]
}
