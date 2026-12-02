from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.views.generic import TemplateView

from coldfront.core.utils.common import import_from_settings
from coldfront.plugins.cluster_status.panels import (
    SCRATCH_WARNING_PERCENT,
    gpu_summary,
    my_load,
    node_summary,
    partition_rows,
    project_rows,
    scratch_summary,
    service_rows,
    services_overall,
)
from coldfront.plugins.cluster_status.permissions import user_can_view_cluster_status
from coldfront.plugins.cluster_status.selectors import get_cluster_status

# How often an open page refreshes its contents.
REFRESH_SECONDS = 60


class ClusterStatusAccessMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Allow access to members of 'cluster_status_viewers'."""

    def test_func(self):
        return user_can_view_cluster_status(self.request.user)


class ClusterStatusView(ClusterStatusAccessMixin, TemplateView):
    template_name = "cluster_status/cluster_status.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        status = get_cluster_status(self.request.user)
        context["freshness"] = status.freshness
        context["refresh_seconds"] = REFRESH_SECONDS
        context["statuspage_url"] = import_from_settings(
            "CLUSTER_STATUS_STATUSPAGE_URL", ""
        )
        if status.freshness.state != "fresh":
            return context

        partitions = partition_rows(status.results)
        gpus = gpu_summary(status.results)
        projects = project_rows(status.results, status.accounts)
        context["partitions"] = partitions
        context["gpus"] = gpus
        context["nodes"] = node_summary(status.results)
        services = service_rows(status.results)
        context["services"] = services
        context["services_overall"] = services_overall(services)
        scratch = scratch_summary(status.results)
        context["scratch"] = scratch
        if scratch:
            context["scratch_items"] = [
                {
                    "label": "Space",
                    "percent": scratch["space_percent"],
                    "level": scratch["space_level"],
                    "targets": scratch["space_targets"],
                    "targets_noun": "storage targets (OSTs)",
                    "targets_effect": "writes that land on them may fail",
                    "warning_percent": SCRATCH_WARNING_PERCENT,
                    "trend": scratch["trend"],
                },
                {
                    "label": "Files (inodes)",
                    "percent": scratch["files_percent"],
                    "level": scratch["files_level"],
                    "targets": scratch["files_targets"],
                    "targets_noun": "metadata targets (MDTs)",
                    "targets_effect": "creating new files may fail",
                    "warning_percent": SCRATCH_WARNING_PERCENT,
                    "trend": [],
                },
            ]
        context["my_load"] = my_load(status.results)
        context["projects"] = projects
        # Trend data for the charts, rendered with json_script.
        context["chart_data"] = {
            "partitions": {row["name"]: row["pending_trend"] for row in partitions},
            "gpus": gpus["trend"] if gpus else None,
            "scratch": {"space": scratch["trend"]} if scratch else {},
        }
        return context
