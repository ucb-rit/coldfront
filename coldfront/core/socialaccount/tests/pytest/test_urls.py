"""Component tests for the allauth.socialaccount views that the project
routes in coldfront.core.socialaccount.urls, and for the CILogon provider
views.

Each view is rendered here to catch errors introduced by allauth
upgrades, such as NoReverseMatch errors from allauth reversing URL names
that the project does not otherwise route (e.g., "account_login"), or
templates that fall back to allauth's own layout instead of the
portal's.
"""

from copy import deepcopy

from django.urls import reverse
import pytest


@pytest.fixture
def sso_enabled(settings):
    """Enable the SSO_ENABLED flag, which guards the routed views."""
    flags = deepcopy(settings.FLAGS)
    flags["SSO_ENABLED"] = [{"condition": "boolean", "value": True}]
    settings.FLAGS = flags


def assert_uses_portal_layout(response):
    """Assert that the response was rendered with the portal's base
    template, rather than allauth's."""
    template_names = [t.name for t in response.templates]
    assert "common/base.html" in template_names
    assert "allauth/layouts/base.html" not in template_names


@pytest.mark.component
class TestLoginCancelledView:
    """Tests for the "socialaccount_login_cancelled" view, which users
    reach by backing out of a CILogon login."""

    def test_get_renders(self, client, db, sso_enabled):
        response = client.get(reverse("socialaccount_login_cancelled"))
        assert response.status_code == 200
        assert_uses_portal_layout(response)


@pytest.mark.component
class TestCILogonLoginView:
    """Tests for the "cilogon_login" view, which renders a confirmation
    page on GET (e.g., when the URL is accessed directly during
    maintenance)."""

    def test_get_renders(self, client, db):
        response = client.get(reverse("cilogon_login"))
        assert response.status_code == 200
        assert_uses_portal_layout(response)


@pytest.mark.component
class TestCILogonCallbackView:
    """Tests for the "cilogon_callback" view."""

    def test_invalid_state_renders_authentication_error(self, client, db):
        response = client.get(reverse("cilogon_callback"), {"state": "invalid"})
        assert response.status_code == 401
        assert b"Login Failure" in response.content
        assert_uses_portal_layout(response)
