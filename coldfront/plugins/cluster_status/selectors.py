"""Read layer for the cluster status page: runs registered queries for a
viewer and filters every result to what that viewer may see.

Filtering happens twice. The query is built with the viewer's username or
projects substituted in, and the results are then checked label by label.
The second check means a wrongly written expression drops data instead of
leaking it.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
import re
from string import Template
import time

from coldfront.core.project.models import ProjectUser
from coldfront.core.utils.common import import_from_settings
from coldfront.plugins.cluster_status.prometheus import (
    PrometheusClient,
    PrometheusError,
)
from coldfront.plugins.cluster_status.queries import (
    FRESHNESS_QUERY_NAME,
    QUERIES,
    Kind,
    Scope,
)

logger = logging.getLogger(__name__)

# Labels that identify a person or a project. Cluster-scoped results must
# not carry them.
_SCOPED_LABELS = ("user", "account")


@dataclass
class QueryResult:
    """The filtered result of one registered query. ``error`` is set when
    the backend could not be queried; ``series`` is then empty."""

    series: list = field(default_factory=list)
    error: str | None = None


@dataclass
class Freshness:
    """Whether the data is recent enough to show. ``state`` is "fresh",
    "stale" or "unknown"; "unknown" means there is no data to judge by."""

    state: str
    last_sample_at: datetime | None = None
    age_seconds: float | None = None


@dataclass
class ClusterStatus:
    """Everything the page needs. ``results`` maps each query name (except
    the freshness query) to its QueryResult; ``accounts`` are the viewer's
    active projects."""

    results: dict
    freshness: Freshness
    accounts: list = field(default_factory=list)


def get_client():
    return PrometheusClient(
        import_from_settings("CLUSTER_STATUS_PROMETHEUS_URL", "http://127.0.0.1:8428"),
        timeout=import_from_settings("CLUSTER_STATUS_TIMEOUT_SECONDS", 5),
    )


def get_viewer_accounts(user):
    """Return the names of the projects the user is an active member of.
    Project names match Slurm account names."""
    return sorted(
        ProjectUser.objects.filter(user=user, status__name="Active")
        .values_list("project__name", flat=True)
        .distinct()
    )


def promql_string(value):
    """Escape a value for use inside a double-quoted PromQL string."""
    return value.replace("\\", "\\\\").replace('"', '\\"')


def accounts_regex(accounts):
    """Return a regex alternation of these accounts, escaped for a
    double-quoted PromQL string. PromQL anchors regex matchers, so it
    matches exactly these accounts and nothing longer."""
    return promql_string("|".join(re.escape(account) for account in accounts))


def build_expr(query, username=None, accounts=None):
    """Substitute the viewer into the query's expression. Returns None when
    the viewer has nothing to match (no projects), so no query is sent."""
    if query.scope is Scope.USER:
        return Template(query.expr).substitute(user=promql_string(username))
    if query.scope is Scope.ACCOUNT:
        if not accounts:
            return None
        return Template(query.expr).substitute(accounts=accounts_regex(accounts))
    return query.expr


def filter_series(query, series, username=None, accounts=()):
    """Drop any series the viewer may not see, logging each drop."""
    allowed = []
    for item in series:
        labels = item.labels
        if query.scope is Scope.CLUSTER:
            ok = not any(label in labels for label in _SCOPED_LABELS)
        elif query.scope is Scope.USER:
            ok = labels.get("user") == username
        else:
            ok = labels.get("account") in accounts
        if ok:
            allowed.append(item)
        else:
            logger.warning(
                "Dropped a series from cluster status query %r that the "
                "viewer may not see (labels: %s).",
                query.name,
                sorted(labels),
            )
    return allowed


def run_query(query, user, client, accounts=None, now=None):
    """Run one registered query for ``user`` and return a QueryResult."""
    now = time.time() if now is None else now
    if accounts is None and query.scope is Scope.ACCOUNT:
        accounts = get_viewer_accounts(user)
    expr = build_expr(query, username=user.username, accounts=accounts)
    if expr is None:
        return QueryResult()
    try:
        if query.kind is Kind.RANGE:
            series = client.query_range(
                expr, now - query.range_seconds, now, query.step_seconds
            )
        else:
            series = client.query(expr)
    except PrometheusError as e:
        logger.warning("Cluster status query %r failed: %s", query.name, e)
        return QueryResult(error="unavailable")
    return QueryResult(
        series=filter_series(
            query, series, username=user.username, accounts=set(accounts or ())
        )
    )


def get_freshness(result, now=None, stale_after_seconds=None):
    """Judge freshness from the result of the freshness query."""
    now = time.time() if now is None else now
    if stale_after_seconds is None:
        stale_after_seconds = import_from_settings(
            "CLUSTER_STATUS_STALE_AFTER_SECONDS", 180
        )
    if result.error or not result.series or result.series[0].value is None:
        return Freshness(state="unknown")
    last = result.series[0].value
    age = max(now - last, 0)
    return Freshness(
        state="fresh" if age <= stale_after_seconds else "stale",
        last_sample_at=datetime.fromtimestamp(last, tz=timezone.utc),
        age_seconds=age,
    )


def get_cluster_status(user, client=None, now=None):
    """Run every registered query for ``user`` and return a ClusterStatus.

    When the data is not fresh, no other query is run and every result is
    empty: old numbers must not be shown as current.
    """
    client = client or get_client()
    now = time.time() if now is None else now
    # Check freshness first, so an unreachable backend costs one timeout
    # rather than one per query.
    freshness = get_freshness(
        run_query(QUERIES[FRESHNESS_QUERY_NAME], user, client, now=now), now=now
    )
    names = [name for name in QUERIES if name != FRESHNESS_QUERY_NAME]
    if freshness.state != "fresh":
        return ClusterStatus({name: QueryResult() for name in names}, freshness)
    accounts = get_viewer_accounts(user)
    results = {
        name: run_query(QUERIES[name], user, client, accounts=accounts, now=now)
        for name in names
    }
    return ClusterStatus(results, freshness, accounts)
