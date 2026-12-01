from django.urls import reverse
from django.utils import timezone

from coldfront.core.utils.tests.test_base import TestBase


class TestHomeBase(TestBase):
    """A base class for testing functionality on the home view."""

    def setUp(self):
        """Set up test data."""
        super().setUp()
        self.create_test_user()
        self.client.login(username=self.user.username, password=self.password)


class TestHomeFullName(TestHomeBase):
    """A class for testing how the home view treats Users who have not
    set both a first and last name."""

    def setUp(self):
        """Set up test data."""
        super().setUp()
        self.user.userprofile.access_agreement_signed_date = timezone.now()
        self.user.userprofile.save()

    def test_full_name_missing(self):
        """Test that a User who has not set both a first and last name
        sees a banner, and cannot create or browse Projects to join."""
        for first_name, last_name in [("", "User"), ("Test", " \t"), ("", "")]:
            self.user.first_name = first_name
            self.user.last_name = last_name
            self.user.save()

            response = self.client.get(reverse("home"))

            self.assertContains(response, "you must first set your first and last")
            self.assertNotContains(response, reverse("project-join-list"))
            self.assertNotContains(response, reverse("project-request"))
            self.assertContains(
                response, "Set your first and last name first.", count=2
            )

    def test_full_name_set(self):
        """Test that a User who has set both a first and last name sees
        no banner, and can create or browse Projects to join."""
        response = self.client.get(reverse("home"))

        self.assertNotContains(response, "you must first set your first and last")
        self.assertContains(response, reverse("project-join-list"))
        self.assertContains(response, reverse("project-request"))
