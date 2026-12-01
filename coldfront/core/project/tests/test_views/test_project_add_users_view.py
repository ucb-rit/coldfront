from http import HTTPStatus

from django.conf import settings
from django.contrib.auth.models import User
from django.urls import reverse

from coldfront.api.statistics.utils import create_project_allocation
from coldfront.core.allocation.models import (
    AllocationAttribute,
    AllocationAttributeType,
)
from coldfront.core.billing.models import BillingActivity, BillingProject
from coldfront.core.project.models import ProjectUser, ProjectUserRoleChoice
from coldfront.core.user.models import UserProfile
from coldfront.core.utils.tests.test_base import (
    LRCTestBase,
    TestBase,
    enable_deployment,
)


class TestProjectAddUsersViewMixin:
    """A mixin for testing view functionality common to both
    deployments."""

    def setUp(self):
        """Set up test data."""
        super().setUp()
        self.create_test_user()
        self.sign_user_access_agreement(self.user)

        # Create a PI.
        self.pi = User.objects.create(username="pi0", email="pi0@lbl.gov")
        self.pi.set_password(self.password)
        self.pi.save()
        user_profile = UserProfile.objects.get(user=self.pi)
        user_profile.is_pi = True
        user_profile.save()

        self.project0 = self.create_active_project_with_pi("fc_project0", self.pi)
        self.allocation0 = create_project_allocation(
            self.project0, settings.ALLOCATION_MIN
        ).allocation

    @staticmethod
    def add_users_url(project):
        """Return the URL for the view for adding users to the given
        Project."""
        return reverse("project-add-users", kwargs={"pk": project.pk})


class TestBRCProjectAddUsersView(TestProjectAddUsersViewMixin, TestBase):
    """A class for testing ProjectAddUsersView on the BRC deployment."""

    @enable_deployment("BRC")
    def setUp(self):
        """Set up test data."""
        super().setUp()

    @enable_deployment("BRC")
    def test_full_name_required(self):
        """Test that a User who has not set both a first and last name
        cannot be selected in search results or added to the Project."""
        self.user.last_name = ""
        self.user.save()

        self.client.login(username=self.pi.username, password=self.password)
        search_data = {"q": self.user.username, "search_by": "username_only"}

        # The User should be listed, but not be selectable.
        url = reverse(
            "project-add-users-search-results", kwargs={"pk": self.project0.pk}
        )
        response = self.client.post(url, search_data)
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, self.user.username)
        self.assertNotContains(response, 'name="userform-0-selected"')
        self.assertContains(response, "Missing")

        # A POST selecting the User anyway should not add them.
        role = ProjectUserRoleChoice.objects.get(name="User")
        data = {
            **search_data,
            "userform-TOTAL_FORMS": "1",
            "userform-INITIAL_FORMS": "1",
            "userform-MIN_NUM_FORMS": "0",
            "userform-MAX_NUM_FORMS": "1",
            "userform-0-selected": "on",
            "userform-0-role": str(role.pk),
        }
        response = self.client.post(self.add_users_url(self.project0), data)
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        self.assertFalse(
            ProjectUser.objects.filter(user=self.user, project=self.project0).exists()
        )
        messages = self.get_message_strings(response)
        self.assertTrue(
            any(
                "has not set their first and last name" in m and self.user.username in m
                for m in messages
            )
        )

        # Once the name is set, the same POST should add them.
        self.user.last_name = "User"
        self.user.save()
        response = self.client.post(self.add_users_url(self.project0), data)
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        self.assertTrue(
            ProjectUser.objects.filter(
                user=self.user, project=self.project0, status__name="Active"
            ).exists()
        )

    # TODO


class TestLRCProjectAddUsersView(TestProjectAddUsersViewMixin, LRCTestBase):
    """A class for testing ProjectAddUsersView on the LRC deployment."""

    @enable_deployment("LRC")
    def setUp(self):
        """Set up test data."""
        super().setUp()

        # Rename the Project.
        self.project0.name = "pc_project0"
        self.project0.save()

        # Set a billing ID for the Project.
        billing_project0 = BillingProject.objects.create(identifier="123456")
        self.billing_activity0 = BillingActivity.objects.create(
            billing_project=billing_project0, identifier="789"
        )
        allocation_attribute_type = AllocationAttributeType.objects.get(
            name="Billing Activity"
        )
        self.billing_attribute = AllocationAttribute.objects.create(
            allocation_attribute_type=allocation_attribute_type,
            allocation=self.allocation0,
            value=str(self.billing_activity0.pk),
        )

    @enable_deployment("LRC")
    def test_post_disallowed_if_project_missing_billing_activity(self):
        """Test that, if the Project does not have a default billing ID,
        POST requests are disallowed."""

        def assert_post_disallowed():
            """Assert that a POST request is disallowed."""
            self.client.login(username=self.pi, password=self.password)
            url = self.add_users_url(self.project0)
            response = self.client.post(url, {})
            self.assertEqual(response.status_code, HTTPStatus.FOUND)
            # An error message should be propagated to the user.
            messages = self.get_message_strings(response)
            self.assertGreater(len(messages), 0)
            message = messages[-1]
            self.assertIn("does not have a LBL Project ID", message)
            self.assertIn("cannot add users", message)

        # Set the Attribute to store an invalid BillingActivity primary key.
        self.billing_attribute.value = str(BillingActivity.objects.count() + 1)
        self.billing_attribute.save()

        assert_post_disallowed()

        # Set the Attribute to store an empty value.
        self.billing_attribute.value = "    "
        self.billing_attribute.save()

        assert_post_disallowed()

        # Delete the Attribute.
        self.billing_attribute.delete()

        assert_post_disallowed()

    # TODO
