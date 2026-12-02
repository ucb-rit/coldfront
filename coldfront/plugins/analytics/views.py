from collections import defaultdict
from datetime import datetime, timezone
import json
import logging

from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.cache import cache
from django.db import OperationalError, connection
from django.views.generic import TemplateView

from coldfront.plugins.analytics import wait_times
from coldfront.plugins.analytics.filters import (
    cluster_tag,
    deployment_partition_clause,
)
from coldfront.plugins.analytics.permissions import (
    user_can_view_all_qos_wait_times,
    user_can_view_analytics,
    user_can_view_wait_times,
)

logger = logging.getLogger(__name__)


CACHE_TTL = 3600  # 1 hour

# Tableau-10 palette — enough for ~15 partitions
_COLORS = [
    "#4e79a7",
    "#f28e2b",
    "#e15759",
    "#76b7b2",
    "#59a14f",
    "#edc948",
    "#b07aa1",
    "#ff9da7",
    "#9c755f",
    "#bab0ac",
    "#a0cbe8",
    "#ffbe7d",
    "#fabfd2",
    "#8cd17d",
    "#b6992d",
]

# SQL templates — {prefix_clause} is injected at query time.
# Using .format() is safe because the SQL contains no { } characters
# other than the placeholder.
_MONTHLY_JOBS_SQL = """
SELECT
    partition,
    to_char(date_trunc('month', startdate), 'YYYY-MM') AS month,
    COUNT(*) AS jobs
FROM statistics_job
WHERE
    startdate >= date_trunc('month', NOW()) - INTERVAL %s
    {prefix_clause}
GROUP BY partition, month
ORDER BY month, partition;
"""


_TOP_USAGE_USERS_SQL = """
SELECT
    sj.partition,
    au.username       AS name,
    COUNT(*)          AS job_count,
    COALESCE(SUM(sj.amount),   0) AS amount,
    COALESCE(SUM(sj.cpu_time), 0) AS cpu_time,
    COALESCE(SUM(sj.raw_time), 0) AS raw_time
FROM statistics_job sj
JOIN auth_user au ON au.id = sj.userid_id
WHERE sj.startdate >= NOW() - INTERVAL %s
    AND sj.enddate IS NOT NULL
    {prefix_clause}
GROUP BY sj.partition, au.username
ORDER BY sj.partition, cpu_time DESC;
"""

_TOP_USAGE_PROJECTS_SQL = """
SELECT
    sj.partition,
    pp.name          AS name,
    COUNT(*)         AS job_count,
    COALESCE(SUM(sj.amount),   0) AS amount,
    COALESCE(SUM(sj.cpu_time), 0) AS cpu_time,
    COALESCE(SUM(sj.raw_time), 0) AS raw_time
FROM statistics_job sj
JOIN project_project pp ON pp.id = sj.accountid_id
WHERE sj.startdate >= NOW() - INTERVAL %s
    AND sj.enddate IS NOT NULL
    {prefix_clause}
GROUP BY sj.partition, pp.name
ORDER BY sj.partition, cpu_time DESC;
"""


def _month_label(ym):
    """'2025-09' → 'Sep 2025'"""
    return datetime.strptime(ym, "%Y-%m").strftime("%b %Y")


class AnalyticsAccessMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Allow access to superusers, staff, and members of 'analytics_viewers'."""

    def test_func(self):
        return user_can_view_analytics(self.request.user)


class WaitTimesAccessMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Allow any authenticated user."""

    def test_func(self):
        return user_can_view_wait_times(self.request.user)


class _QueueWaitTimesView(WaitTimesAccessMixin, TemplateView):
    """A queue wait time page, served from the cache when possible. On a
    miss, only one request computes each result; the others are told it's
    being prepared."""

    template_name = "analytics/queue_wait_times.html"
    kind = None
    page_title = None

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        try:
            days = int(self.request.GET.get("days", 30))
        except (ValueError, TypeError):
            days = 30
        if days not in wait_times.DAYS:
            days = 30

        can_show_all_qos = user_can_view_all_qos_wait_times(self.request.user)
        show_all_qos = can_show_all_qos and self.request.GET.get("show_all_qos") == "1"

        context["page_title"] = self.page_title
        context["can_show_all_qos"] = can_show_all_qos
        context["days"] = days
        context["min_jobs"] = wait_times.MIN_JOBS
        context["valid_days"] = list(wait_times.DAYS)
        context["show_all_qos"] = show_all_qos

        key = wait_times.cache_key(self.kind, days, show_all_qos)
        cached = cache.get(key)
        if cached is not None:
            context.update(cached)
            return context

        lock_key = f"{key}:computing"
        lock_seconds = wait_times.VIEW_TIMEOUT_MS // 1000 + 10
        if not cache.add(lock_key, 1, lock_seconds):
            context["preparing"] = True
            return context
        try:
            payload = wait_times.compute(
                self.kind, days, show_all_qos, timeout_ms=wait_times.VIEW_TIMEOUT_MS
            )
            # Cache before releasing the lock, so no request starts a second
            # query in between.
            cache.set(key, payload, wait_times.TTL_SECONDS)
        except OperationalError:
            logger.exception("analytics: %s queue wait times query failed", self.kind)
            context["error"] = (
                "Wait times couldn't be loaded right now. Please try again in a "
                "few minutes."
            )
            return context
        finally:
            cache.delete(lock_key)

        context.update(payload)
        return context


