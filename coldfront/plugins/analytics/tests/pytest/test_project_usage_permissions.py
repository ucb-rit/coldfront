"""Tests for who may see a project's usage, and its usage per member."""

from django.contrib.auth.models import AnonymousUser
import pytest

from coldfront.plugins.analytics.permissions import (
    user_can_view_project_member_usage,
    user_can_view_project_usage,
)


@pytest.mark.component
class TestProjectUsagePermissions:
    @pytest.mark.parametrize(
        "username, usage, member_usage",
        [
            ("pi", True, True),
            ("manager", True, True),
            ("member", True, False),
            ("leaving", True, False),
            ("former_pi", False, False),
            ("outsider", False, False),
        ],
    )
    def test_project_roles(self, usage_project, username, usage, member_usage):
        project, users = usage_project
        user = users[username]
        assert user_can_view_project_usage(user, project) is usage
        assert user_can_view_project_member_usage(user, project) is member_usage

    def test_superuser_sees_both(self, usage_project, superuser):
        project, _ = usage_project
        assert user_can_view_project_usage(superuser, project) is True
        assert user_can_view_project_member_usage(superuser, project) is True

    def test_anonymous_sees_neither(self, usage_project):
        project, _ = usage_project
        assert user_can_view_project_usage(AnonymousUser(), project) is False
        assert user_can_view_project_member_usage(AnonymousUser(), project) is False
