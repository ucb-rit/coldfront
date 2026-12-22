from decimal import Decimal
from http import HTTPStatus
import os

from django.conf import settings
from django.contrib.auth.models import User
from django.core import mail
from django.test import override_settings
from django.urls import reverse
from flags.state import enable_flag
from iso8601 import iso8601

from coldfront.api.statistics.utils import (
    create_project_allocation,
    create_user_project_allocation,
)
from coldfront.core.allocation.models import (
    Allocation,
    AllocationAttribute,
    AllocationAttributeType,
    SecureDirRequest,
    SecureDirRequestStatusChoice,
)
from coldfront.core.allocation.utils_.secure_dir_utils.new_directory import (
    SECURE_DIRECTORY_NAME_PREFIX,
    get_default_secure_dir_paths,
)
from coldfront.core.project.models import (
    Project,
    ProjectStatusChoice,
    ProjectUser,
    ProjectUserRoleChoice,
    ProjectUserStatusChoice,
)
from coldfront.core.resource.models import Resource
from coldfront.core.user.models import UserProfile
from coldfront.core.utils.common import utc_now_offset_aware
from coldfront.core.utils.tests.test_base import TestBase


class TestSecureDirRequestBase(TestBase):
    """A base testing class for secure directory manage user requests."""

    def setUp(self):
        """Set up test data."""
        enable_flag("SECURE_DIRS_REQUESTABLE")
        super().setUp()

        # Create two PIs.
        for i in range(2):
            pi = User.objects.create(username=f"pi{i}", email=f"pi{i}@nonexistent.com")
            user_profile = UserProfile.objects.get(user=pi)
            user_profile.is_pi = True
            user_profile.save()
            setattr(self, f"pi{i}", pi)

        # Create two Users.
        for i in range(2):
            user = User.objects.create(
                username=f"user{i}", email=f"user{i}@nonexistent.com"
            )
            user_profile = UserProfile.objects.get(user=user)
            user_profile.cluster_uid = f"{i}"
            user_profile.save()
            setattr(self, f"user{i}", user)
            setattr(self, f"user_profile{i}", user_profile)

        # Create Projects and associate Users with them.
        project_status = ProjectStatusChoice.objects.get(name="Active")
        project_user_status = ProjectUserStatusChoice.objects.get(name="Active")
        user_role = ProjectUserRoleChoice.objects.get(name="User")
        manager_role = ProjectUserRoleChoice.objects.get(name="Manager")
        pi_role = ProjectUserRoleChoice.objects.get(name="Principal Investigator")
        for i in range(2):
            # Create a Project and ProjectUsers.
            project = Project.objects.create(
                name=f"fc_project{i}", status=project_status
            )
            setattr(self, f"project{i}", project)
            for j in range(2):
                non_pi_role = manager_role if j % 2 == 0 else user_role
                ProjectUser.objects.create(
                    user=getattr(self, f"user{j}"),
                    project=project,
                    role=non_pi_role,
                    status=project_user_status,
                )
                ProjectUser.objects.create(
                    user=getattr(self, f"pi{j}"),
                    project=project,
                    role=pi_role,
                    status=project_user_status,
                    enable_notifications=True,
                )

            # Create a compute allocation for the Project.
            allocation = Decimal(f"{i + 1}000.00")
            create_project_allocation(project, allocation)

            # Create a compute allocation for each User on the Project.
            for j in range(2):
                create_user_project_allocation(
                    getattr(self, f"user{j}"), project, allocation / 2
                )

        # Create superuser
        self.admin = User.objects.create(username="admin")
        self.admin.is_superuser = True
        self.admin.save()

        # Create staff user
        self.staff = User.objects.create(
            username="staff", email="staff@nonexistent.com", is_staff=True
        )

        self.password = "password"
        for user in User.objects.all():
            self.sign_user_access_agreement(user)
            user.set_password(self.password)
            user.save()


