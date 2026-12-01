"""Unit tests for UserAccessAgreementForm."""

from unittest.mock import patch

import pytest

from coldfront.core.user.forms import UserAccessAgreementForm

BRC_QUIZ_FIELDS = ["pop_quiz_answer"]

LRC_QUIZ_FIELDS = [
    "account_fee_without_jobs_answer",
    "account_fee_end_answer",
]

CORRECT_LRC_DATA = {
    "account_fee_without_jobs_answer": "charged_while_account_exists",
    "account_fee_end_answer": "stops_after_closure_request",
    "acknowledgement": True,
}


@pytest.fixture
def deployment(request):
    """Patch flag_enabled in the form module so that only the given
    deployment's flag ("BRC" or "LRC") is enabled."""
    enabled_flag = f"{request.param}_ONLY"
    with patch(
        "coldfront.core.user.forms.flag_enabled",
        side_effect=lambda flag_name: flag_name == enabled_flag,
    ):
        yield request.param


@pytest.mark.unit
class TestUserAccessAgreementFormFields:
    """Unit tests for which quiz fields are included per deployment."""

    @pytest.mark.parametrize("deployment", ["BRC"], indirect=True)
    def test_brc_includes_only_brc_quiz_fields(self, deployment):
        form = UserAccessAgreementForm()
        assert list(form.fields) == [*BRC_QUIZ_FIELDS, "acknowledgement"]

    @pytest.mark.parametrize("deployment", ["LRC"], indirect=True)
    def test_lrc_includes_only_lrc_quiz_fields(self, deployment):
        """LRC quiz fields are included, in order, before the
        acknowledgement."""
        form = UserAccessAgreementForm()
        assert list(form.fields) == [*LRC_QUIZ_FIELDS, "acknowledgement"]


@pytest.mark.unit
class TestUserAccessAgreementFormBRCQuiz:
    """Unit tests for the BRC quiz answer."""

    @pytest.mark.parametrize("deployment", ["BRC"], indirect=True)
    @pytest.mark.parametrize(
        "answer, expected_valid", [("24", True), ("1", False), ("2", False)]
    )
    def test_only_correct_answer_valid(self, deployment, answer, expected_valid):
        form = UserAccessAgreementForm(
            data={"pop_quiz_answer": answer, "acknowledgement": True}
        )
        assert form.is_valid() is expected_valid


@pytest.mark.unit
class TestUserAccessAgreementFormLRCQuiz:
    """Unit tests for the LRC quiz answers."""

    @pytest.mark.parametrize("deployment", ["LRC"], indirect=True)
    def test_correct_answers_valid(self, deployment):
        form = UserAccessAgreementForm(data=CORRECT_LRC_DATA)
        assert form.is_valid()

    @pytest.mark.parametrize("deployment", ["LRC"], indirect=True)
    @pytest.mark.parametrize(
        "field, answer",
        [
            ("account_fee_without_jobs_answer", "charged_only_when_running_jobs"),
            (
                "account_fee_without_jobs_answer",
                "charged_only_for_recharge_projects",
            ),
            ("account_fee_end_answer", "stops_automatically"),
            ("account_fee_end_answer", "stops_after_inactivity"),
        ],
    )
    def test_incorrect_answer_invalid(self, deployment, field, answer):
        """Each incorrect answer is rejected, with an error on that field
        only."""
        form = UserAccessAgreementForm(data={**CORRECT_LRC_DATA, field: answer})
        assert not form.is_valid()
        assert form.errors == {field: ["Incorrect answer."]}

    @pytest.mark.parametrize("deployment", ["LRC"], indirect=True)
    @pytest.mark.parametrize("field", [*LRC_QUIZ_FIELDS, "acknowledgement"])
    def test_field_required(self, deployment, field):
        data = {**CORRECT_LRC_DATA}
        data.pop(field)
        form = UserAccessAgreementForm(data=data)
        assert not form.is_valid()
        assert field in form.errors
