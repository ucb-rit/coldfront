"""Tests for the queue wait times cache refresh."""

from unittest.mock import patch

from django.core.management import call_command
from django.db import OperationalError
import pytest

from coldfront.plugins.analytics import wait_times
from coldfront.plugins.analytics.tasks import refresh_wait_times_cache
from coldfront.plugins.analytics.tests.pytest.flag_helpers import brc


@pytest.fixture
def task_mocks():
    with (
        patch("coldfront.plugins.analytics.filters.flag_enabled", side_effect=brc),
        patch("coldfront.plugins.analytics.tasks.cache") as cache,
        patch("coldfront.plugins.analytics.wait_times.compute") as compute,
    ):
        compute.return_value = {"rows": [], "generated_at": "now"}
        yield {"cache": cache, "compute": compute}


_COMBINATIONS = len(wait_times.KINDS) * len(wait_times.DAYS) * 2


@pytest.mark.unit
class TestRefreshWaitTimesCache:
    def test_refreshes_every_page_window_and_qos_setting(self, task_mocks):
        assert refresh_wait_times_cache(ttl_seconds=7200) == _COMBINATIONS
        calls = {call.args for call in task_mocks["compute"].call_args_list}
        assert calls == {
            (kind, days, show_all)
            for kind in wait_times.KINDS
            for days in wait_times.DAYS
            for show_all in (False, True)
        }

    def test_caches_with_the_given_ttl_under_the_view_keys(self, task_mocks):
        refresh_wait_times_cache(ttl_seconds=7200)
        keys = {call.args[0] for call in task_mocks["cache"].set.call_args_list}
        assert "analytics:wait_times:v2:cpu:30:filtered:brc" in keys
        assert "analytics:wait_times:v2:gpu:365:all:brc" in keys
        assert {call.args[2] for call in task_mocks["cache"].set.call_args_list} == {
            7200
        }

    def test_uses_the_long_statement_timeout(self, task_mocks):
        refresh_wait_times_cache(ttl_seconds=60)
        timeouts = {
            call.kwargs["timeout_ms"] for call in task_mocks["compute"].call_args_list
        }
        assert timeouts == {wait_times.REFRESH_TIMEOUT_MS}

    def test_a_failing_query_is_skipped(self, task_mocks):
        results = [OperationalError("timeout")] + [
            {"rows": [], "generated_at": "now"}
        ] * (_COMBINATIONS - 1)
        task_mocks["compute"].side_effect = results
        assert refresh_wait_times_cache(ttl_seconds=60) == _COMBINATIONS - 1
        assert task_mocks["cache"].set.call_count == _COMBINATIONS - 1


@pytest.mark.unit
class TestRefreshWaitTimesCacheCommand:
    _TARGET = (
        "coldfront.plugins.analytics.management.commands."
        "refresh_wait_times_cache.refresh_wait_times_cache"
    )

    def test_default_ttl_is_the_shared_ttl(self):
        with patch(self._TARGET, return_value=16) as refresh:
            call_command("refresh_wait_times_cache")
        refresh.assert_called_once_with(ttl_seconds=wait_times.TTL_SECONDS)

    def test_ttl_minutes_option(self):
        with patch(self._TARGET, return_value=16) as refresh:
            call_command("refresh_wait_times_cache", "--ttl-minutes=30")
        refresh.assert_called_once_with(ttl_seconds=1800)
