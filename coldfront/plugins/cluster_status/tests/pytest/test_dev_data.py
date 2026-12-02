"""Unit tests for the synthetic dev data generator."""

import re

import pytest

from coldfront.plugins.cluster_status.dev_data import (
    DEPLOYED_METRICS,
    OTHER_ACCOUNTS,
    OTHER_USERS,
    history_lines_at,
    lines_at,
)

TS = 1_800_000_000.0
LINE = re.compile(r'^[a-z_]+\{(?:[a-z_]+="[^"]*",?)+\} -?[0-9.e+-]+ [0-9]+$')


@pytest.mark.unit
class TestLinesAt:
    def test_lines_are_prometheus_text_with_millisecond_timestamps(self):
        lines = lines_at(TS, ["alice"], ["fc_a"])
        assert lines
        for line in lines:
            assert LINE.match(line), line
            assert line.endswith(str(int(TS * 1000)))

    def test_is_deterministic(self):
        assert lines_at(TS, ["alice"], ["fc_a"]) == lines_at(TS, ["alice"], ["fc_a"])

    def test_includes_entities_outside_the_database(self):
        # Users and accounts may be idle at a given time, so check across a day.
        day = "\n".join(
            "\n".join(lines_at(TS + hour * 3600, [], [])) for hour in range(24)
        )
        assert any(f'user="{user}"' in day for user in OTHER_USERS)
        assert any(f'account="{account}"' in day for account in OTHER_ACCOUNTS)


@pytest.mark.unit
class TestHistoryLinesAt:
    def test_leaves_out_per_user_and_per_account_load(self):
        text = "\n".join(history_lines_at(TS))
        assert "slurm_user_" not in text
        assert "slurm_account_" not in text
        assert "slurm_partition_jobs_pending" in text
        assert "slurm_nodes_drain" in text


@pytest.mark.unit
class TestDeployedMetrics:
    def test_emits_only_metrics_the_deployed_exporter_publishes(self):
        # Across a day, so idle users and accounts don't hide any metric.
        names = {
            line.split("{", 1)[0]
            for hour in range(24)
            for line in lines_at(TS + hour * 3600, ["alice"], ["fc_a"])
        }
        assert names <= DEPLOYED_METRICS, names - DEPLOYED_METRICS
