"""Component tests for the project usage page, with the analytics API stubbed."""

from datetime import datetime, timezone
from unittest.mock import patch

from django.test import Client
from django.urls import reverse
import pytest

from coldfront.plugins.analytics import analytics_api

_MONTH = datetime.now(timezone.utc).strftime("%Y-%m")

_MONTHLY = {
    "as_of": "2026-12-10T12:00:00Z",
    "data": [
        {
            "month": _MONTH,
            "jobs": 10,
            "users": 2,
            "cpu_hours": 120.0,
            "gpu_hours": 0,
            "completed": 8,
            "failed": 2,
            "cpu_only_alloc_hours": 100.0,
            "cpu_only_used_hours": 50.0,
        }
    ],
}

_BY_USER = {
    "data": [
        {
            "username": "member",
            "jobs": 10,
            "cpu_hours": 120.0,
            "completed": 8,
            "failed": 2,
            "cpu_only_alloc_hours": 100.0,
            "cpu_only_used_hours": 50.0,
            "median_time_efficiency": 0.25,
        }
    ]
}


def _fake_get(path, **params):
    return _BY_USER if path.endswith("/by-user") else _MONTHLY


@pytest.fixture
def stub_api(settings):
    """Enable the project usage flag and stub the API and the portal's SU
    lookup."""
    settings.FLAGS = {
        **settings.FLAGS,
        "PROJECT_USAGE_ENABLED": [{"condition": "boolean", "value": True}],
    }
    settings.ANALYTICS_API_URL = "http://analytics.invalid"
    settings.ANALYTICS_API_KEY = "test-key"
    with (
        patch.object(analytics_api, "get", side_effect=_fake_get) as mock_get,
        patch(
            "coldfront.plugins.analytics.views.project_service_units",
            return_value={"status": "N/A"},
        ),
    ):
        yield mock_get


def _get(user, project, **params):
    client = Client()
    client.force_login(user)
    return client.get(reverse("analytics:project-usage", args=[project.pk]), params)


def _paths(mock_get):
    return [call.args[0] for call in mock_get.call_args_list]


@pytest.mark.component
class TestProjectUsageView:
    def test_anonymous_redirected_whether_or_not_project_exists(
        self, stub_api, usage_project
    ):
        project, _ = usage_project
        for pk in (project.pk, project.pk + 1000):
            url = reverse("analytics:project-usage", args=[pk])
            response = Client().get(url)
            assert response.status_code == 302
            assert "login" in response.url.lower()

    def test_zero_allowance_hides_share(self, stub_api, usage_project):
        project, users = usage_project
        units = {
            "allowance": 0,
            "used": 0,
            "used_pct": None,
            "start": None,
            "end": None,
        }
        with patch(
            "coldfront.plugins.analytics.views.project_service_units",
            return_value=units,
        ):
            response = _get(users["member"], project)
        assert response.status_code == 200
        assert "None%" not in response.content.decode()

    def test_outsider_gets_403(self, stub_api, usage_project):
        project, users = usage_project
        assert _get(users["outsider"], project).status_code == 403
        stub_api.assert_not_called()

    def test_member_gets_totals_without_member_figures(self, stub_api, usage_project):
        project, users = usage_project
        response = _get(users["member"], project)
        assert response.status_code == 200
        assert _paths(stub_api) == ["/v1/projects/pc_usage/usage/monthly"]
        assert response.context["can_see_members"] is False
        assert response.context["members"] == []
        assert response.context["totals"]["cpu_hours"] == 120.0
        assert response.context["cpu_efficiency_pct"] == 50

    def test_pi_gets_member_figures(self, stub_api, usage_project):
        project, users = usage_project
        response = _get(users["pi"], project)
        assert response.status_code == 200
        assert sorted(_paths(stub_api)) == [
            "/v1/projects/pc_usage/usage/by-user",
            "/v1/projects/pc_usage/usage/monthly",
        ]
        [member] = response.context["members"]
        assert member["username"] == "member"
        assert member["share"] == 100
        assert member["cpu_efficiency"] == 50
        assert member["time_use"] == 25
        assert (
            member["failed_pct"],
            member["timeout_pct"],
            member["out_of_memory_pct"],
        ) == (20, 0, 0)

    @pytest.mark.parametrize("preempted, shown", [(0, False), (1, True)])
    def test_preempted_column_only_when_a_member_was_preempted(
        self, stub_api, usage_project, preempted, shown
    ):
        project, users = usage_project
        row = {**_BY_USER["data"][0], "preempted": preempted}
        stub_api.side_effect = lambda path, **params: (
            {"data": [row]} if path.endswith("/by-user") else _MONTHLY
        )
        response = _get(users["pi"], project)
        assert response.context["show_preempted"] is shown
        # The monthly table always has the column; the member table only when shown.
        headers = response.content.decode().count(
            '<th class="text-right">Preempted</th>'
        )
        assert headers == (2 if shown else 1)

    def test_small_nonzero_share_is_not_zero(self, stub_api, usage_project):
        project, users = usage_project
        row = {**_BY_USER["data"][0], "jobs": 500, "preempted": 1}
        stub_api.side_effect = lambda path, **params: (
            {"data": [row]} if path.endswith("/by-user") else _MONTHLY
        )
        response = _get(users["pi"], project)
        [member] = response.context["members"]
        assert member["preempted_pct"] == "<1"
        assert member["timeout_pct"] == 0

    def test_api_unavailable_shows_message(self, stub_api, usage_project):
        project, users = usage_project
        stub_api.side_effect = analytics_api.ApiUnavailable("down")
        response = _get(users["member"], project)
        assert response.status_code == 200
        assert "temporarily unavailable" in response.context["error"]

    def test_flag_off_returns_404(self, stub_api, usage_project, settings):
        settings.FLAGS = {
            **settings.FLAGS,
            "PROJECT_USAGE_ENABLED": [{"condition": "boolean", "value": False}],
        }
        project, users = usage_project
        assert _get(users["member"], project).status_code == 404
        stub_api.assert_not_called()

    @pytest.mark.parametrize("months, expected", [("24", 24), ("99", 12), ("x", 12)])
    def test_months_window(self, stub_api, usage_project, months, expected):
        project, users = usage_project
        response = _get(users["member"], project, months=months)
        assert response.context["months_n"] == expected
        assert stub_api.call_args.kwargs["months"] == expected


@pytest.mark.component
class TestProjectDetailUsageButton:
    @pytest.mark.parametrize("enabled", [True, False])
    def test_button_follows_flag(self, usage_project, settings, enabled):
        settings.FLAGS = {
            **settings.FLAGS,
            "PROJECT_USAGE_ENABLED": [{"condition": "boolean", "value": enabled}],
        }
        project, users = usage_project
        client = Client()
        client.force_login(users["member"])
        response = client.get(reverse("project-detail", args=[project.pk]))
        assert response.status_code == 200
        usage_url = f"/analytics/projects/{project.pk}/usage/"
        assert (usage_url in response.content.decode()) is enabled
