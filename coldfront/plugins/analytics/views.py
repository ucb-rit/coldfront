from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import logging
from urllib.parse import quote

from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import OperationalError, connection
from django.shortcuts import get_object_or_404
from django.utils.functional import cached_property
from django.views.generic import TemplateView

from coldfront.core.project.models import Project
from coldfront.plugins.analytics import analytics_api, wait_times
from coldfront.plugins.analytics.filters import (
    cluster_tag,
    deployment_partition_clause,
)
from coldfront.plugins.analytics.permissions import (
    user_can_view_analytics,
    user_can_view_project_member_usage,
    user_can_view_project_usage,
    user_can_view_wait_times,
)
from coldfront.plugins.analytics.service_units import project_service_units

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
    """Allow users with cluster access, superusers, staff, and members of
    'analytics_viewers'."""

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

        show_all_qos = self.request.GET.get("show_all_qos") == "1"

        context["page_title"] = self.page_title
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


# Job outcomes, in display order, with their colors.
_OUTCOMES = [
    ("completed", "Completed", "#28a745"),
    ("failed", "Failed", "#dc3545"),
    ("timeout", "Timed out", "#fd7e14"),
    ("out_of_memory", "Out of memory", "#6f42c1"),
    ("preempted", "Preempted", "#17a2b8"),
    ("cancelled", "Cancelled", "#6c757d"),
    ("node_fail", "Node failure", "#343a40"),
    ("other", "Other", "#adb5bd"),
]

# Fields summed over the window, for the totals.
_SUMMED = (
    "jobs",
    "cpu_hours",
    "gpu_hours",
    "cpu_only_alloc_hours",
    "cpu_only_used_hours",
)

# A member's CPU efficiency is shown from this many allocated CPU-hours; below
# it, a single short job decides the figure.
MEMBER_EFFICIENCY_MIN_CPU_HOURS = 10


def _last_months(n):
    """The last n calendar months (UTC) as 'YYYY-MM', oldest first, ending
    with the current month."""
    now = datetime.now(timezone.utc)
    index = now.year * 12 + now.month - 1
    return [f"{i // 12:04d}-{i % 12 + 1:02d}" for i in range(index - n + 1, index + 1)]


def _sum(rows, field):
    return sum(row.get(field) or 0 for row in rows)


def _pct(part, whole):
    return round(100 * part / whole) if whole else 0


def _share_pct(part, whole):
    """A rounded percentage, or "<1" for a non-zero part that rounds to 0, so
    a few jobs don't read as none."""
    pct = _pct(part, whole)
    return "<1" if part and not pct else pct


