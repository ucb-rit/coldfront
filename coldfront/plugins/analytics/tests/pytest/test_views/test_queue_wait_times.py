"""Component tests for CPU and GPU queue wait times views."""

from django.db import OperationalError
from django.urls import reverse
import pytest

from coldfront.plugins.analytics import wait_times


@pytest.mark.component
class TestCpuQueueWaitTimesView:
    URL = "analytics:cpu-queue-wait-times"

    # ── context variables ─────────────────────────────────────────────────────

    def test_view_uses_the_short_statement_timeout(self, cluster_client, brc_infra):
        cluster_client.get(reverse(self.URL))
        first, second = brc_infra["cursor"].execute.call_args_list[:2]
        assert first.args[0] == (
            f"SET LOCAL statement_timeout = {wait_times.VIEW_TIMEOUT_MS}"
        )
        assert "percentile_cont" in second.args[0]

    # ── single flight on a cache miss ─────────────────────────────────────────

    def test_concurrent_miss_is_told_to_wait(self, cluster_client, brc_infra):
        brc_infra["cache"].add.return_value = False  # another request computes
        response = cluster_client.get(reverse(self.URL))
        assert response.context["preparing"] is True
        brc_infra["cursor"].execute.assert_not_called()
        assert b"being calculated" in response.content

    def test_lock_released_after_computing(self, cluster_client, brc_infra):
        cluster_client.get(reverse(self.URL))
        lock_key = brc_infra["cache"].add.call_args.args[0]
        assert lock_key.endswith(":computing")
        brc_infra["cache"].delete.assert_called_once_with(lock_key)

    def test_result_cached_before_the_lock_is_released(self, cluster_client, brc_infra):
        cluster_client.get(reverse(self.URL))
        names = [name for name, _, _ in brc_infra["cache"].method_calls]
        assert names.index("set") < names.index("delete")

    def test_lock_released_after_an_error(self, cluster_client, brc_infra):
        brc_infra["cursor"].execute.side_effect = OperationalError("timeout")
        cluster_client.get(reverse(self.URL))
        brc_infra["cache"].delete.assert_called_once()

    def test_result_cached_for_the_shared_ttl(self, cluster_client, brc_infra):
        cluster_client.get(reverse(self.URL))
        assert brc_infra["cache"].set.call_args.args[2] == wait_times.TTL_SECONDS

    def test_gpu_partitions_excluded_on_brc(self, cluster_client, brc_infra):
        cluster_client.get(reverse(self.URL))
        sql, params = brc_infra["cursor"].execute.call_args[0]
        assert "NOT IN" in sql
        assert "savio3_gpu" in params
        assert "savio4_gpu" in params

    def test_page_title_is_cpu(self, cluster_client, brc_infra):
        response = cluster_client.get(reverse(self.URL))
        assert response.context["page_title"] == "CPU Queue Wait Times"

    def test_valid_days_list_in_context(self, cluster_client, brc_infra):
        response = cluster_client.get(reverse(self.URL))
        assert response.context["valid_days"] == [30, 90, 180, 365]

    # ── days parameter ────────────────────────────────────────────────────────

    def test_default_days_is_30(self, cluster_client, brc_infra):
        response = cluster_client.get(reverse(self.URL))
        assert response.context["days"] == 30

    def test_valid_days_param_respected(self, cluster_client, brc_infra):
        for days in (30, 90, 180, 365):
            response = cluster_client.get(reverse(self.URL), {"days": str(days)})
            assert response.context["days"] == days

    def test_out_of_range_days_falls_back_to_default(self, cluster_client, brc_infra):
        response = cluster_client.get(reverse(self.URL), {"days": "999"})
        assert response.context["days"] == 30

    def test_nonnumeric_days_falls_back_to_default(self, cluster_client, brc_infra):
        response = cluster_client.get(reverse(self.URL), {"days": "banana"})
        assert response.context["days"] == 30

    # ── show_all_qos parameter ────────────────────────────────────────────────

    def test_show_all_qos_false_by_default(self, cluster_client, brc_infra):
        response = cluster_client.get(reverse(self.URL))
        assert response.context["show_all_qos"] is False

    def test_show_all_qos_true_when_param_is_1(self, cluster_client, brc_infra):
        response = cluster_client.get(reverse(self.URL), {"show_all_qos": "1"})
        assert response.context["show_all_qos"] is True

    def test_show_all_qos_false_when_param_is_not_1(self, cluster_client, brc_infra):
        response = cluster_client.get(reverse(self.URL), {"show_all_qos": "0"})
        assert response.context["show_all_qos"] is False

    # ── caching behaviour ─────────────────────────────────────────────────────

    def test_cache_hit_skips_db(self, cluster_client, brc_infra):
        brc_infra["cache"].get.return_value = {
            "rows": [],
            "generated_at": "2025-01-01 00:00 UTC",
        }
        cluster_client.get(reverse(self.URL))
        brc_infra["conn"].cursor.assert_not_called()

    def test_result_stored_in_cache_on_miss(self, cluster_client, brc_infra):
        cluster_client.get(reverse(self.URL))
        assert brc_infra["cache"].set.called

    def test_show_all_qos_scopes_cache_key(self, cluster_client, brc_infra):
        # Collect the cache keys used for filtered vs. all-QoS requests.
        recorded_keys = []
        brc_infra["cache"].set.side_effect = lambda key, val, ttl: recorded_keys.append(
            key
        )

        cluster_client.get(reverse(self.URL))
        cluster_client.get(reverse(self.URL), {"show_all_qos": "1"})

        assert len(recorded_keys) == 2
        assert recorded_keys[0] != recorded_keys[1]
        assert "filtered" in recorded_keys[0]
        assert "all" in recorded_keys[1]

    # ── error handling ────────────────────────────────────────────────────────

    def test_db_error_sets_error_context(self, cluster_client, brc_infra):
        brc_infra["conn"].cursor.side_effect = OperationalError("db down")
        response = cluster_client.get(reverse(self.URL))
        assert response.status_code == 200
        assert "error" in response.context

    def test_db_error_does_not_set_rows(self, cluster_client, brc_infra):
        brc_infra["conn"].cursor.side_effect = OperationalError("db down")
        response = cluster_client.get(reverse(self.URL))
        assert "rows" not in response.context

    # ── row shape ─────────────────────────────────────────────────────────────

    def test_rows_have_expected_keys(self, cluster_client, brc_infra):
        brc_infra["cursor"].fetchall.return_value = [
            ("savio2", "savio_normal", 100, 5.0, 15.0)
        ]
        response = cluster_client.get(reverse(self.URL))
        rows = response.context["rows"]
        assert len(rows) == 1
        assert {"partition", "qos", "jobs", "p50_display", "p90_display"} <= rows[
            0
        ].keys()

    def test_detail_table_sorts_on_minutes_and_groups_by_partition(
        self, cluster_client, brc_infra
    ):
        brc_infra["cursor"].fetchall.return_value = [
            ("savio2", "savio_normal", 100, 697.1, 1440.0),
            ("savio2", "savio_debug", 50, 2.0, None),
        ]
        content = cluster_client.get(reverse(self.URL)).content.decode()
        # Sort keys are minutes, so "11h 37m" doesn't sort before "27m" as text.
        assert 'data-order="697.1"' in content
        assert 'data-order="2.0"' in content
        assert "dataTables.rowGroup" in content

    def test_none_wait_time_displayed_as_na(self, cluster_client, brc_infra):
        brc_infra["cursor"].fetchall.return_value = [
            ("savio2", "savio_normal", 5, None, None)
        ]
        response = cluster_client.get(reverse(self.URL))
        row = response.context["rows"][0]
        assert row["p50_display"] == "N/A"
        assert row["p90_display"] == "N/A"