class TestSecureDirRequestWizard(TestSecureDirRequestBase):
    """A class for testing SecureDirRequestWizard."""

    def setUp(self):
        """Set up test data."""
        super().setUp()
        self.url = "secure-dir-request"

    @staticmethod
    def get_form_data(pi_project_user_pk):
        """Generates valid form data for SecureDirRequestWizard. Select
        the PI ProjectUser with the given primary key."""
        view_name = "secure_dir_request_wizard"
        current_step_key = f"{view_name}-current_step"
        pi_selection_form_data = {
            "0-pi": pi_project_user_pk,
            current_step_key: "0",
        }
        data_description_form_data = {
            "1-department": "Dept. of Testing",
            "1-data_description": "a" * 20,
            "1-rdm_consultation": True,
            current_step_key: "1",
        }
        rdm_consultation_form_data = {
            "2-rdm_consultants": "Tom and Jerry",
            current_step_key: "2",
        }
        directory_name_data = {
            "3-directory_name": "test_dir",
            current_step_key: "3",
        }
        form_data = [
            pi_selection_form_data,
            data_description_form_data,
            rdm_consultation_form_data,
            directory_name_data,
        ]

        return form_data

    def test_access(self):
        url = reverse(self.url, kwargs={"pk": self.project1.pk})
        self.assert_has_access(url, self.admin, True)
        self.assert_has_access(url, self.pi0, True)
        self.assert_has_access(url, self.pi1, True)
        # user0 is a manager of project1.
        self.assert_has_access(url, self.user0, True)
        # user1 is a regular user of project1.
        self.assert_has_access(url, self.user1, False)

    def test_post_creates_request(self):
        """Test that a POST request creates a SecureDirRequest."""
        self.assertEqual(SecureDirRequest.objects.count(), 0)

        pre_time = utc_now_offset_aware()

        pi_project_user_pk = ProjectUser.objects.get(
            project=self.project1, user=self.pi0
        ).pk
        form_data = self.get_form_data(pi_project_user_pk)

        self.client.login(username=self.pi0.username, password=self.password)
        url = reverse(self.url, kwargs={"pk": self.project1.pk})

        for i, data in enumerate(form_data):
            response = self.client.post(url, data)
            if i == len(form_data) - 1:
                self.assertRedirects(response, reverse("home"))

            else:
                self.assertEqual(response.status_code, HTTPStatus.OK)

        requests = SecureDirRequest.objects.all()
        self.assertEqual(requests.count(), 1)

        request = requests.first()
        self.assertEqual(request.requester, self.pi0)
        self.assertEqual(request.pi, self.pi0)
        self.assertEqual(request.data_description, form_data[1]["1-data_description"])
        self.assertEqual(request.rdm_consultation, form_data[2]["2-rdm_consultants"])
        self.assertEqual(
            request.directory_name, f"pl1_{form_data[3]['3-directory_name']}"
        )
        self.assertEqual(request.project, self.project1)
        self.assertTrue(pre_time < request.request_time < utc_now_offset_aware())
        self.assertTrue(request.completion_time is None)
        self.assertEqual(request.status.name, "Under Review")

    @override_settings(
        EMAIL_ADMIN_NOTIFICATION_RECIPIENTS={
            "secure_directory_requests": {"created": ["admin@example.com"]}
        }
    )
    def test_emails_sent(self):
        """Test that a POST request sends the correct emails."""

        pi_project_user_pk = ProjectUser.objects.get(
            project=self.project1, user=self.pi0
        ).pk
        form_data = self.get_form_data(pi_project_user_pk)

        self.client.login(username=self.user0.username, password=self.password)
        url = reverse(self.url, kwargs={"pk": self.project1.pk})
        for i, data in enumerate(form_data):
            response = self.client.post(url, data)
            if i == len(form_data) - 1:
                self.assertRedirects(response, reverse("home"))
            else:
                self.assertEqual(response.status_code, HTTPStatus.OK)

        # Test that the correct emails are sent.
        pi0_email = self.pi0.email
        pi_email_body = [
            (
                f"{self.user0.first_name} {self.user0.last_name} "
                f"({self.user0.email}) has made a request to create a new secure "
                f"directory under project {self.project1.name}, with you as the "
                f"Principal Investigator (PI)"
            ),
            "view the details of the request",
            "would like to prevent this",
        ]
        admin_email = "admin@example.com"
        admin_email_body = [
            (
                f"There is a new secure directory request for project "
                f"{self.project1.name} under PI {self.pi0.first_name} "
                f"{self.pi0.last_name} ({self.pi0.email}) requested by "
                f"{self.user0.first_name} {self.user0.last_name} "
                f"({self.user0.email})."
            ),
            "Please review the request here:",
        ]

        self.assertEqual(2, len(mail.outbox))
        pi_message, admin_message = None, None
        for email in mail.outbox:
            self.assertEqual(settings.EMAIL_SENDER, email.from_email)
            self.assertEqual(len(email.to), 1)
            recipient = email.to[0]
            if recipient == pi0_email:
                pi_message = email
            elif recipient == admin_email:
                admin_message = email

        self.assertTrue(pi_message)
        for section in pi_email_body:
            self.assertIn(section, pi_message.body)

        self.assertTrue(admin_message)
        for section in admin_email_body:
            self.assertIn(section, admin_message.body)

    def _post_until_directory_name_step(self):
        """Log in as a PI, POST the steps before the directory name step,
        and return the response, which renders that step."""
        pi_project_user_pk = ProjectUser.objects.get(
            project=self.project1, user=self.pi0
        ).pk
        form_data = self.get_form_data(pi_project_user_pk)
        self.client.login(username=self.pi0.username, password=self.password)
        url = reverse(self.url, kwargs={"pk": self.project1.pk})
        for data in form_data[:-1]:
            response = self.client.post(url, data)
            self.assertEqual(response.status_code, HTTPStatus.OK)
        return response, form_data[-1]

    def test_directory_name_step_renders_prefix_and_paths(self):
        """Test that the directory name step displays the prefix as fixed
        text before a single-line input, and the resulting paths."""
        response, _ = self._post_until_directory_name_step()
        groups_path, scratch_path = get_default_secure_dir_paths()
        self.assertContains(
            response,
            f'<span class="input-group-text">{SECURE_DIRECTORY_NAME_PREFIX}</span>',
            html=True,
        )
        self.assertContains(response, 'type="text" name="3-directory_name"')
        self.assertNotContains(response, "<textarea")
        self.assertNotContains(response, "you would provide")
        self.assertContains(
            response,
            "Please provide a name for your secure directories. You will receive "
            "a groups directory and a scratch directory, both with this name.",
        )
        self.assertContains(response, "Directory name")
        self.assertContains(
            response, "Lowercase letters, numbers, and underscores (_) only."
        )
        for path in (groups_path, scratch_path):
            self.assertContains(
                response,
                f"{os.path.join(path, SECURE_DIRECTORY_NAME_PREFIX)}"
                f'<span class="secure-dir-name-preview">',
            )

    def test_invalid_directory_name_rejected(self):
        """Test that an invalid directory name is rejected with an error,
        and no request is created."""
        _, directory_name_data = self._post_until_directory_name_step()
        url = reverse(self.url, kwargs={"pk": self.project1.pk})
        directory_name_data["3-directory_name"] = (
            "test_dir Proposed group path: /global/home/groups/p2p3/test_dir"
        )
        response = self.client.post(url, directory_name_data)

        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(
            response, "Enter a name using only lowercase letters, numbers"
        )
        # common.css only shows the error if the input's wrapper is invalid.
        self.assertContains(response, 'class="secure-dir-name is-invalid"')
        self.assertEqual(SecureDirRequest.objects.count(), 0)


