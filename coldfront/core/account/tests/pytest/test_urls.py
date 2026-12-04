"""Component tests for the subset of allauth.account views that the
project routes in coldfront.core.account.urls.

allauth views may reverse allauth URL names that the project does not
otherwise route (e.g., "account_login"), so each routed view is rendered
here to catch NoReverseMatch errors introduced by allauth upgrades.
"""

from allauth.account.models import EmailAddress, EmailConfirmationHMAC
from django.conf import settings
from django.contrib.auth import get_user_model
from django.urls import reverse
import pytest

User = get_user_model()


@pytest.fixture
def unverified_email_address(db):
    """Return an unverified EmailAddress for a new active User."""
    user = User.objects.create(
        username="user", email="user@email.com", first_name="First", last_name="Last"
    )
    return EmailAddress.objects.create(
        user=user, email=user.email, verified=False, primary=True
    )


@pytest.mark.component
class TestAccountLogin:
    """Tests for the "account_login" URL, which allauth reverses."""

    def test_redirects_to_login_url(self, client):
        response = client.get(reverse("account_login"))
        assert response.status_code == 302
        assert response.url == settings.LOGIN_URL


@pytest.mark.component
class TestConfirmEmailView:
    """Tests for the "account_confirm_email" view, which users reach by
    clicking on email verification links (e.g., those sent by
    LoginActivityVerifier)."""

    def test_get_valid_key_renders_confirmation_form(
        self, client, unverified_email_address
    ):
        key = EmailConfirmationHMAC(unverified_email_address).key
        response = client.get(reverse("account_confirm_email", args=[key]))
        assert response.status_code == 200
        assert b"Please confirm that" in response.content

    def test_get_invalid_key_renders_invalid_message(self, client, db):
        response = client.get(reverse("account_confirm_email", args=["invalid"]))
        assert response.status_code == 200
        assert b"expired or is invalid" in response.content

    def test_post_valid_key_verifies_address(self, client, unverified_email_address):
        key = EmailConfirmationHMAC(unverified_email_address).key
        response = client.post(reverse("account_confirm_email", args=[key]))
        assert response.status_code == 302
        assert response.url == settings.LOGIN_URL
        unverified_email_address.refresh_from_db()
        assert unverified_email_address.verified


@pytest.mark.component
class TestOtherRoutedAccountViews:
    """Tests that the remaining routed allauth.account views render."""

    @pytest.mark.parametrize(
        "url_name", ["account_email_verification_sent", "account_inactive"]
    )
    def test_get_renders(self, client, db, url_name):
        response = client.get(reverse(url_name))
        assert response.status_code == 200
