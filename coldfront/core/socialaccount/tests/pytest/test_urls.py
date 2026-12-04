"""Component tests for the subset of allauth.socialaccount views that the
project routes in coldfront.core.socialaccount.urls.

allauth views may reverse allauth URL names that the project does not
otherwise route (e.g., "account_login"), so each routed view is rendered
here to catch NoReverseMatch errors introduced by allauth upgrades.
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


@pytest.mark.component
class TestLoginCancelledView:
    """Tests for the "socialaccount_login_cancelled" view, which users
    reach by backing out of a CILogon login."""

    def test_get_renders(self, client, db, sso_enabled):
        response = client.get(reverse("socialaccount_login_cancelled"))
        assert response.status_code == 200
