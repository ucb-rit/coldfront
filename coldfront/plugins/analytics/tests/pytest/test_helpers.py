"""Unit tests for the analytics SQL filters."""

from unittest.mock import patch

from django.core.exceptions import ImproperlyConfigured
import pytest

from coldfront.plugins.analytics.filters import (
    BRC_GPU_PARTITIONS,
    LRC_GPU_PARTITIONS,
    cluster_tag,
    cpu_partition_clause,
    cpu_qos_clause,
    deployment_partition_clause,
    gpu_partition_clause,
    gpu_qos_clause,
)
from coldfront.plugins.analytics.tests.pytest.flag_helpers import brc, lrc, neither

# ── cluster_tag ──────────────────────────────────────────────────────────────


@pytest.mark.unit
class TestClusterTag:
    def test_brc_flag_returns_brc(self):
        with patch("coldfront.plugins.analytics.filters.flag_enabled", side_effect=brc):
            assert cluster_tag() == "brc"

    def test_lrc_flag_returns_lrc(self):
        with patch("coldfront.plugins.analytics.filters.flag_enabled", side_effect=lrc):
            assert cluster_tag() == "lrc"

    def test_neither_flag_raises(self):
        with patch(
            "coldfront.plugins.analytics.filters.flag_enabled", side_effect=neither
        ):
            with pytest.raises(ImproperlyConfigured):
                cluster_tag()


# ── deployment_partition_clause ──────────────────────────────────────────────


@pytest.mark.unit
class TestDeploymentPartitionClause:
    def test_brc_uses_savio_prefix(self):
        with patch("coldfront.plugins.analytics.filters.flag_enabled", side_effect=brc):
            sql, params = deployment_partition_clause()
        assert sql == "AND partition LIKE %s"
        assert params == ["savio%"]

    def test_lrc_uses_lr_prefix(self):
        with patch("coldfront.plugins.analytics.filters.flag_enabled", side_effect=lrc):
            _, params = deployment_partition_clause()
        assert params == ["lr%"]

    def test_alias_qualifies_the_column(self):
        with patch("coldfront.plugins.analytics.filters.flag_enabled", side_effect=brc):
            sql, _ = deployment_partition_clause(alias="sj")
        assert sql == "AND sj.partition LIKE %s"

    def test_neither_raises(self):
        with patch(
            "coldfront.plugins.analytics.filters.flag_enabled", side_effect=neither
        ):
            with pytest.raises(ImproperlyConfigured):
                deployment_partition_clause()


# ── cpu_partition_clause ─────────────────────────────────────────────────────


@pytest.mark.unit
class TestCpuPartitionClause:
    def test_brc_leaves_out_gpu_partitions(self):
        with patch("coldfront.plugins.analytics.filters.flag_enabled", side_effect=brc):
            sql, params = cpu_partition_clause()
        assert sql == "AND partition LIKE %s AND partition NOT IN (%s, %s)"
        assert params == ["savio%", *BRC_GPU_PARTITIONS]

    def test_lrc_is_the_deployment_prefix(self):
        # LRC's GPU partitions (es*) don't match its prefix (lr%).
        with patch("coldfront.plugins.analytics.filters.flag_enabled", side_effect=lrc):
            assert cpu_partition_clause() == deployment_partition_clause()

    def test_neither_raises(self):
        with patch(
            "coldfront.plugins.analytics.filters.flag_enabled", side_effect=neither
        ):
            with pytest.raises(ImproperlyConfigured):
                cpu_partition_clause()


# ── gpu_partition_clause ─────────────────────────────────────────────────────


@pytest.mark.unit
class TestGpuPartitionClause:
    def test_brc_uses_brc_gpu_partitions(self):
        with patch("coldfront.plugins.analytics.filters.flag_enabled", side_effect=brc):
            sql, params = gpu_partition_clause()
        assert "IN" in sql
        assert set(params) == set(BRC_GPU_PARTITIONS)

    def test_lrc_uses_lrc_gpu_partitions(self):
        with patch("coldfront.plugins.analytics.filters.flag_enabled", side_effect=lrc):
            _, params = gpu_partition_clause()
        assert set(params) == set(LRC_GPU_PARTITIONS)

    def test_neither_raises(self):
        with patch(
            "coldfront.plugins.analytics.filters.flag_enabled", side_effect=neither
        ):
            with pytest.raises(ImproperlyConfigured):
                gpu_partition_clause()


# ── cpu_qos_clause ───────────────────────────────────────────────────────────


@pytest.mark.unit
class TestCpuQosClause:
    def test_brc_uses_savio_prefix(self):
        with patch("coldfront.plugins.analytics.filters.flag_enabled", side_effect=brc):
            _, params = cpu_qos_clause()
        assert params == ["savio%"]

    def test_lrc_uses_lr_prefix(self):
        with patch("coldfront.plugins.analytics.filters.flag_enabled", side_effect=lrc):
            _, params = cpu_qos_clause()
        assert params == ["lr%"]

    def test_neither_raises(self):
        with patch(
            "coldfront.plugins.analytics.filters.flag_enabled", side_effect=neither
        ):
            with pytest.raises(ImproperlyConfigured):
                cpu_qos_clause()


# ── gpu_qos_clause ───────────────────────────────────────────────────────────


@pytest.mark.unit
class TestGpuQosClause:
    def test_brc_uses_savio_prefix(self):
        with patch("coldfront.plugins.analytics.filters.flag_enabled", side_effect=brc):
            _, params = gpu_qos_clause()
        assert params == ["savio%"]

    def test_lrc_uses_es_prefix(self):
        with patch("coldfront.plugins.analytics.filters.flag_enabled", side_effect=lrc):
            _, params = gpu_qos_clause()
        assert params == ["es%"]

    def test_neither_raises(self):
        with patch(
            "coldfront.plugins.analytics.filters.flag_enabled", side_effect=neither
        ):
            with pytest.raises(ImproperlyConfigured):
                gpu_qos_clause()