class TestSecureDirRequestListView(TestSecureDirRequestBase):
    """A class for testing SecureDirRequestListView"""

    def setUp(self):
        super().setUp()

        self.completed_url = reverse("secure-dir-completed-request-list")
        self.pending_url = reverse("secure-dir-pending-request-list")

        # Create 2 SecureDirRequests
        self.request0 = SecureDirRequest.objects.create(
            directory_name="test_dir0",
            requester=self.pi0,
            pi=self.pi0,
            data_description="a" * 20,
            project=self.project0,
            status=SecureDirRequestStatusChoice.objects.get(name="Under Review"),
            request_time=utc_now_offset_aware(),
        )

        self.request1 = SecureDirRequest.objects.create(
            directory_name="test_dir1",
            requester=self.pi1,
            pi=self.pi1,
            data_description="a" * 20,
            project=self.project1,
            status=SecureDirRequestStatusChoice.objects.get(name="Under Review"),
            request_time=utc_now_offset_aware(),
        )

    def test_access(self):
        for url in [self.completed_url, self.pending_url]:
            self.assert_has_access(url, self.admin, True)
            self.assert_has_access(url, self.staff, True)
            self.assert_has_access(url, self.user0, False)
            self.assert_has_access(url, self.pi0, False)

    def test_pending_requests(self):
        """Test that pending requests are visible."""
        self.request1.status = SecureDirRequestStatusChoice.objects.get(
            name="Approved - Processing"
        )
        self.request1.save()
        self.request1.refresh_from_db()

        self.client.login(username=self.admin.username, password=self.password)
        response = self.client.get(self.pending_url)

        format_badge = '<span class="badge badge-warning">{}</span>'
        self.assertContains(response, self.project0.name)
        self.assertContains(response, format_badge.format(self.request0.status.name))
        self.assertContains(response, self.project1.name)
        self.assertContains(response, format_badge.format(self.request1.status.name))

        # Testing that the correct title is displayed.
        self.assertContains(response, "Pending Secure Directory Requests")

    def test_no_pending_requests(self):
        """Test that the correct content is displayed when there are no
        pending requests."""
        for request in SecureDirRequest.objects.all():
            request.status = SecureDirRequestStatusChoice.objects.get(name="Denied")
            request.save()

        self.client.login(username=self.admin.username, password=self.password)
        response = self.client.get(self.pending_url)

        self.assertNotContains(response, self.project0.name)
        self.assertNotContains(response, self.request0.status.name)
        self.assertNotContains(response, self.project1.name)
        self.assertNotContains(response, self.request1.status.name)

        self.assertContains(response, "No pending secure directory requests!")

        # Testing that the correct title is displayed.
        self.assertContains(response, "Pending Secure Directory Requests")

    def test_completed_requests(self):
        """Test that completed requests are visible."""
        self.request0.status = SecureDirRequestStatusChoice.objects.get(
            name="Approved - Complete"
        )
        self.request0.save()
        self.request1.status = SecureDirRequestStatusChoice.objects.get(name="Denied")
        self.request1.save()

        self.client.login(username=self.admin.username, password=self.password)
        response = self.client.get(self.completed_url)

        self.assertContains(response, self.project0.name)
        self.assertContains(
            response, '<span class="badge badge-success">Approved - Complete</span>'
        )
        self.assertContains(response, self.project1.name)
        self.assertContains(response, '<span class="badge badge-danger">Denied</span>')

        # Testing that the correct title is displayed.
        self.assertContains(response, "Completed Secure Directory Requests")

    def test_no_completed_requests(self):
        """Test that the correct content is displayed when there are no
        completed requests."""
        for request in SecureDirRequest.objects.all():
            request.status = SecureDirRequestStatusChoice.objects.get(
                name="Under Review"
            )
            request.save()

        self.client.login(username=self.admin.username, password=self.password)
        response = self.client.get(self.completed_url)

        self.assertNotContains(response, self.project0.name)
        self.assertNotContains(response, self.request0.status.name)
        self.assertNotContains(response, self.project1.name)
        self.assertNotContains(response, self.request1.status.name)

        self.assertContains(response, "No completed secure directory requests!")

        # Testing that the correct title is displayed.
        self.assertContains(response, "Completed Secure Directory Requests")


