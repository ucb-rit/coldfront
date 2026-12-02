"""Unit tests for the queue wait time module."""

from unittest.mock import MagicMock, patch

import pytest

from coldfront.plugins.analytics import wait_times
from coldfront.plugins.analytics.tests.pytest.flag_helpers import brc, lrc
from coldfront.plugins.analytics.wait_times import format_minutes


@pytest.mark.unit
class TestWaitTimes:
    def test_cache_key_names_the_kind(self):
        with patch("coldfront.plugins.analytics.filters.flag_enabled", side_effect=brc):
            assert (
                wait_times.cache_key("gpu", 90, True)
                == "analytics:wait_times:v2:gpu:90:all:brc"
            )

    def test_unknown_kind_is_rejected(self):
        with pytest.raises(KeyError):
            wait_times.compute("tpu", 30, False, timeout_ms=1000)


@pytest.mark.unit
class TestComputeOnLrc:
    """Run compute() end to end with the LRC filters and a fake cursor."""

    @pytest.fixture
    def cursor(self):
        cursor = MagicMock()
        cursor.__enter__.return_value = cursor
        cursor.fetchall.return_value = [("es1", "es_normal", 40, 12.0, 95.5)]
        connection = MagicMock()
        connection.cursor.return_value = cursor
        with (
            patch("coldfront.plugins.analytics.filters.flag_enabled", side_effect=lrc),
            patch("coldfront.plugins.analytics.wait_times.connection", connection),
            patch("coldfront.plugins.analytics.wait_times.transaction"),
        ):
            yield cursor

    def test_gpu_query_uses_lrc_partitions_and_qos(self, cursor):
        payload = wait_times.compute("gpu", 90, False, timeout_ms=5000)
        timeout_sql, query = cursor.execute.call_args_list
        assert timeout_sql.args[0] == "SET LOCAL statement_timeout = 5000"
        sql, params = query.args
        assert "partition IN (%s, %s, %s)" in sql
        assert "qos LIKE %s" in sql
        assert params == ["90 days", "es0", "es1", "es2", "es%", wait_times.MIN_JOBS]
        assert payload["rows"] == [
            {
                "partition": "es1",
                "qos": "es_normal",
                "jobs": 40,
                "p50_wait_min": 12.0,
                "p90_wait_min": 95.5,
                "p50_display": "12m",
                "p90_display": "1h 36m",
            }
        ]

    def test_cpu_query_uses_the_lr_prefix_without_qos_filter(self, cursor):
        wait_times.compute("cpu", 30, True, timeout_ms=5000)
        sql, params = cursor.execute.call_args_list[1].args
        assert "partition LIKE %s" in sql
        assert "NOT IN" not in sql
        assert "qos LIKE" not in sql
        assert params == ["30 days", "lr%", wait_times.MIN_JOBS]


@pytest.mark.unit
class TestFormatMinutes:
    def test_none_returns_na(self):
        assert format_minutes(None) == "N/A"

    def test_zero_returns_zero_seconds(self):
        assert format_minutes(0) == "~0s"

    def test_sub_minute_rounds_to_seconds(self):
        assert format_minutes(0.5) == "30s"

    def test_sub_minute_zero_seconds(self):
        assert format_minutes(0.001) == "~0s"

    def test_minutes_only(self):
        assert format_minutes(45) == "45m"

    def test_hours_with_remainder(self):
        assert format_minutes(90) == "1h 30m"

    def test_hours_exact(self):
        assert format_minutes(120) == "2h"

    def test_days_with_hours(self):
        assert format_minutes(25 * 60) == "1d 1h"

    def test_days_exact(self):
        assert format_minutes(48 * 60) == "2d"