@pytest.mark.component
class TestGpuQueueWaitTimesView:
    URL = "analytics:gpu-queue-wait-times"

    def test_page_title_is_gpu(self, cluster_client, brc_infra):
        response = cluster_client.get(reverse(self.URL))
        assert response.context["page_title"] == "GPU Queue Wait Times"

    def test_default_days_is_30(self, cluster_client, brc_infra):
        response = cluster_client.get(reverse(self.URL))
        assert response.context["days"] == 30

    def test_valid_days_param_respected(self, cluster_client, brc_infra):
        response = cluster_client.get(reverse(self.URL), {"days": "180"})
        assert response.context["days"] == 180

    def test_invalid_days_falls_back(self, cluster_client, brc_infra):
        response = cluster_client.get(reverse(self.URL), {"days": "7"})
        assert response.context["days"] == 30

    def test_show_all_qos_false_by_default(self, cluster_client, brc_infra):
        response = cluster_client.get(reverse(self.URL))
        assert response.context["show_all_qos"] is False

    def test_show_all_qos_true_when_param_is_1(self, cluster_client, brc_infra):
        response = cluster_client.get(reverse(self.URL), {"show_all_qos": "1"})
        assert response.context["show_all_qos"] is True

    def test_cache_hit_skips_db(self, cluster_client, brc_infra):
        brc_infra["cache"].get.return_value = {
            "rows": [],
            "generated_at": "2025-01-01 00:00 UTC",
        }
        cluster_client.get(reverse(self.URL))
        brc_infra["conn"].cursor.assert_not_called()

    def test_result_stored_in_cache_on_miss(self, cluster_client, brc_infra):
        cluster_client.get(reverse(self.URL))
        assert brc_infra["cache"].set.called

    def test_db_error_sets_error_context(self, cluster_client, brc_infra):
        brc_infra["conn"].cursor.side_effect = OperationalError("db down")
        response = cluster_client.get(reverse(self.URL))
        assert response.status_code == 200
        assert "error" in response.context

    def test_rows_have_expected_keys(self, cluster_client, brc_infra):
        brc_infra["cursor"].fetchall.return_value = [
            ("savio3_gpu", "savio_gpu", 50, 10.0, 30.0)
        ]
        response = cluster_client.get(reverse(self.URL))
        rows = response.context["rows"]
        assert len(rows) == 1
        assert {"partition", "qos", "jobs", "p50_display", "p90_display"} <= rows[
            0
        ].keys()


@pytest.mark.component
class TestEmptyResult:
    URL = "analytics:gpu-queue-wait-times"

    def test_no_rows_shows_a_message_not_charts(self, cluster_client, brc_infra):
        brc_infra["cursor"].fetchall.return_value = []
        content = cluster_client.get(reverse(self.URL)).content
        assert b"No queue wait data" in content
        assert b'id="wt-rows"' not in content
        assert b"JSON.parse" not in content


@pytest.mark.component
class TestAllQosAccess:
    URL = "analytics:cpu-queue-wait-times"

    def test_cluster_user_can_show_all_qos(self, cluster_client, brc_infra):
        response = cluster_client.get(reverse(self.URL), {"show_all_qos": "1"})
        assert response.context["show_all_qos"] is True
        sql = brc_infra["cursor"].execute.call_args.args[0]
        assert "qos LIKE" not in sql
        assert b"All, including condos" in response.content

    def test_shared_qos_filter_applies_by_default(self, cluster_client, brc_infra):
        response = cluster_client.get(reverse(self.URL))
        assert response.context["show_all_qos"] is False
        sql = brc_infra["cursor"].execute.call_args.args[0]
        assert "qos LIKE" in sql
        assert b"All, including condos" in response.content