class TestSecureDirRequestDetailView(TestSecureDirRequestBase):
    """Testing class for SecureDirRequestDetailView"""

    def setUp(self):
        super().setUp()

        # Create SecureDirRequest
        self.request0 = SecureDirRequest.objects.create(
            directory_name="test_dir",
            requester=self.user0,
            pi=self.pi0,
            data_description="a" * 20,
            project=self.project0,
            status=SecureDirRequestStatusChoice.objects.get(
                name="Approved - Processing"
            ),
            request_time=utc_now_offset_aware(),
        )

        self.request0.state["rdm_consultation"]["status"] = "Approved"
        self.request0.state["mou"]["status"] = "Approved"
        self.request0.state["setup"]["status"] = "Completed"
        self.request0.save()

        self.url0 = reverse(
            "secure-dir-request-detail", kwargs={"pk": self.request0.pk}
        )

    def test_access(self):
        self.assert_has_access(self.url0, self.admin, True)
        self.assert_has_access(self.url0, self.staff, True)
        self.assert_has_access(self.url0, self.user0, True)
        self.assert_has_access(self.url0, self.user1, False)
        self.assert_has_access(self.url0, self.pi0, True)

    def test_content(self):
        """Test that the administrator checklist is only visible to admins."""
        self.client.login(username=self.admin.username, password=self.password)
        response = self.client.get(self.url0)
        html = response.content.decode("utf-8")
        self.assertIn("Administrator Checklist", html)
        self.client.logout()

        for user in [self.staff, self.pi0]:
            self.client.login(username=user.username, password=self.password)
            response = self.client.get(self.url0)
            html = response.content.decode("utf-8")
            self.assertNotIn("Administrator Checklist", html)
            self.client.logout()

    def test_post_request_approves_request(self):
        """Test that a POST request approves the SecureDirRequest."""
        pre_time = utc_now_offset_aware()
        self.client.login(username=self.admin.username, password=self.password)
        response = self.client.post(self.url0, {})

        self.request0.refresh_from_db()
        self.assertRedirects(response, reverse("secure-dir-pending-request-list"))
        self.assertEqual(self.request0.status.name, "Approved - Complete")
        self.assertTrue(
            pre_time < self.request0.completion_time < utc_now_offset_aware()
        )

    def test_post_request_creates_allocations(self):
        """Test that a POST request creates the correct allocations."""
        self.client.login(username=self.admin.username, password=self.password)
        self.client.post(self.url0, {})

        # Test that the groups directory is created correctly.
        groups_p2p3_directory = Resource.objects.get(name="Groups P2/P3 Directory")
        groups_alloc = Allocation.objects.filter(
            project=self.project0, resources__in=[groups_p2p3_directory]
        )
        self.assertTrue(groups_alloc.exists())

        alloc_attr = AllocationAttribute.objects.filter(
            allocation=groups_alloc.first(),
            allocation_attribute_type=AllocationAttributeType.objects.get(
                name="Cluster Directory Access"
            ),
        )
        self.assertTrue(alloc_attr.exists())
        alloc_attr = alloc_attr.first()
        self.assertTrue(alloc_attr.value.endswith(self.request0.directory_name))

        # Test that the scratch directory is created correctly.
        scratch_p2p3_directory = Resource.objects.get(name="Scratch P2/P3 Directory")
        scratch_alloc = Allocation.objects.filter(
            project=self.project0, resources__in=[scratch_p2p3_directory]
        )
        self.assertTrue(scratch_alloc.exists())

        alloc_attr = AllocationAttribute.objects.filter(
            allocation=scratch_alloc.first(),
            allocation_attribute_type=AllocationAttributeType.objects.get(
                name="Cluster Directory Access"
            ),
        )
        self.assertTrue(alloc_attr.exists())
        alloc_attr = alloc_attr.first()
        self.assertTrue(alloc_attr.value.endswith(self.request0.directory_name))

    def test_post_request_emails_sent(self):
        """Test that a POST request sends the correct emails."""
        self.client.login(username=self.admin.username, password=self.password)
        self.client.post(self.url0, {})

        email_body = [
            f"Your request for a secure directory for project "
            f"'{self.project0.name}' was approved. Setup "
            f"on the cluster is complete.",
            f"The paths to your secure group and scratch directories "
            f"are '/global/home/groups/pl1data/"
            f"{self.request0.directory_name}' and "
            f"'/global/scratch/p2p3/"
            f"{self.request0.directory_name}', "
            f"respectively.",
        ]

        # The email should be sent to the requester, with active PIs CC'ed.
        self.assertEqual(len(mail.outbox), 1)
        email = mail.outbox[0]
        self.assertIn("Secure Directory Request Approved", email.subject)
        self.assertEqual(email.to, [self.user0.email])
        self.assertEqual(email.cc, [self.pi0.email, self.pi1.email])
        self.assertEqual(email.from_email, settings.EMAIL_SENDER)
        for section in email_body:
            self.assertIn(section, email.body)


