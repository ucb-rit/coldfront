"""Unit tests for shaping query results into panels."""

import pytest

from coldfront.plugins.cluster_status.panels import (
    gpu_summary,
    my_load,
    node_summary,
    partition_rows,
    project_rows,
    scratch_summary,
    service_rows,
    services_overall,
)
from coldfront.plugins.cluster_status.prometheus import Series
from coldfront.plugins.cluster_status.queries import FRESHNESS_QUERY_NAME, QUERIES
from coldfront.plugins.cluster_status.selectors import QueryResult


def _results(**overrides):
    results = {name: QueryResult() for name in QUERIES if name != FRESHNESS_QUERY_NAME}
    for name, series in overrides.items():
        results[name] = QueryResult(series=series)
    return results


def _s(name, value=None, values=(), **labels):
    return Series(labels={"__name__": name, **labels}, value=value, values=list(values))


@pytest.mark.unit
class TestPartitionRows:
    def test_groups_metrics_by_partition_sorted_by_name(self):
        rows = partition_rows(
            _results(
                partition_cpus=[
                    _s("slurm_partition_cpus_total", 200.0, partition="b"),
                    _s("slurm_partition_cpus_allocated", 50.0, partition="b"),
                    _s("slurm_partition_cpus_idle", 150.0, partition="b"),
                    _s("slurm_partition_cpus_total", 100.0, partition="a"),
                ],
                partition_jobs=[_s("slurm_partition_jobs_pending", 7.0, partition="b")],
                partition_jobs_pending_trend=[
                    _s(
                        "slurm_partition_jobs_pending",
                        values=[(10.0, 1.0)],
                        partition="b",
                    )
                ],
            )
        )
        assert [row["name"] for row in rows] == ["a", "b"]
        b = rows[1]
        assert b["cpus_usable"] == 200.0
        assert b["cpus_allocated_percent"] == 25.0
        assert b["jobs_pending"] == 7.0
        assert b["pending_trend"] == [[10000, 1.0]]
        assert rows[0]["cpus_allocated_percent"] is None

    def test_percent_is_of_available_cpus(self):
        # 20 CPUs are down or drained; they don't count as capacity.
        rows = partition_rows(
            _results(
                partition_cpus=[
                    _s("slurm_partition_cpus_total", 100.0, partition="a"),
                    _s("slurm_partition_cpus_allocated", 60.0, partition="a"),
                    _s("slurm_partition_cpus_idle", 20.0, partition="a"),
                    _s("slurm_partition_cpus_other", 20.0, partition="a"),
                ]
            )
        )
        assert rows[0]["cpus_usable"] == 80.0
        assert rows[0]["cpus_allocated_percent"] == 75.0


@pytest.mark.unit
class TestGpuSummary:
    def test_no_series_is_none(self):
        assert gpu_summary(_results()) is None

    def test_counts_and_trend(self):
        summary = gpu_summary(
            _results(
                gpus=[
                    _s("slurm_gpus_alloc", 30.0),
                    _s("slurm_gpus_idle", 10.0),
                    _s("slurm_gpus_total", 48.0),
                ],
                gpus_trend=[_s("slurm_gpus_idle", values=[(1.0, 10.0)])],
            )
        )
        assert summary["alloc_percent"] == 75.0
        assert summary["other"] is None
        assert summary["trend"] == {"alloc": [], "idle": [[1000, 10.0]]}


@pytest.mark.unit
class TestMyLoad:
    def test_missing_series_mean_zero(self):
        load = my_load(_results(my_load=[_s("slurm_user_jobs_running", 3.0, user="u")]))
        assert load["jobs_running"] == 3.0
        assert load["jobs_pending"] == 0


@pytest.mark.unit
class TestProjectRows:
    def test_every_project_gets_a_row(self):
        rows = project_rows(
            _results(
                my_projects=[_s("slurm_account_jobs_running", 2.0, account="fc_b")],
            ),
            ["fc_b", "fc_a"],
        )
        assert [row["name"] for row in rows] == ["fc_a", "fc_b"]
        assert rows[0]["jobs_running"] == 0
        assert rows[1]["jobs_running"] == 2.0

    def test_series_for_other_accounts_are_ignored(self):
        rows = project_rows(
            _results(my_projects=[_s("slurm_account_jobs_running", 9.0, account="x")]),
            ["fc_a"],
        )
        assert rows[0]["jobs_running"] == 0


