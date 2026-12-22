import os
import re

from django import forms
from django.core.validators import MinLengthValidator

from coldfront.core.allocation.utils_.secure_dir_utils.new_directory import (
    SECURE_DIRECTORY_NAME_MAX_LENGTH,
    SECURE_DIRECTORY_NAME_MIN_LENGTH,
    SECURE_DIRECTORY_NAME_PREFIX,
    get_default_secure_dir_paths,
    is_secure_directory_name_suffix_available,
)
from coldfront.core.project.models import (
    ProjectUser,
    ProjectUserRoleChoice,
    ProjectUserStatusChoice,
)


class SecureDirNameInput(forms.TextInput):
    """A text input for the part of a secure directory name after
    SECURE_DIRECTORY_NAME_PREFIX, which is displayed as fixed text before
    it. Below it, display the resulting Groups and Scratch paths."""

    template_name = "secure_dir/secure_dir_request/secure_dir_name_input.html"

    def get_context(self, name, value, attrs):
        context = super().get_context(name, value, attrs)
        groups_path, scratch_path = get_default_secure_dir_paths()
        context["widget"].update(
            {
                "prefix": SECURE_DIRECTORY_NAME_PREFIX,
                "groups_path_prefix": os.path.join(
                    groups_path, SECURE_DIRECTORY_NAME_PREFIX
                ),
                "scratch_path_prefix": os.path.join(
                    scratch_path, SECURE_DIRECTORY_NAME_PREFIX
                ),
                "name_suffix": (context["widget"]["value"] or "").strip(),
            }
        )
        return context


class SecureDirNameField(forms.CharField):
    widget = SecureDirNameInput

    def __init__(self, *args, **kwargs):
        self.exclude_request_pk = kwargs.pop("exclude_request_pk", None)
        super().__init__(*args, **kwargs)

    def clean(self, value):
        """Given the part of the name after SECURE_DIRECTORY_NAME_PREFIX,
        return the full, prefixed name, or the empty string if the field
        is blank and not required."""
        # Strip whitespace and enforce required.
        directory_name_suffix = super().clean(value)
        if not directory_name_suffix:
            return directory_name_suffix
        # The prefix is displayed before the input, so reject it in any case.
        if directory_name_suffix.lower().startswith(
            SECURE_DIRECTORY_NAME_PREFIX.lower()
        ):
            raise forms.ValidationError(
                f"Do not include the {SECURE_DIRECTORY_NAME_PREFIX} prefix. It is "
                f"added automatically."
            )
        if not re.fullmatch(r"[a-z0-9_]+", directory_name_suffix):
            raise forms.ValidationError(
                "Enter a name using only lowercase letters, numbers, and "
                "underscores (_)."
            )
        # Check lengths here, rather than with validators, so that the
        # checks above take precedence.
        if len(directory_name_suffix) < SECURE_DIRECTORY_NAME_MIN_LENGTH:
            raise forms.ValidationError(
                f"Enter a name of at least {SECURE_DIRECTORY_NAME_MIN_LENGTH} "
                f"characters."
            )
        if len(directory_name_suffix) > SECURE_DIRECTORY_NAME_MAX_LENGTH:
            raise forms.ValidationError(
                f"Enter a name of at most {SECURE_DIRECTORY_NAME_MAX_LENGTH} "
                f"characters."
            )
        directory_name = f"{SECURE_DIRECTORY_NAME_PREFIX}{directory_name_suffix}"
        # If the directory name (sans the prefix) is not unique, raise an error.
        # Optionally exclude the request the name is associated with.
        if not is_secure_directory_name_suffix_available(
            directory_name_suffix, exclude_request_pk=self.exclude_request_pk
        ):
            raise forms.ValidationError(
                f"The directory name {directory_name} is already taken. Please "
                f"choose another."
            )
        # Return the full, prefixed directory name.
        return directory_name


class SecureDirManageUsersForm(forms.Form):
    username = forms.CharField(max_length=150, disabled=True)
    first_name = forms.CharField(max_length=30, required=False, disabled=True)
    last_name = forms.CharField(max_length=150, required=False, disabled=True)
    email = forms.EmailField(max_length=100, required=False, disabled=True)
    selected = forms.BooleanField(initial=False, required=False)


class SecureDirManageUsersSearchForm(forms.Form):
    project_name = forms.CharField(
        label="Project Name",
        max_length=100,
        required=False,
        help_text="Name of associated project.",
    )
    directory_name = forms.CharField(
        label="Directory Name",
        max_length=100,
        required=False,
        help_text="Directory name on cluster.",
    )
    username = forms.CharField(label="User Username", max_length=100, required=False)
    email = forms.CharField(label="User Email", max_length=100, required=False)
    show_all_requests = forms.BooleanField(initial=True, required=False)


class SecureDirManageUsersRequestUpdateStatusForm(forms.Form):
    STATUS_CHOICES = [
        ("Pending", "Pending"),
        ("Processing", "Processing"),
    ]

    status = forms.ChoiceField(
        label="Status", choices=STATUS_CHOICES, required=True, widget=forms.Select()
    )


class SecureDirManageUsersRequestCompletionForm(forms.Form):
    STATUS_CHOICES = [("Processing", "Processing"), ("Complete", "Complete")]

    status = forms.ChoiceField(
        label="Status", choices=STATUS_CHOICES, required=True, widget=forms.Select()
    )


