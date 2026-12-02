"""Unit tests for the Prometheus HTTP API client."""

from unittest.mock import MagicMock, patch

import pytest
import requests

from coldfront.plugins.cluster_status.prometheus import (
    PrometheusClient,
    PrometheusError,
)


def _response(status_code=200, body=None, json_error=False):
    response = MagicMock(status_code=status_code)
    if json_error:
        response.json.side_effect = ValueError("not JSON")
    else:
        response.json.return_value = body
    return response


def _success(result_type, result):
    return {"status": "success", "data": {"resultType": result_type, "result": result}}


@pytest.mark.unit
class TestQuery:
    @patch("coldfront.plugins.cluster_status.prometheus.requests.get")
    def test_parses_vector(self, mock_get):
        mock_get.return_value = _response(
            body=_success(
                "vector",
                [{"metric": {"partition": "savio3"}, "value": [1700000000, "42"]}],
            )
        )
        series = PrometheusClient("http://vm:8428/").query("up")
        assert len(series) == 1
        assert series[0].labels == {"partition": "savio3"}
        assert series[0].value == 42.0
        mock_get.assert_called_once_with(
            "http://vm:8428/api/v1/query", params={"query": "up"}, timeout=5
        )

    @patch("coldfront.plugins.cluster_status.prometheus.requests.get")
    def test_nan_and_inf_become_none(self, mock_get):
        mock_get.return_value = _response(
            body=_success(
                "vector",
                [
                    {"metric": {"a": "1"}, "value": [1, "NaN"]},
                    {"metric": {"a": "2"}, "value": [1, "+Inf"]},
                ],
            )
        )
        series = PrometheusClient("http://vm:8428").query("up")
        assert [item.value for item in series] == [None, None]

    @patch("coldfront.plugins.cluster_status.prometheus.requests.get")
    def test_rejects_wrong_result_type(self, mock_get):
        mock_get.return_value = _response(body=_success("matrix", []))
        with pytest.raises(PrometheusError):
            PrometheusClient("http://vm:8428").query("up")


@pytest.mark.unit
class TestQueryRange:
    @patch("coldfront.plugins.cluster_status.prometheus.requests.get")
    def test_parses_matrix(self, mock_get):
        mock_get.return_value = _response(
            body=_success(
                "matrix",
                [{"metric": {"a": "1"}, "values": [[100, "1"], [200, "NaN"]]}],
            )
        )
        series = PrometheusClient("http://vm:8428").query_range("up", 0, 200, 100)
        assert series[0].values == [(100.0, 1.0), (200.0, None)]
        mock_get.assert_called_once_with(
            "http://vm:8428/api/v1/query_range",
            params={"query": "up", "start": 0, "end": 200, "step": 100},
            timeout=5,
        )


@pytest.mark.unit
class TestErrors:
    @patch("coldfront.plugins.cluster_status.prometheus.requests.get")
    def test_connection_error(self, mock_get):
        mock_get.side_effect = requests.ConnectionError("refused")
        with pytest.raises(PrometheusError):
            PrometheusClient("http://vm:8428").query("up")

    @patch("coldfront.plugins.cluster_status.prometheus.requests.get")
    def test_non_json_response(self, mock_get):
        mock_get.return_value = _response(status_code=502, json_error=True)
        with pytest.raises(PrometheusError):
            PrometheusClient("http://vm:8428").query("up")

    @patch("coldfront.plugins.cluster_status.prometheus.requests.get")
    def test_error_status(self, mock_get):
        mock_get.return_value = _response(
            status_code=400, body={"status": "error", "error": "bad query"}
        )
        with pytest.raises(PrometheusError, match="bad query"):
            PrometheusClient("http://vm:8428").query("up(")