class ProjectUsageView(LoginRequiredMixin, UserPassesTestMixin, TemplateView):
    """A project's measured usage and job outcomes and, for its PIs and
    managers, the same per member. Read from the analytics API.
    Visible to anyone who may view the project."""

    template_name = "analytics/project_usage.html"
    # Longer windows can exceed the client timeout.
    valid_months = (12, 24)

    @cached_property
    def project(self):
        # Looked up after the login check, so anonymous visitors can't probe
        # which projects exist.
        return get_object_or_404(Project, pk=self.kwargs["pk"])

    def test_func(self):
        return user_can_view_project_usage(self.request.user, self.project)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        try:
            months_n = int(self.request.GET.get("months", 12))
        except ValueError:
            months_n = 12
        if months_n not in self.valid_months:
            months_n = 12
        context.update(
            project=self.project, months_n=months_n, valid_months=self.valid_months
        )

        can_see_members = user_can_view_project_member_usage(
            self.request.user, self.project
        )
        service_units = project_service_units(
            self.project, include_members=can_see_members
        )
        context["service_units"] = service_units

        name = quote(self.project.name, safe="")
        try:
            # Each can take the API seconds; run them together.
            # Only PIs and managers get the per-member figures.
            with ThreadPoolExecutor(max_workers=2) as pool:
                usage_f = pool.submit(
                    analytics_api.get,
                    f"/v1/projects/{name}/usage/monthly",
                    months=months_n,
                )
                users_f = (
                    pool.submit(
                        analytics_api.get,
                        f"/v1/projects/{name}/usage/by-user",
                        months=months_n,
                    )
                    if can_see_members
                    else None
                )
                usage = usage_f.result()
                by_user = users_f.result() if users_f else {"data": []}
        except analytics_api.ApiUnavailable:
            context["error"] = (
                "Usage data is temporarily unavailable. Please try again later."
            )
            return context

        months = _last_months(months_n)
        rows = usage["data"]
        by_month = {row["month"]: row for row in rows}
        totals = {field: _sum(rows, field) for field in _SUMMED}

        members = []
        if can_see_members:
            users = by_user["data"]
            names = {
                u.username: (u.get_full_name() or u.username)
                for u in User.objects.filter(
                    username__in=[r["username"] for r in users]
                )
            }
            for row in users:
                alloc = row.get("cpu_only_alloc_hours") or 0
                finished = sum(
                    row.get(f) or 0
                    for f in ("completed", "failed", "timeout", "out_of_memory")
                )
                members.append(
                    {
                        "name": names.get(row["username"], row["username"]),
                        "username": row["username"],
                        "jobs": row["jobs"],
                        "cpu_hours": row.get("cpu_hours") or 0,
                        "share": _share_pct(
                            row.get("cpu_hours") or 0, totals["cpu_hours"]
                        ),
                        "cpu_efficiency": (
                            _pct(row.get("cpu_only_used_hours") or 0, alloc)
                            if alloc >= MEMBER_EFFICIENCY_MIN_CPU_HOURS
                            else None
                        ),
                        "time_use": (
                            round(row["median_time_efficiency"] * 100)
                            if row.get("median_time_efficiency") is not None
                            else None
                        ),
                        # Each as a share of jobs that completed, failed,
                        # timed out or ran out of memory.
                        **{
                            f"{f}_pct": (
                                _share_pct(row.get(f) or 0, finished)
                                if finished
                                else None
                            )
                            for f in ("failed", "timeout", "out_of_memory")
                        },
                        "preempted_pct": _share_pct(
                            row.get("preempted") or 0, row["jobs"]
                        ),
                        "service_units": service_units.get("members", {}).get(
                            row["username"]
                        ),
                    }
                )

        def rate_series(field):
            return [
                _pct(by_month[m].get(field) or 0, by_month[m]["jobs"])
                if m in by_month
                else None
                for m in months
            ]

        chart = {
            "labels": [_month_label(m) for m in months],
            "cpu_hours": [by_month.get(m, {}).get("cpu_hours") for m in months],
            "gpu_hours": [by_month.get(m, {}).get("gpu_hours") for m in months],
            "outcomes": [
                {"label": label, "backgroundColor": color, "data": rate_series(field)}
                for field, label, color in _OUTCOMES
            ],
        }
        as_of = usage.get("as_of")
        alloc = totals["cpu_only_alloc_hours"]
        context.update(
            has_data=bool(rows),
            has_gpu=totals["gpu_hours"] > 0,
            totals=totals,
            cpu_efficiency_pct=(
                _pct(totals["cpu_only_used_hours"], alloc) if alloc else None
            ),
            can_see_members=can_see_members,
            members=members,
            member_efficiency_min_cpu_hours=MEMBER_EFFICIENCY_MIN_CPU_HOURS,
            # Preemption mostly affects condo jobs; the column shows only when
            # a member had a job preempted.
            show_preempted=any(row.get("preempted") for row in by_user["data"]),
            as_of=(
                datetime.fromisoformat(as_of.replace("Z", "+00:00")) if as_of else None
            ),
            chart=chart,
            table=[
                {"label": _month_label(m), "usage": by_month[m]}
                for m in reversed(months)
                if m in by_month
            ],
        )
        return context
