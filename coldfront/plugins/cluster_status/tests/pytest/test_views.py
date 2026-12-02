"""Component tests for cluster status page access and nav visibility."""

from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory
from django.urls import reverse
import pytest

from coldfront.plugins.cluster_status.context_processors import (
    cluster_status_nav_visibility,
)
from coldfront.plugins.cluster_status.prometheus import Series
from coldfront.plugins.cluster_status.queries import FRESHNESS_QUERY_NAME, QUERIES
from coldfront.plugins.cluster_status.selectors import (
    ClusterStatus,
    Freshness,
    QueryResult,
)

URL_NAME = "cluster_status:cluster-status"


@pytest.fixture(autouse=True)
def no_backend():
    """Keep view tests off the network: the backend reports no data."""
    with patch(
        "coldfront.plugins.cluster_status.views.get_cluster_status",
        return_value=ClusterStatus({}, Freshness(state="unknown")),
    ) as mock:
        yield mock


@pytest.mark.component
class TestAccess:
    def test_anonymous_is_redirected_to_login(self, client):
        response = client.get(reverse(URL_NAME))
        assert response.status_code == 302
        assert "login" in response.url

    def test_regular_user_is_forbidden(self, client, regular_user):
        client.force_login(regular_user)
        assert client.get(reverse(URL_NAME)).status_code == 403

    @pytest.mark.parametrize("user_fixture", ["staff_user", "superuser"])
    def test_staff_and_superusers_need_the_group(self, client, request, user_fixture):
        client.force_login(request.getfixturevalue(user_fixture))
        assert client.get(reverse(URL_NAME)).status_code == 403

    def test_group_members_see_the_page(self, client, cluster_status_viewer):
        client.force_login(cluster_status_viewer)
        response = client.get(reverse(URL_NAME))
        assert response.status_code == 200
        assert b"<strong>Unavailable.</strong>" in response.content


@pytest.mark.component
class TestNavVisibility:
    # Called directly: settings.py registers the context processor only when
    # the plugin is enabled at import time, which tests don't do.
    def _visible(self, user):
        request = RequestFactory().get("/")
        request.user = user
        return cluster_status_nav_visibility(request)["CLUSTER_STATUS_VISIBLE"]

    def test_link_shown_to_viewers(self, cluster_status_viewer):
        assert self._visible(cluster_status_viewer) is True

    def test_link_hidden_from_regular_users(self, regular_user):
        assert self._visible(regular_user) is False

    def test_link_hidden_from_staff_outside_the_group(self, staff_user):
        assert self._visible(staff_user) is False

    def test_link_hidden_from_anonymous_users(self):
        assert self._visible(AnonymousUser()) is False


def _fresh_status():
    results = {name: QueryResult() for name in QUERIES if name != FRESHNESS_QUERY_NAME}
    results["partition_cpus"] = QueryResult(
        series=[
            Series(
                labels={"__name__": "slurm_partition_cpus_total", "partition": "p1"},
                value=100.0,
            ),
            Series(
                labels={
                    "__name__": "slurm_partition_cpus_allocated",
                    "partition": "p1",
                },
                value=75.0,
            ),
            Series(
                labels={"__name__": "slurm_partition_cpus_idle", "partition": "p1"},
                value=25.0,
            ),
        ]
    )
    results["partition_jobs_pending_trend"] = QueryResult(
        series=[
            Series(
                labels={"__name__": "slurm_partition_jobs_pending", "partition": "p1"},
                values=[(1_800_000_000.0, 3.0)],
            )
        ]
    )
    results["gpus"] = QueryResult(
        series=[
            Series(labels={"__name__": "slurm_gpus_idle"}, value=5.0),
            Series(labels={"__name__": "slurm_gpus_total"}, value=20.0),
        ]
    )
    results["nodes"] = QueryResult(
        series=[
            Series(labels={"__name__": "slurm_nodes_idle"}, value=9.0),
            Series(labels={"__name__": "slurm_nodes_drain"}, value=1.0),
        ]
    )
    results["reachability"] = QueryResult(
        series=[
            Series(
                labels={"job": "blackbox_login", "instance": "probe-host-one"},
                value=1.0,
            ),
            Series(
                labels={"job": "blackbox_login", "instance": "probe-host-two"},
                value=0.0,
            ),
        ]
    )
    results["scratch_space"] = QueryResult(
        series=[
            Series(labels={"__name__": "lustre_available_kilobytes"}, value=10.0),
            Series(labels={"__name__": "lustre_capacity_kilobytes"}, value=100.0),
        ]
    )
    results["my_load"] = QueryResult(
        series=[
            Series(
                labels={"__name__": "slurm_user_jobs_running", "user": "staff"},
                value=4.0,
            )
        ]
    )
    return ClusterStatus(results, Freshness(state="fresh"), accounts=["fc_mine"])


@pytest.mark.component
class TestRendering:
    def test_fresh_data_renders_every_panel(
        self, client, cluster_status_viewer, no_backend
    ):
        no_backend.return_value = _fresh_status()
        client.force_login(cluster_status_viewer)
        response = client.get(reverse(URL_NAME))
        assert response.status_code == 200
        content = response.content.decode()
        for text in ("Your work", "Cluster", "fc_mine", "Partitions", "p1", "GPUs"):
            assert text in content
        assert "75 / 100" in content
        assert "<strong>1</strong> of 10 nodes" in content
        assert "1 of 2 responding" in content
        assert "cs-strip-degraded" in content
        assert "90.0% used" in content
        assert "probe-host" not in content  # login nodes aren't named
        assert 'id="cs-chart-data"' in content
        assert "echarts.min.js" in content
        assert 'data-cs-refresh-seconds="60"' in content

    def test_stale_data_shows_no_panels(
        self, client, cluster_status_viewer, no_backend
    ):
        no_backend.return_value = ClusterStatus({}, Freshness(state="stale"))
        client.force_login(cluster_status_viewer)
        content = client.get(reverse(URL_NAME)).content.decode()
        assert "Out of date" in content
        assert "Your work" not in content
        assert "echarts.min.js" not in content
        # Keeps refreshing, so the page recovers when data comes back.
        assert 'data-cs-refresh-seconds="60"' in content


@pytest.mark.component
class TestNavbar:
    def test_group_members_see_status_in_the_cluster_menu(
        self, client, cluster_status_viewer
    ):
        client.force_login(cluster_status_viewer)
        content = client.get(reverse(URL_NAME)).content
        assert b'id="navbar-cluster"' in content
        assert b'id="navbar-cluster-status"' in content

    @pytest.mark.parametrize("user_fixture", ["regular_user", "staff_user"])
    def test_others_do_not_see_status(self, client, request, user_fixture):
        client.force_login(request.getfixturevalue(user_fixture))
        content = client.get(reverse("home")).content
        assert b'id="navbar-cluster-status"' not in content