class TestSecureDirRequestUndenyRequestView(TestSecureDirRequestBase):
    """Testing class for SecureDirRequestUndenyRequestView"""

    def setUp(self):
        super().setUp()

        # Create SecureDirRequest
        self.request0 = SecureDirRequest.objects.create(
            directory_name="test_dir",
            requester=self.pi0,
            pi=self.pi0,
            data_description="a" * 20,
            project=self.project0,
            status=SecureDirRequestStatusChoice.objects.get(name="Denied"),
            request_time=utc_now_offset_aware(),
        )

        self.request0.state["rdm_consultation"]["status"] = "Denied"
        self.request0.state["rdm_consultation"]["timestamp"] = "1234"
        self.request0.state["rdm_consultation"]["justification"] = "test reason"
        self.request0.state["mou"]["status"] = "Denied"
        self.request0.state["mou"]["timestamp"] = "1234"
        self.request0.state["mou"]["justification"] = "test reason"
        self.request0.state["setup"]["status"] = "Completed"
        self.request0.state["setup"]["timestamp"] = "1234"
        self.request0.state["setup"]["justification"] = "test reason"
        self.request0.state["other"]["timestamp"] = "1234"
        self.request0.state["other"]["justification"] = "test reason"
        self.request0.save()

        self.url = reverse("secure-dir-request-undeny", kwargs={"pk": self.request0.pk})
        self.success_url = reverse(
            "secure-dir-request-detail", kwargs={"pk": self.request0.pk}
        )

    def assert_has_access(self, url, user, has_access):
        """Assert that a user has or does not have access to a url."""
        self.client.login(username=user.username, password=self.password)
        status_code = HTTPStatus.FOUND if has_access else HTTPStatus.FORBIDDEN
        response = self.client.get(url)
        self.assertEqual(response.status_code, status_code)
        self.client.logout()

    def test_access(self):
        self.assert_has_access(self.url, self.staff, False)
        self.assert_has_access(self.url, self.user0, False)
        self.assert_has_access(self.url, self.pi0, False)
        self.assert_has_access(self.url, self.admin, True)

    def test_get_request_denies_request(self):
        """Test that a GET request undenies the SecureDirRequest."""
        self.client.login(username=self.admin.username, password=self.password)
        response = self.client.get(self.url)

        self.request0.refresh_from_db()
        self.assertRedirects(response, self.success_url)
        self.assertEqual(self.request0.status.name, "Under Review")

        rdm_consultation = self.request0.state["rdm_consultation"]
        self.assertEqual(rdm_consultation["status"], "Pending")
        self.assertEqual(rdm_consultation["timestamp"], "")
        self.assertEqual(rdm_consultation["justification"], "")

        mou = self.request0.state["mou"]
        self.assertEqual(mou["status"], "Pending")
        self.assertEqual(mou["timestamp"], "")
        self.assertEqual(mou["justification"], "")

        setup = self.request0.state["setup"]
        self.assertEqual(setup["status"], "Pending")
        self.assertEqual(setup["timestamp"], "")
        self.assertEqual(setup["justification"], "")

        other = self.request0.state["other"]
        self.assertEqual(other["timestamp"], "")
        self.assertEqual(other["justification"], "")


