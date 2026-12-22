"""Component tests for secure directory name validation and rendering in
SecureDirDirectoryNamesForm and SecureDirSetupForm."""

import os

from django.contrib.auth.models import User
import pytest

from coldfront.core.allocation.forms_.secure_dir_forms import (
    SecureDirDirectoryNamesForm,
    SecureDirSetupForm,
)
from coldfront.core.allocation.models import (
    AllocationAttribute,
    SecureDirRequest,
    SecureDirRequestStatusChoice,
)
from coldfront.core.allocation.utils_.secure_dir_utils.new_directory import (
    SECURE_DIRECTORY_NAME_MAX_LENGTH,
    SECURE_DIRECTORY_NAME_MIN_LENGTH,
    SECURE_DIRECTORY_NAME_PREFIX,
    create_secure_directory,
    get_default_secure_dir_paths,
)

PREFIX = SECURE_DIRECTORY_NAME_PREFIX
MIN_LENGTH = SECURE_DIRECTORY_NAME_MIN_LENGTH
MAX_LENGTH = SECURE_DIRECTORY_NAME_MAX_LENGTH

CHARSET_ERROR = (
    "Enter a name using only lowercase letters, numbers, and underscores (_)."
)
PREFIX_ERROR = f"Do not include the {PREFIX} prefix. It is added automatically."
MIN_LENGTH_ERROR = f"Enter a name of at least {MIN_LENGTH} characters."
MAX_LENGTH_ERROR = f"Enter a name of at most {MAX_LENGTH} characters."


def _wizard_form(directory_name):
    return SecureDirDirectoryNamesForm(data={"directory_name": directory_name})


def _setup_form(directory_name, dir_name="pl1_existing", request_pk=None):
    return SecureDirSetupForm(
        data={
            "status": "Pending",
            "directory_name": directory_name,
            "justification": "",
        },
        dir_name=dir_name,
        request_pk=request_pk,
    )


@pytest.fixture
def project(db, create_active_project_with_pi):
    pi = User.objects.create(username="pi", email="pi@example.com")
    return create_active_project_with_pi("fc_project", pi)


@pytest.fixture
def secure_dir_request(project):
    """Return a factory that creates a pending SecureDirRequest with the
    given directory name."""
    pi = User.objects.get(username="pi")
    status = SecureDirRequestStatusChoice.objects.get(name="Under Review")

    def _create(directory_name):
        return SecureDirRequest.objects.create(
            directory_name=directory_name,
            requester=pi,
            pi=pi,
            data_description="a" * 20,
            project=project,
            status=status,
        )

    return _create


@pytest.mark.django_db
@pytest.mark.component
class TestSecureDirNameMaxLength:
    """Tests for SECURE_DIRECTORY_NAME_MAX_LENGTH."""

    def test_full_paths_fit_in_allocation_attribute(self):
        """With the seeded P2/P3 paths, the full paths for a name of the
        maximum length fit in an AllocationAttribute value."""
        max_path_length = AllocationAttribute._meta.get_field("value").max_length
        directory_name = f"{PREFIX}{'x' * MAX_LENGTH}"
        for path in get_default_secure_dir_paths():
            assert len(os.path.join(path, directory_name)) <= max_path_length


