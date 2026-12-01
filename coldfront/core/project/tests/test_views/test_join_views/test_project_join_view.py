from http import HTTPStatus

from django.contrib.auth.models import User
from django.urls import reverse

from coldfront.core.project.models import (
    Project,
    ProjectStatusChoice,
    ProjectUser,
    ProjectUserJoinRequest,
    ProjectUserRoleChoice,
    ProjectUserStatusChoice,
)
from coldfront.core.utils.tests.test_base import TestBase


class TestProjectJoinView(TestBase):
    """A class for testing ProjectJoinView."""

    def setUp(self):
        """Set up test data."""
        super().setUp()
        self.create_test_user()
        self.sign_user_access_agreement(self.user)
        self.client.login(username=self.user.username, password=self.password)

    @staticmethod
    def project_join_url(pk):
        """Return the URL for joining the Project with the given primary
        key."""
        return reverse("project-join", kwargs={"pk": pk})

    def test_new_archived_inactive_projects_not_joinable(self):
        """Test that Projects with the 'Inactive', 'Archived', or 'New' status
        cannot be joined."""
        statuses = ["Inactive", "Archived", "New"]
        for status in statuses:
            name = f"{status.lower()}_project"
            status_obj = ProjectStatusChoice.objects.get(name=status)
            project = Project.objects.create(name=name, title=name, status=status_obj)

            url = self.project_join_url(project.pk)
            data = {
                "reason": "This is a test reason for joining the project.",
            }
            response = self.client.post(url, data)

            expected = f"Project {name} is {status}, and may not be joined."
            messages = list(response.context["messages"])
            self.assertEqual(len(messages), 1)
            actual = messages[0].message
            self.assertEqual(expected, actual)

    def test_full_name_required(self):
        """Test that a User who has not set both a first and last name
        cannot request to join a Project."""
        pi = User.objects.create(
            email="pi@@lbl.gov", first_name="PI", last_name="User", username="pi"
        )
        project0 = self.create_active_project_with_pi("project0", pi)

        for first_name, last_name in [("", "User"), ("Test", ""), ("", "")]:
            self.user.first_name = first_name
            self.user.last_name = last_name
            self.user.save()

            url = self.project_join_url(project0.pk)
            data = {"reason": "This is a test reason for joining the project."}
            response = self.client.post(url, data)

            self.assertEqual(response.status_code, HTTPStatus.FORBIDDEN)
            messages = self.get_message_strings(response)
            self.assertTrue(any("first and last name" in m for m in messages))
            # The message should link to the profile update form.
            self.assertContains(
                response,
                f'<a href="{reverse("user-profile-update")}">',
                status_code=HTTPStatus.FORBIDDEN,
            )
            self.assertFalse(
                ProjectUser.objects.filter(user=self.user, project=project0).exists()
            )

    def test_host_user(self):
        """Test that ProjectJoinView sets the host user in
        ProjectUserJoinRequest if a host user is passed."""
        # Create PI to set as host user.
        pi = User.objects.create(
            email="pi@@lbl.gov", first_name="PI", last_name="User", username="pi"
        )
        pi.set_password(self.password)
        pi.save()

        # Create test project.
        active_status = ProjectStatusChoice.objects.get(name="Active")
        project0 = Project.objects.create(
            name="project0", title="project0", status=active_status
        )
        ProjectUser.objects.create(
            project=project0,
            user=pi,
            status=ProjectUserStatusChoice.objects.get(name="Active"),
            role=ProjectUserRoleChoice.objects.get(name="Principal Investigator"),
        )

        url = self.project_join_url(project0.pk)
        data = {
            "reason": "This is a test reason for joining the project with a host.",
            "host_user": "pi",
        }
        self.client.post(url, data)

        join_request = ProjectUserJoinRequest.objects.filter(
            project_user__user=self.user, project_user__project=project0
        )
        self.assertTrue(join_request.exists())
        self.assertEqual(join_request.first().host_user, pi)
        self.assertEqual(join_request.first().reason, data["reason"])

    def test_no_host_user(self):
        """Test that ProjectJoinView does not set the host user in
        ProjectUserJoinRequest if a host user is not passed."""
        # Create PI to set as host user.
        pi = User.objects.create(
            email="pi@@lbl.gov", first_name="PI", last_name="User", username="pi"
        )
        pi.set_password(self.password)
        pi.save()

        # Create test project.
        project0 = self.create_active_project_with_pi("project0", pi)

        url = self.project_join_url(project0.pk)
        data = {"reason": "This is a test reason for joining the project with a host."}
        self.client.post(url, data)

        join_request = ProjectUserJoinRequest.objects.filter(
            project_user__user=self.user, project_user__project=project0
        )
        self.assertTrue(join_request.exists())
        self.assertIsNone(join_request.first().host_user)
        self.assertEqual(join_request.first().reason, data["reason"])

    # TODO