class CpuQueueWaitTimesView(_QueueWaitTimesView):
    kind = "cpu"
    page_title = "CPU Queue Wait Times"


class MonthlyJobCountsView(AnalyticsAccessMixin, TemplateView):
    template_name = "analytics/monthly_job_counts.html"

    _VALID_MONTHS = {3, 6, 12, 24}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        try:
            months_n = int(self.request.GET.get("months", 12))
        except (ValueError, TypeError):
            months_n = 12
        if months_n not in self._VALID_MONTHS:
            months_n = 12

        cluster = cluster_tag()
        prefix_clause, prefix_params = deployment_partition_clause()
        context["months_n"] = months_n
        context["valid_months"] = sorted(self._VALID_MONTHS)
        context["cache_ttl_hours"] = CACHE_TTL // 3600

        cache_key = f"analytics:monthly_jobs:{months_n}:{cluster}"
        cached = cache.get(cache_key)
        if cached is not None:
            context.update(cached)
            return context

        sql_params = [f"{months_n - 1} months", *prefix_params]
        sql = _MONTHLY_JOBS_SQL.format(prefix_clause=prefix_clause)

        try:
            with connection.cursor() as cursor:
                cursor.execute(sql, sql_params)
                db_rows = cursor.fetchall()
        except OperationalError:
            logger.exception("analytics: monthly job counts query failed")
            context["error"] = (
                "Database query failed. Please try again later or contact support."
            )
            return context

        all_months = sorted({row[1] for row in db_rows})
        all_partitions = sorted({row[0] for row in db_rows})

        pivot = defaultdict(lambda: defaultdict(int))
        for partition, month, jobs in db_rows:
            pivot[partition][month] = int(jobs)

        month_labels = [_month_label(m) for m in all_months]

        datasets = [
            {
                "label": partition,
                "data": [pivot[partition].get(m, 0) for m in all_months],
                "backgroundColor": _COLORS[i % len(_COLORS)],
                "borderWidth": 0,
            }
            for i, partition in enumerate(all_partitions)
        ]

        table_rows = [
            {
                "partition": partition,
                "counts": [pivot[partition].get(m, 0) for m in all_months],
                "total": sum(pivot[partition].get(m, 0) for m in all_months),
            }
            for partition in all_partitions
        ]

        col_totals = [
            sum(pivot[p].get(m, 0) for p in all_partitions) for m in all_months
        ]

        payload = {
            "month_labels": month_labels,
            "table_rows": table_rows,
            "col_totals": col_totals,
            "grand_total": sum(col_totals),
            "months_json": json.dumps(month_labels),
            "datasets_json": json.dumps(datasets),
            "generated_at": datetime.now(tz=timezone.utc).strftime(
                "%Y-%m-%d %H:%M UTC"
            ),
        }
        cache.set(cache_key, payload, CACHE_TTL)
        context.update(payload)
        return context


class GpuQueueWaitTimesView(_QueueWaitTimesView):
    kind = "gpu"
    page_title = "GPU Queue Wait Times"


def _run_top_usage_sql(sql_template, days):
    """Execute one of the top-usage SQL templates and return raw DB rows."""
    prefix_clause, prefix_params = deployment_partition_clause(alias="sj")
    params = [f"{days} days", *prefix_params]
    sql = sql_template.format(prefix_clause=prefix_clause)
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchall()


def _rows_to_dicts(raw_rows):
    return [
        {
            "partition": partition or "",
            "name": name or "",
            "job_count": int(job_count),
            "amount": float(amount),
            "cpu_time": float(cpu_time),
            "raw_time": float(raw_time),
        }
        for partition, name, job_count, amount, cpu_time, raw_time in raw_rows
    ]


class TopUsageView(AnalyticsAccessMixin, TemplateView):
    template_name = "analytics/top_usage.html"

    _VALID_DAYS = {30, 90, 180, 365}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        try:
            days = int(self.request.GET.get("days", 30))
        except (ValueError, TypeError):
            days = 30
        if days not in self._VALID_DAYS:
            days = 30

        cluster = cluster_tag()
        context["days"] = days
        context["valid_days"] = sorted(self._VALID_DAYS)
        context["cache_ttl_hours"] = CACHE_TTL // 3600

        cache_key = f"analytics:top_usage:{days}:{cluster}"
        cached = cache.get(cache_key)
        if cached is not None:
            context.update(cached)
            return context

        try:
            user_rows = _run_top_usage_sql(_TOP_USAGE_USERS_SQL, days)
            project_rows = _run_top_usage_sql(_TOP_USAGE_PROJECTS_SQL, days)
        except OperationalError:
            logger.exception("analytics: top usage query failed")
            context["error"] = (
                "Database query failed. Please try again later or contact support."
            )
            return context

        payload = {
            "users_json": json.dumps(_rows_to_dicts(user_rows)),
            "projects_json": json.dumps(_rows_to_dicts(project_rows)),
            "generated_at": datetime.now(tz=timezone.utc).strftime(
                "%Y-%m-%d %H:%M UTC"
            ),
        }
        cache.set(cache_key, payload, CACHE_TTL)
        context.update(payload)
        return context
