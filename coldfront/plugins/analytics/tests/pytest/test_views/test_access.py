"""Component tests for analytics view access control.

The queue wait time views are for users with cluster access, plus
superusers, staff and the analytics_viewers group (WaitTimesAccessMixin). The
other views are for superusers, staff and analytics_viewers only
(AnalyticsAccessMixin).
"""

from django.urls import reverse
import pytest

_WAIT_TIME_VIEWS = [
    "analytics:cpu-queue-wait-times",
    "analytics:gpu-queue-wait-times",
]
_RESTRICTED_VIEWS = [
    "analytics:monthly-job-counts",
    "analytics:top-usage",
]
_ALL_VIEWS = _WAIT_TIME_VIEWS + _RESTRICTED_VIEWS


@pytest.mark.component
@pytest.mark.usefixtures("brc_infra")
class TestAnalyticsAccessControl:
    @pytest.mark.parametrize("view_name", _ALL_VIEWS)
    def test_anonymous_redirected_to_login(self, anon_client, view_name):
        response = anon_client.get(reverse(view_name))
        assert response.status_code == 302
        assert "login" in response.url.lower()

    @pytest.mark.parametrize("view_name", _RESTRICTED_VIEWS)
    def test_regular_user_gets_403_on_restricted_views(self, regular_client, view_name):
        response = regular_client.get(reverse(view_name))
        assert response.status_code == 403

    @pytest.mark.parametrize("view_name", _WAIT_TIME_VIEWS)
    def test_user_without_cluster_access_gets_403_on_wait_times(
        self, regular_client, view_name
    ):
        response = regular_client.get(reverse(view_name))
        assert response.status_code == 403

    @pytest.mark.parametrize("view_name", _WAIT_TIME_VIEWS)
    def test_cluster_user_gets_200_on_wait_times(self, cluster_client, view_name):
        response = cluster_client.get(reverse(view_name))
        assert response.status_code == 200

    @pytest.mark.parametrize("view_name", _RESTRICTED_VIEWS)
    def test_cluster_user_gets_403_on_restricted_views(self, cluster_client, view_name):
        response = cluster_client.get(reverse(view_name))
        assert response.status_code == 403

    @pytest.mark.parametrize("view_name", _ALL_VIEWS)
    def test_analytics_viewer_gets_200(self, viewer_client, view_name):
        response = viewer_client.get(reverse(view_name))
        assert response.status_code == 200

    @pytest.mark.parametrize("view_name", _ALL_VIEWS)
    def test_staff_gets_200(self, staff_client, view_name):
        response = staff_client.get(reverse(view_name))
        assert response.status_code == 200

    @pytest.mark.parametrize("view_name", _ALL_VIEWS)
    def test_superuser_gets_200(self, superuser_client, view_name):
        response = superuser_client.get(reverse(view_name))
        assert response.status_code == 200


@pytest.mark.component
@pytest.mark.usefixtures("brc_infra")
class TestNavbar:
    URL = "analytics:cpu-queue-wait-times"

    def test_cluster_user_sees_cluster_but_not_reports(self, cluster_client):
        content = cluster_client.get(reverse(self.URL)).content
        assert b'id="navbar-cluster"' in content
        assert b'id="navbar-analytics"' not in content

    def test_user_without_cluster_access_sees_neither(self, regular_client):
        content = regular_client.get(reverse("home")).content
        assert b'id="navbar-cluster"' not in content
        assert b'id="navbar-analytics"' not in content

    def test_viewer_sees_cluster_and_reports(self, viewer_client):
        content = viewer_client.get(reverse(self.URL)).content
        assert b'id="navbar-cluster"' in content
        assert b'id="navbar-analytics"' in content