@pytest.mark.django_db
@pytest.mark.component
class TestSecureDirNameValidation:
    """Tests for the validation that SecureDirNameField performs, through
    both forms that use it."""

    @pytest.mark.parametrize("form_factory", [_wizard_form, _setup_form])
    @pytest.mark.parametrize("value", ["example", "  example\n", "ex_am_ple9"])
    def test_valid_name_is_prefixed(self, form_factory, value):
        form = form_factory(value)
        assert form.is_valid(), form.errors
        assert form.cleaned_data["directory_name"] == f"{PREFIX}{value.strip()}"

    @pytest.mark.parametrize("form_factory", [_wizard_form, _setup_form])
    @pytest.mark.parametrize(
        "value",
        [
            "has space",
            "a/b",
            "/abs",
            "..",
            ".",
            "a.b",
            "a-b",
            "a\nb",
            "naïve",
            "Lab_Data",
            "UPPER",
            "name Proposed group path: /global/home/groups/p2p3/lab_data",
            # Longer than the maximum, but the charset check comes first.
            f"/global/home/groups/p2p3/{'x' * MAX_LENGTH}",
            # Shorter than the minimum, but the charset check comes first.
            "A",
        ],
    )
    def test_invalid_characters_rejected(self, form_factory, value):
        form = form_factory(value)
        assert not form.is_valid()
        assert form.errors["directory_name"] == [CHARSET_ERROR]

    @pytest.mark.parametrize("form_factory", [_wizard_form, _setup_form])
    @pytest.mark.parametrize(
        "value",
        [
            f"{PREFIX}example",
            PREFIX,
            PREFIX.upper() + "example",
            PREFIX.capitalize() + "example",
            f"{PREFIX}{PREFIX}example",
            f"  {PREFIX}example",
            # Longer than the maximum and invalid, but the prefix check comes
            # first.
            (
                "pl1_name Proposed group path: /global/home/groups/p2p3/lab_data "
                "Proposed scratch path: /global/scratch/p2p3/lab_data/"
            ),
        ],
    )
    def test_prefix_in_any_case_rejected(self, form_factory, value):
        form = form_factory(value)
        assert not form.is_valid()
        assert form.errors["directory_name"] == [PREFIX_ERROR]

    @pytest.mark.parametrize("form_factory", [_wizard_form, _setup_form])
    @pytest.mark.parametrize("length", [MIN_LENGTH, MAX_LENGTH])
    def test_name_within_length_limits_accepted(self, form_factory, length):
        form = form_factory("a" * length)
        assert form.is_valid(), form.errors
        assert form.cleaned_data["directory_name"] == f"{PREFIX}{'a' * length}"

    @pytest.mark.parametrize("form_factory", [_wizard_form, _setup_form])
    def test_name_under_min_length_rejected(self, form_factory):
        form = form_factory("a" * (MIN_LENGTH - 1))
        assert not form.is_valid()
        assert form.errors["directory_name"] == [MIN_LENGTH_ERROR]

    @pytest.mark.parametrize("form_factory", [_wizard_form, _setup_form])
    def test_name_over_max_length_rejected(self, form_factory):
        form = form_factory("a" * (MAX_LENGTH + 1))
        assert not form.is_valid()
        assert form.errors["directory_name"] == [MAX_LENGTH_ERROR]

    @pytest.mark.parametrize("value", ["", "   ", "\n"])
    def test_blank_rejected_in_wizard(self, value):
        form = _wizard_form(value)
        assert not form.is_valid()
        assert form.errors["directory_name"] == ["This field is required."]

    @pytest.mark.parametrize("value", ["", "   "])
    def test_blank_allowed_in_setup(self, value):
        """A blank value is valid and cleans to an empty string, which the
        view treats as "keep the existing name"."""
        form = _setup_form(value)
        assert form.is_valid(), form.errors
        assert form.cleaned_data["directory_name"] == ""

    @pytest.mark.parametrize("existing", ["taken", "Taken", "TAKEN"])
    def test_name_of_pending_request_rejected(self, secure_dir_request, existing):
        """Names of pending requests are taken, regardless of case."""
        secure_dir_request(f"{PREFIX}{existing}")
        form = _wizard_form("taken")
        assert not form.is_valid()
        assert form.errors["directory_name"] == [
            f"The directory name {PREFIX}taken is already taken. Please choose another."
        ]

    def test_name_of_existing_directory_rejected(self, project):
        """Names of existing directories are taken, regardless of case."""
        create_secure_directory(project, f"{PREFIX}Lab_Data", "groups")
        form = _wizard_form("lab_data")
        assert not form.is_valid()
        assert "already taken" in form.errors["directory_name"][0]

    def test_setup_excludes_own_request_from_uniqueness(self, secure_dir_request):
        request_obj = secure_dir_request(f"{PREFIX}Mine")
        form = _setup_form(
            "mine", dir_name=request_obj.directory_name, request_pk=request_obj.pk
        )
        assert form.is_valid(), form.errors
        assert form.cleaned_data["directory_name"] == f"{PREFIX}mine"

    def test_setup_rejects_name_of_other_request(self, secure_dir_request):
        secure_dir_request(f"{PREFIX}Other")
        request_obj = secure_dir_request(f"{PREFIX}mine")
        form = _setup_form(
            "other", dir_name=request_obj.directory_name, request_pk=request_obj.pk
        )
        assert not form.is_valid()
        assert "already taken" in form.errors["directory_name"][0]


@pytest.mark.django_db
@pytest.mark.component
class TestSecureDirNameRendering:
    """Tests for how the directory name field renders."""

    def test_wizard_field_renders_prefix_and_paths(self):
        html = str(_wizard_form("example")["directory_name"])
        groups_path, scratch_path = get_default_secure_dir_paths()
        assert "<textarea" not in html
        assert 'type="text"' in html
        assert "maxlength" not in html
        assert f'<span class="input-group-text">{PREFIX}</span>' in html
        for path in (groups_path, scratch_path):
            assert (
                f"{os.path.join(path, PREFIX)}"
                f'<span class="secure-dir-name-preview">example</span>'
            ) in html

    def test_preview_trims_value(self):
        html = str(_wizard_form("  example  ")["directory_name"])
        assert '<span class="secure-dir-name-preview">example</span>' in html

    @pytest.mark.parametrize("form_factory", [_wizard_form, _setup_form])
    def test_rerender_shows_typed_value(self, form_factory):
        """An invalid value is re-rendered exactly as typed."""
        form = form_factory(f"{PREFIX}bad name")
        assert not form.is_valid()
        assert form.errors["directory_name"] == [PREFIX_ERROR]
        html = str(form["directory_name"])
        assert f'value="{PREFIX}bad name"' in html
        assert f'<span class="secure-dir-name-preview">{PREFIX}bad name</span>' in html

    def test_unbound_wizard_field_renders_placeholder_path(self):
        html = str(SecureDirDirectoryNamesForm()["directory_name"])
        assert '<span class="secure-dir-name-preview">&lt;name&gt;</span>' in html

    def test_setup_initial_value_omits_prefix(self):
        form = SecureDirSetupForm(dir_name=f"{PREFIX}existing")
        html = str(form["directory_name"])
        assert 'value="existing"' in html
        assert '<span class="secure-dir-name-preview">existing</span>' in html