class TestSecureDirRequestReviewDenyView(TestSecureDirRequestBase):
    """Testing class for SecureDirRequestReviewDenyView"""

    def setUp(self):
        super().setUp()

        # Create SecureDirRequest
        self.request0 = SecureDirRequest.objects.create(
            directory_name="test_dir",
            requester=self.user0,
            pi=self.pi0,
            data_description="a" * 20,
            project=self.project0,
            status=SecureDirRequestStatusChoice.objects.get(
                name="Approved - Processing"
            ),
            request_time=utc_now_offset_aware(),
        )

        self.request0.state["rdm_consultation"]["status"] = "Approved"
        self.request0.state["mou"]["status"] = "Approved"
        self.request0.state["other"]["justification"] = "This is a test justification."
        self.request0.state["other"]["timestamp"] = utc_now_offset_aware().isoformat()
        self.request0.save()

        self.url = reverse(
            "secure-dir-request-review-deny", kwargs={"pk": self.request0.pk}
        )
        self.success_url = reverse(
            "secure-dir-request-detail", kwargs={"pk": self.request0.pk}
        )

    def test_access(self):
        self.assert_has_access(self.url, self.admin, True)
        self.assert_has_access(self.url, self.staff, False)
        self.assert_has_access(self.url, self.user0, False)
        self.assert_has_access(self.url, self.pi0, False)

    def test_post_request_denies_request(self):
        """Test that a POST request denies the SecureDirRequest."""
        pre_time = utc_now_offset_aware()
        self.client.login(username=self.admin.username, password=self.password)
        data = {"justification": "This is a test denial justification."}
        response = self.client.post(self.url, data)

        self.request0.refresh_from_db()
        self.assertRedirects(response, self.success_url)
        self.assertEqual(self.request0.status.name, "Denied")

        timestamp = iso8601.parse_date(self.request0.state["other"]["timestamp"])
        self.assertTrue(pre_time < timestamp < utc_now_offset_aware())
        self.assertEqual(
            self.request0.state["other"]["justification"], data["justification"]
        )

    def test_post_request_sends_emails(self):
        """Test that a POST request sends the correct emails."""
        self.client.login(username=self.admin.username, password=self.password)
        data = {"justification": "This is a test denial justification."}
        self.client.post(self.url, data)

        email_body = [
            f"Your request for a secure directory for project "
            f"'{self.project0.name}' was denied for the "
            f"following reason:",
            data["justification"],
            "If you have any questions, please contact us at",
        ]

        # The email should be sent to the requester, with active PIs CC'ed.
        self.assertEqual(len(mail.outbox), 1)
        email = mail.outbox[0]
        self.assertIn("Secure Directory Request Denied", email.subject)
        self.assertEqual(email.to, [self.user0.email])
        self.assertEqual(email.cc, [self.pi0.email, self.pi1.email])
        self.assertEqual(email.from_email, settings.EMAIL_SENDER)
        for section in email_body:
            self.assertIn(section, email.body)


class TestSecureDirRequestReviewRDMConsultView(TestSecureDirRequestBase):
    """Testing class for SecureDirRequestReviewRDMConsultView."""

    def setUp(self):
        super().setUp()

        # Create SecureDirRequest
        self.request0 = SecureDirRequest.objects.create(
            directory_name="test_dir",
            requester=self.pi0,
            pi=self.pi0,
            data_description="a" * 20,
            project=self.project0,
            status=SecureDirRequestStatusChoice.objects.get(name="Under Review"),
            request_time=utc_now_offset_aware(),
        )

        self.url = reverse(
            "secure-dir-request-review-rdm-consultation",
            kwargs={"pk": self.request0.pk},
        )
        self.success_url = reverse(
            "secure-dir-request-detail", kwargs={"pk": self.request0.pk}
        )

    def test_access(self):
        self.assert_has_access(self.url, self.admin, True)
        self.assert_has_access(self.url, self.staff, False)
        self.assert_has_access(self.url, self.user0, False)
        self.assert_has_access(self.url, self.pi0, False)

    def test_post_updates_request(self):
        """Test that a post request updates the request."""
        pre_time = utc_now_offset_aware()
        self.client.login(username=self.admin.username, password=self.password)
        data = {
            "status": "Approved",
            "justification": "This is a test rdm justification.",
        }
        response = self.client.post(self.url, data)

        self.request0.refresh_from_db()
        self.assertRedirects(response, self.success_url)
        self.assertEqual(self.request0.status.name, "Under Review")
        self.assertEqual(self.request0.state["rdm_consultation"]["status"], "Approved")

        timestamp = iso8601.parse_date(
            self.request0.state["rdm_consultation"]["timestamp"]
        )
        self.assertTrue(pre_time < timestamp < utc_now_offset_aware())
        self.assertEqual(
            self.request0.state["rdm_consultation"]["justification"],
            data["justification"],
        )

    def test_denied_status_denies_request(self):
        """Tests that a Denied status denies the request."""
        self.client.login(username=self.admin.username, password=self.password)
        data = {
            "status": "Denied",
            "justification": "This is a test denial justification.",
        }
        response = self.client.post(self.url, data)

        self.request0.refresh_from_db()
        self.assertRedirects(response, self.success_url)
        self.assertEqual(self.request0.status.name, "Denied")

        # Test that the correct justification is sent in the email to PIs.
        for email in mail.outbox:
            self.assertIn(data["justification"], email.body)


