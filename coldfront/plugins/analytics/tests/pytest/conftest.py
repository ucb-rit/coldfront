"""Shared pytest fixtures for analytics plugin tests."""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
import pytest

from coldfront.core.user.tests.utils import grant_user_cluster_access_under_test_project

User = get_user_model()


def pytest_configure(config):
    """Ensure the analytics plugin is in INSTALLED_APPS for tests.

    Must run before Django setup so the conditional URL include in
    coldfront/config/urls.py picks up the plugin.
    """
    from django.conf import settings

    plugin_app = "coldfront.plugins.analytics"
    if plugin_app not in settings.INSTALLED_APPS:
        settings.INSTALLED_APPS = [*list(settings.INSTALLED_APPS), plugin_app]


@pytest.fixture
def analytics_viewers_group(db):
    """Return (or create) the analytics_viewers Group."""
    group, _ = Group.objects.get_or_create(name="analytics_viewers")
    return group


@pytest.fixture
def regular_user(db):
    """Authenticated user with no special privileges and no cluster access."""
    return User.objects.create_user(
        username="regular",
        email="regular@example.com",
        password="pass",
    )


@pytest.fixture
def cluster_user(db):
    """User with an active cluster account and no other privileges."""
    user = User.objects.create_user(
        username="cluster",
        email="cluster@example.com",
        password="pass",
    )
    grant_user_cluster_access_under_test_project(user)
    return user


@pytest.fixture
def analytics_viewer(db, analytics_viewers_group):
    """User who is a member of the analytics_viewers group."""
    user = User.objects.create_user(
        username="viewer",
        email="viewer@example.com",
        password="pass",
    )
    user.groups.add(analytics_viewers_group)
    return user


@pytest.fixture
def staff_user(db):
    """User with is_staff=True."""
    return User.objects.create_user(
        username="staff",
        email="staff@example.com",
        password="pass",
        is_staff=True,
    )


@pytest.fixture
def superuser(db):
    """Superuser."""
    return User.objects.create_superuser(
        username="admin",
        email="admin@example.com",
        password="pass",
    )


@pytest.fixture
def usage_project(db):
    """A project with an active PI, manager and user, a member pending
    removal, a removed PI, and an outsider. Returns (project, users by role)."""
    from coldfront.core.project.models import (
        Project,
        ProjectStatusChoice,
        ProjectUser,
        ProjectUserRoleChoice,
        ProjectUserStatusChoice,
    )

    project = Project.objects.create(
        name="pc_usage",
        status=ProjectStatusChoice.objects.get(name="Active"),
        title="pc_usage",
        description="Description of pc_usage.",
    )
    members = {
        "pi": ("Principal Investigator", "Active"),
        "manager": ("Manager", "Active"),
        "member": ("User", "Active"),
        "leaving": ("User", "Pending - Remove"),
        "former_pi": ("Principal Investigator", "Removed"),
    }
    users = {}
    for username, (role, status) in members.items():
        user = User.objects.create_user(
            username=username, email=f"{username}@example.com", password="pass"
        )
        ProjectUser.objects.create(
            project=project,
            user=user,
            role=ProjectUserRoleChoice.objects.get(name=role),
            status=ProjectUserStatusChoice.objects.get(name=status),
        )
        users[username] = user
    users["outsider"] = User.objects.create_user(
        username="outsider", email="outsider@example.com", password="pass"
    )
    return project, users