class SecureDirPISelectionForm(forms.Form):
    pi = forms.ModelChoiceField(
        label="Principal Investigator",
        queryset=ProjectUser.objects.none(),
        required=True,
        widget=forms.Select(),
    )

    def __init__(self, *args, **kwargs):
        self._project_pk = kwargs.pop("project_pk", None)
        super().__init__(*args, **kwargs)

        if not self._project_pk:
            return
        self._set_pi_queryset()

    def _set_pi_queryset(self):
        """Set the 'pi' choices to active PIs on the project."""
        pi_role = ProjectUserRoleChoice.objects.get(name="Principal Investigator")
        active_status = ProjectUserStatusChoice.objects.get(name="Active")
        self.fields["pi"].queryset = ProjectUser.objects.filter(
            project__pk=self._project_pk, role=pi_role, status=active_status
        )


class SecureDirDataDescriptionForm(forms.Form):
    department = forms.CharField(
        label=(
            "Specify the full name of the department that this directory "
            'will belong to (e.g "Dept. of Chemistry", "Dept. of Economics").'
        ),
        validators=[MinLengthValidator(5)],
        required=True,
        widget=forms.Textarea(attrs={"rows": 3}),
    )

    data_description = forms.CharField(
        label="Please explain the kind of P2/P3 data you are planning to "
        "work with on Savio. Please include: (1) Dataset description "
        "(2) Source of dataset (3) Security & Compliance requirements "
        "for this dataset(s) (4) Number and sizes of files (5) "
        "Anticipated duration of usage of datasets on Savio.",
        validators=[MinLengthValidator(20)],
        required=True,
        widget=forms.Textarea(attrs={"rows": 3}),
    )

    rdm_consultation = forms.BooleanField(
        initial=False,
        label="Have you already talked with Research IT staff (and/or with "
        "the Information Security and Policy team) about your data?",
        required=False,
    )


class SecureDirRDMConsultationForm(forms.Form):
    rdm_consultants = forms.CharField(
        label="List the name(s) of the Research-IT or Information Security "
        "and Policy (ISP) team member(s) with whom you have discussed "
        "this data/project.",
        validators=[MinLengthValidator(3)],
        required=True,
        widget=forms.Textarea(attrs={"rows": 3}),
    )


class SecureDirDirectoryNamesForm(forms.Form):
    directory_name = SecureDirNameField(
        help_text="Lowercase letters, numbers, and underscores (_) only.",
        label="Directory name",
        required=True,
    )


class SecureDirSetupForm(forms.Form):
    status = forms.ChoiceField(
        choices=(
            ("", "Select one."),
            ("Pending", "Pending"),
            ("Completed", "Completed"),
            ("Denied", "Denied"),
        ),
        help_text='If you are unsure, leave the status as "Pending".',
        label="Status",
        required=True,
    )

    # Overridden in __init__.
    directory_name = forms.CharField()

    justification = forms.CharField(
        help_text=(
            "Provide reasoning for your decision. This field is only required "
            "for denials, since it will be included in the notification "
            "email."
        ),
        label="Justification",
        validators=[MinLengthValidator(10)],
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )

    def __init__(self, *args, **kwargs):
        self.request_pk = kwargs.pop("request_pk", None)
        dir_name = kwargs.pop("dir_name", None)
        super().__init__(*args, **kwargs)

        # Leaving the field blank keeps the existing name.
        self.fields["directory_name"] = SecureDirNameField(
            help_text=(
                "Lowercase letters, numbers, and underscores (_) only. Leave "
                "blank to keep the current name."
            ),
            initial=(dir_name or "").removeprefix(SECURE_DIRECTORY_NAME_PREFIX),
            label="Directory name",
            required=False,
            exclude_request_pk=self.request_pk,
        )

    def clean(self):
        cleaned_data = super().clean()
        status = cleaned_data.get("status", "Pending")

        # Require justification for denials.
        if status == "Denied":
            justification = cleaned_data.get("justification", "")
            if not justification.strip():
                raise forms.ValidationError(
                    "Please provide a justification for your decision."
                )

        return cleaned_data


class SecureDirRDMConsultationReviewForm(forms.Form):
    status = forms.ChoiceField(
        choices=(
            ("", "Select one."),
            ("Pending", "Pending"),
            ("Approved", "Approved"),
            ("Denied", "Denied"),
        ),
        help_text='If you are unsure, leave the status as "Pending".',
        label="Status",
        required=True,
    )

    rdm_update = forms.CharField(
        help_text=(
            "You may provide an optional update to the user provided RDM "
            "consultation. Note that overwriting the user provided answer "
            "is permanent."
        ),
        label="Optional RDM Update",
        validators=[MinLengthValidator(5)],
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )

    justification = forms.CharField(
        help_text=(
            "Provide reasoning for your decision. This field is only required "
            "for denials, since it will be included in the notification "
            "email."
        ),
        label="Justification",
        validators=[MinLengthValidator(10)],
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )


class SecureDirRequestEditDepartmentForm(forms.Form):
    department = forms.CharField(
        label=(
            "Specify the full name of the department that this directory "
            'will belong to (e.g "Dept. of Chemistry", "Dept. of Economics").'
        ),
        validators=[MinLengthValidator(5)],
        required=True,
        widget=forms.Textarea(attrs={"rows": 3}),
    )