class TestSecureDirRequestReviewMOUView(TestSecureDirRequestBase):
    """Testing class for SecureDirRequestReviewMOUView."""

    def setUp(self):
        super().setUp()

        # Create SecureDirRequest
        self.request0 = SecureDirRequest.objects.create(
            directory_name="test_dir",
            requester=self.pi0,
            pi=self.pi0,
            data_description="a" * 20,
            project=self.project0,
            status=SecureDirRequestStatusChoice.objects.get(name="Under Review"),
            request_time=utc_now_offset_aware(),
        )

        self.request0.state["rdm_consultation"]["status"] = "Approved"
        self.request0.state["rdm_consultation"]["timestamp"] = (
            utc_now_offset_aware().isoformat()
        )
        self.request0.save()

        self.url = reverse(
            "secure-dir-request-review-mou", kwargs={"pk": self.request0.pk}
        )
        self.success_url = reverse(
            "secure-dir-request-detail", kwargs={"pk": self.request0.pk}
        )

    def test_access(self):
        self.assert_has_access(self.url, self.admin, True)
        self.assert_has_access(self.url, self.staff, False)
        self.assert_has_access(self.url, self.user0, False)
        self.assert_has_access(self.url, self.pi0, False)

    def test_post_updates_request(self):
        """Test that a post request updates the request."""
        pre_time = utc_now_offset_aware()
        self.client.login(username=self.admin.username, password=self.password)
        data = {
            "status": "Approved",
            "justification": "This is a test mou justification.",
        }
        response = self.client.post(self.url, data)

        self.request0.refresh_from_db()
        self.assertRedirects(response, self.success_url)
        self.assertEqual(self.request0.status.name, "Approved - Processing")
        self.assertEqual(self.request0.state["mou"]["status"], "Approved")

        timestamp = iso8601.parse_date(self.request0.state["mou"]["timestamp"])
        self.assertTrue(pre_time < timestamp < utc_now_offset_aware())
        self.assertEqual(
            self.request0.state["mou"]["justification"], data["justification"]
        )

    def test_denied_status_denies_request(self):
        """Tests that a Denied status denies the request."""
        self.client.login(username=self.admin.username, password=self.password)
        data = {
            "status": "Denied",
            "justification": "This is a test denial justification.",
        }
        response = self.client.post(self.url, data)

        self.request0.refresh_from_db()
        self.assertRedirects(response, self.success_url)
        self.assertEqual(self.request0.status.name, "Denied")

        # Test that the correct justification is sent in the email to PIs.
        for email in mail.outbox:
            self.assertIn(data["justification"], email.body)