@pytest.mark.unit
class TestNodeSummary:
    def test_no_series_is_none(self):
        assert node_summary(_results()) is None

    def test_counts_unavailable_states(self):
        summary = node_summary(
            _results(
                nodes=[
                    _s("slurm_nodes_alloc", 50.0),
                    _s("slurm_nodes_idle", 30.0),
                    _s("slurm_nodes_down", 3.0),
                    _s("slurm_nodes_drain", 4.0),
                    _s("slurm_nodes_maint", 1.0),
                    _s("slurm_nodes_resv", 2.0),
                ]
            )
        )
        assert summary == {"total": 90.0, "unavailable": 8.0}


@pytest.mark.unit
class TestServiceRows:
    def _probe(self, job, instance, value):
        return Series(labels={"job": job, "instance": instance}, value=value)

    def test_login_nodes_are_counted_together(self):
        rows = service_rows(
            _results(
                reachability=[
                    self._probe("blackbox_login", "a", 1.0),
                    self._probe("blackbox_login", "b", 0.0),
                    self._probe("blackbox_dtn", "d", 1.0),
                    self._probe("blackbox_ood", "o", 0.0),
                    self._probe("blackbox_user_portal", "p", 0.0),
                ]
            )
        )
        by_name = {row["name"]: row for row in rows}
        assert set(by_name) == {"Login nodes", "Data transfer node", "Open OnDemand"}
        assert by_name["Login nodes"] == {
            "name": "Login nodes",
            "state": "degraded",
            "up": 1,
            "total": 2,
        }
        assert by_name["Data transfer node"]["state"] == "up"
        assert by_name["Open OnDemand"]["state"] == "down"

    def test_no_probes_is_unknown(self):
        assert {row["state"] for row in service_rows(_results())} == {"unknown"}


@pytest.mark.unit
class TestScratchSummary:
    def test_no_series_is_none(self):
        assert scratch_summary(_results()) is None

    def test_percentages_and_levels(self):
        summary = scratch_summary(
            _results(
                scratch_space=[
                    _s("lustre_available_kilobytes", 5.0),
                    _s("lustre_capacity_kilobytes", 100.0),
                ],
                scratch_files=[
                    _s("lustre_inodes_free", 60.0),
                    _s("lustre_inodes_maximum", 100.0),
                ],
                scratch_space_trend=[Series(labels={}, values=[(1.0, 95.0)])],
            )
        )
        assert summary["space_percent"] == 95.0
        assert summary["space_level"] == "warning"
        assert summary["files_percent"] == 40.0
        assert summary["files_level"] == "ok"
        assert summary["trend"] == [[1000, 95.0]]

    def test_counts_targets_over_the_warning_threshold(self):
        summary = scratch_summary(
            _results(
                scratch_space=[
                    _s("lustre_available_kilobytes", 20.0),
                    _s("lustre_capacity_kilobytes", 100.0),
                ],
                scratch_space_targets=[
                    Series(labels={"target": "OST0000"}, value=80.0),
                    Series(labels={"target": "OST0001"}, value=94.0),
                    Series(labels={"target": "OST0002"}, value=97.0),
                ],
                scratch_files_targets=[
                    Series(labels={"target": "MDT0000"}, value=70.0)
                ],
            )
        )
        assert summary["space_level"] == "ok"  # overall is fine
        assert summary["space_targets"] == {"total": 3, "over": 2, "level": "critical"}
        assert summary["files_targets"] == {"total": 1, "over": 0, "level": None}

    def test_critical_above_96_percent(self):
        summary = scratch_summary(
            _results(
                scratch_space=[
                    _s("lustre_available_kilobytes", 3.0),
                    _s("lustre_capacity_kilobytes", 100.0),
                ]
            )
        )
        assert summary["space_level"] == "critical"
        assert summary["files_percent"] is None


@pytest.mark.unit
class TestServicesOverall:
    @pytest.mark.parametrize(
        "states,expected",
        [
            (["up", "up"], "up"),
            (["up", "unknown"], "unknown"),
            (["unknown", "degraded"], "degraded"),
            (["degraded", "down", "up"], "down"),
        ],
    )
    def test_worst_state_wins(self, states, expected):
        assert services_overall([{"state": state} for state in states]) == expected
