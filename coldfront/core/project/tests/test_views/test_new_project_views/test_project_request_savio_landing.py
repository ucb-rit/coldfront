from copy import deepcopy
from http import HTTPStatus

from django.conf import settings
from django.test import override_settings
from django.urls import reverse

from coldfront.core.resource.utils_.allowance_utils.computing_allowance import (
    ComputingAllowance,
)
from coldfront.core.resource.utils_.allowance_utils.interface import (
    ComputingAllowanceInterface,
)
from coldfront.core.utils.tests.test_base import TestBase


class TestProjectRequestSavioLanding(TestBase):
    """A class for testing the landing view for requesting a new/pooled
    Savio project."""

    def setUp(self):
        """Set up test data."""
        super().setUp()
        self.create_test_user()
        self.sign_user_access_agreement(self.user)
        self.client.login(username=self.user.username, password=self.password)

    @staticmethod
    def view_url():
        """Return the URL for the landing view."""
        return reverse("project-request-landing")

    def test_next_allowance_year_alert_appears_conditionally(self):
        """Test that an alert, which notes that requests for the next
        allowance year are available, only appears when a particular
        feature flag is enabled."""
        flag_name = "ALLOCATION_RENEWAL_FOR_NEXT_PERIOD_REQUESTABLE"

        allowance_short_names = []
        computing_allowance_interface = ComputingAllowanceInterface()
        for allowance in computing_allowance_interface.allowances():
            if ComputingAllowance(allowance).is_yearly():
                short_name = computing_allowance_interface.name_short_from_name(
                    allowance.name
                )
                allowance_short_names.append(f"{short_name}s")
        allowance_short_names.sort()

        alert_text = (
            f"The allowance year for {', '.join(allowance_short_names)} is ending soon"
        )

        flags_enabled = deepcopy(settings.FLAGS)
        flags_enabled[flag_name] = [{"condition": "boolean", "value": True}]
        with override_settings(FLAGS=flags_enabled):
            url = self.view_url()
            response = self.client.get(url)
            self.assertContains(response, alert_text)

        flags_disabled = deepcopy(settings.FLAGS)
        flags_disabled.pop(flag_name)
        with override_settings(FLAGS=flags_disabled):
            url = self.view_url()
            response = self.client.get(url)
            self.assertNotContains(response, alert_text)

    def test_full_name_required(self):
        """Test that a User who has not set both a first and last name
        cannot access the landing view or the request wizard."""
        self.user.last_name = ""
        self.user.save()

        for url in (self.view_url(), reverse("new-project-request")):
            response = self.client.get(url)
            self.assertEqual(response.status_code, HTTPStatus.FORBIDDEN)
            messages = self.get_message_strings(response)
            self.assertTrue(
                any("first and last name" in m and "create" in m for m in messages)
            )