class TestSecureDirRequestReviewSetupView(TestSecureDirRequestBase):
    """Testing class for SecureDirRequestReviewSetupView."""

    def setUp(self):
        super().setUp()

        # Create SecureDirRequest
        self.request0 = SecureDirRequest.objects.create(
            directory_name="test_dir",
            requester=self.pi0,
            pi=self.pi0,
            data_description="a" * 20,
            project=self.project0,
            status=SecureDirRequestStatusChoice.objects.get(
                name="Approved - Processing"
            ),
            request_time=utc_now_offset_aware(),
        )

        self.request0.state["rdm_consultation"]["status"] = "Approved"
        self.request0.state["rdm_consultation"]["timestamp"] = (
            utc_now_offset_aware().isoformat()
        )
        self.request0.state["mou"]["status"] = "Approved"
        self.request0.state["mou"]["timestamp"] = utc_now_offset_aware().isoformat()
        self.request0.save()

        self.url = reverse(
            "secure-dir-request-review-setup", kwargs={"pk": self.request0.pk}
        )
        self.success_url = reverse(
            "secure-dir-request-detail", kwargs={"pk": self.request0.pk}
        )

    def test_access(self):
        self.assert_has_access(self.url, self.admin, True)
        self.assert_has_access(self.url, self.staff, False)
        self.assert_has_access(self.url, self.user0, False)
        self.assert_has_access(self.url, self.pi0, False)

    def test_post_updates_request(self):
        """Test that a post request updates the request."""
        pre_time = utc_now_offset_aware()
        self.client.login(username=self.admin.username, password=self.password)
        data = {
            "status": "Completed",
            "directory_name": "changed_dir",
            "justification": "This is a test setup justification.",
        }
        response = self.client.post(self.url, data)

        self.request0.refresh_from_db()
        self.assertRedirects(response, self.success_url)
        self.assertEqual(self.request0.directory_name, f"pl1_{data['directory_name']}")
        self.assertEqual(self.request0.status.name, "Approved - Processing")
        self.assertEqual(self.request0.state["setup"]["status"], "Completed")

        timestamp = iso8601.parse_date(self.request0.state["setup"]["timestamp"])
        self.assertTrue(pre_time < timestamp < utc_now_offset_aware())
        self.assertEqual(
            self.request0.state["setup"]["justification"], data["justification"]
        )

    def test_denied_status_denies_request(self):
        """Tests that a Denied status denies the request."""
        self.client.login(username=self.admin.username, password=self.password)
        data = {
            "status": "Denied",
            "directory_name": self.request0.directory_name,
            "justification": "This is a test denial justification.",
        }
        response = self.client.post(self.url, data)

        self.request0.refresh_from_db()
        self.assertRedirects(response, self.success_url)
        self.assertEqual(self.request0.status.name, "Denied")

        # Test that the correct justification is sent in the email to PIs.
        for email in mail.outbox:
            self.assertIn(data["justification"], email.body)

    def test_get_renders_name_without_prefix(self):
        """Test that the page displays the prefix as fixed text, the
        current name without the prefix in the input, and the resulting
        paths."""
        self.request0.directory_name = f"{SECURE_DIRECTORY_NAME_PREFIX}test_dir"
        self.request0.save()
        self.client.login(username=self.admin.username, password=self.password)
        response = self.client.get(self.url)

        groups_path, scratch_path = get_default_secure_dir_paths()
        self.assertContains(
            response,
            f'<span class="input-group-text">{SECURE_DIRECTORY_NAME_PREFIX}</span>',
            html=True,
        )
        self.assertContains(
            response, 'type="text" name="directory_name" value="test_dir"'
        )
        self.assertContains(response, "Directory name")
        self.assertContains(
            response,
            "Lowercase letters, numbers, and underscores (_) only. Leave blank to "
            "keep the current name.",
        )
        for path in (groups_path, scratch_path):
            self.assertContains(
                response,
                f"{os.path.join(path, SECURE_DIRECTORY_NAME_PREFIX)}"
                f'<span class="secure-dir-name-preview">test_dir</span>',
            )

    def test_blank_directory_name_keeps_existing_name(self):
        """Test that leaving the directory name blank keeps the existing
        name."""
        self.request0.directory_name = f"{SECURE_DIRECTORY_NAME_PREFIX}test_dir"
        self.request0.save()
        self.client.login(username=self.admin.username, password=self.password)
        data = {
            "status": "Completed",
            "directory_name": "  ",
            "justification": "This is a test setup justification.",
        }
        response = self.client.post(self.url, data)

        self.request0.refresh_from_db()
        self.assertRedirects(response, self.success_url)
        self.assertEqual(
            self.request0.directory_name, f"{SECURE_DIRECTORY_NAME_PREFIX}test_dir"
        )
        self.assertEqual(self.request0.state["setup"]["status"], "Completed")

    def test_resaving_invalid_existing_name_rejected(self):
        """Test that submitting an existing invalid name unchanged is
        rejected, and the request is not updated."""
        invalid_name = (
            f"{SECURE_DIRECTORY_NAME_PREFIX}test_dir Proposed group path: "
            f"/global/home/groups/p2p3/test_dir"
        )
        self.request0.directory_name = invalid_name
        self.request0.save()
        self.client.login(username=self.admin.username, password=self.password)
        data = {
            "status": "Completed",
            "directory_name": invalid_name.removeprefix(SECURE_DIRECTORY_NAME_PREFIX),
            "justification": "This is a test setup justification.",
        }
        response = self.client.post(self.url, data)

        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(
            response, "Enter a name using only lowercase letters, numbers"
        )
        self.request0.refresh_from_db()
        self.assertEqual(self.request0.directory_name, invalid_name)
        self.assertEqual(self.request0.state["setup"]["status"], "Pending")

    def test_prefixed_name_rejected_and_shown_as_typed(self):
        """Test that a name submitted with the prefix is rejected, and
        that the input shows it exactly as typed."""
        self.request0.directory_name = f"{SECURE_DIRECTORY_NAME_PREFIX}test_dir"
        self.request0.save()
        self.client.login(username=self.admin.username, password=self.password)
        typed = f"{SECURE_DIRECTORY_NAME_PREFIX}new_dir"
        data = {
            "status": "Completed",
            "directory_name": typed,
            "justification": "This is a test setup justification.",
        }
        response = self.client.post(self.url, data)

        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(
            response.context["form"].errors["directory_name"],
            [
                f"Do not include the {SECURE_DIRECTORY_NAME_PREFIX} prefix. It is "
                f"added automatically."
            ],
        )
        self.assertContains(response, f'name="directory_name" value="{typed}"')
        self.request0.refresh_from_db()
        self.assertEqual(
            self.request0.directory_name, f"{SECURE_DIRECTORY_NAME_PREFIX}test_dir"
        )
