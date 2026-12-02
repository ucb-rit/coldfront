"""Unit tests for the cluster status number filters."""

import pytest

from coldfront.plugins.cluster_status.templatetags.cluster_status import (
    count,
)


@pytest.mark.unit
class TestFilters:
    @pytest.mark.parametrize(
        "value,expected", [(None, "—"), (0.0, "0"), (1234.4, "1,234"), (2.5, "2")]
    )
    def test_count(self, value, expected):
        assert count(value) == expected
