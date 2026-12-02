"""Shared pytest fixtures for cluster status plugin tests."""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
import pytest

from coldfront.core.project.models import (
    Project,
    ProjectStatusChoice,
    ProjectUser,
    ProjectUserRoleChoice,
    ProjectUserStatusChoice,
)

User = get_user_model()


def pytest_configure(config):
    """Ensure the cluster status plugin is in INSTALLED_APPS for tests.

    Must run before Django setup so the conditional URL include in
    coldfront/config/urls.py picks up the plugin.
    """
    from django.conf import settings

    plugin_app = "coldfront.plugins.cluster_status"
    if plugin_app not in settings.INSTALLED_APPS:
        settings.INSTALLED_APPS = [*list(settings.INSTALLED_APPS), plugin_app]


@pytest.fixture
def cluster_status_viewers_group(db):
    group, _ = Group.objects.get_or_create(name="cluster_status_viewers")
    return group


@pytest.fixture
def regular_user(db):
    """Authenticated user with no special privileges."""
    return User.objects.create_user(
        username="regular", email="regular@example.com", password="pass"
    )


@pytest.fixture
def cluster_status_viewer(db, cluster_status_viewers_group):
    user = User.objects.create_user(
        username="viewer", email="viewer@example.com", password="pass"
    )
    user.groups.add(cluster_status_viewers_group)
    return user


@pytest.fixture
def staff_user(db):
    return User.objects.create_user(
        username="staff", email="staff@example.com", password="pass", is_staff=True
    )


@pytest.fixture
def superuser(db):
    return User.objects.create_superuser(
        username="admin", email="admin@example.com", password="pass"
    )


@pytest.fixture
def make_membership(db):
    """Return a function that adds ``user`` to a new project ``name`` with
    the given ProjectUser status."""
    project_status, _ = ProjectStatusChoice.objects.get_or_create(name="Active")
    role, _ = ProjectUserRoleChoice.objects.get_or_create(name="User")

    def _make(user, name, status="Active"):
        project = Project.objects.create(
            name=name,
            title=name,
            description="Test project description",
            status=project_status,
        )
        user_status, _ = ProjectUserStatusChoice.objects.get_or_create(name=status)
        return ProjectUser.objects.create(
            user=user, project=project, role=role, status=user_status
        )

    return _make
