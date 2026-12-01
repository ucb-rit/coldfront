"""Tests for coldfront.core.user.utils.has_full_name."""

from django.contrib.auth.models import User
import pytest

from coldfront.core.user.utils import has_full_name


@pytest.mark.unit
class TestHasFullName:
    """Tests for has_full_name()."""

    def test_true_when_both_names_set(self):
        assert has_full_name(User(first_name="First", last_name="Last"))

    @pytest.mark.parametrize(
        "first_name,last_name",
        [
            ("", ""),
            ("First", ""),
            ("", "Last"),
            ("   ", "Last"),
            ("First", "\t"),
        ],
    )
    def test_false_when_either_name_blank(self, first_name, last_name):
        assert not has_full_name(User(first_name=first_name, last_name=last_name))

    def test_raises_for_non_user(self):
        with pytest.raises(TypeError):
            has_full_name("not a user")
