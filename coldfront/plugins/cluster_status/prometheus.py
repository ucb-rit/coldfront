"""Minimal client for the Prometheus HTTP query API.

VictoriaMetrics, Mimir and Prometheus all serve this API, so the plugin can
point at any of them by changing CLUSTER_STATUS_PROMETHEUS_URL.
"""

from dataclasses import dataclass, field
import math

import requests


class PrometheusError(Exception):
    """The backend could not be reached or did not return a result."""


@dataclass
class Series:
    """One series from a query result.

    ``value`` is set for instant queries and ``values`` for range queries.
    NaN and infinite samples become None, because they can't be serialized
    to JSON for the page.
    """

    labels: dict
    value: float | None = None
    values: list[tuple[float, float | None]] = field(default_factory=list)


def _to_float(raw):
    number = float(raw)
    if math.isnan(number) or math.isinf(number):
        return None
    return number


class PrometheusClient:
    def __init__(self, base_url, timeout=5):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def query(self, expr):
        """Run an instant query and return a list of Series."""
        data = self._get("/api/v1/query", {"query": expr})
        if data["resultType"] != "vector":
            raise PrometheusError(f"Expected a vector, got {data['resultType']}.")
        return [
            Series(labels=item["metric"], value=_to_float(item["value"][1]))
            for item in data["result"]
        ]

    def query_range(self, expr, start, end, step):
        """Run a range query over [start, end] (Unix seconds) at ``step``
        seconds and return a list of Series."""
        data = self._get(
            "/api/v1/query_range",
            {"query": expr, "start": start, "end": end, "step": step},
        )
        if data["resultType"] != "matrix":
            raise PrometheusError(f"Expected a matrix, got {data['resultType']}.")
        return [
            Series(
                labels=item["metric"],
                values=[(float(ts), _to_float(raw)) for ts, raw in item["values"]],
            )
            for item in data["result"]
        ]

    def _get(self, path, params):
        try:
            response = requests.get(
                self.base_url + path, params=params, timeout=self.timeout
            )
        except requests.RequestException as e:
            raise PrometheusError(f"Request to {path} failed.") from e
        try:
            body = response.json()
        except ValueError as e:
            raise PrometheusError(
                f"Non-JSON response ({response.status_code}) from {path}."
            ) from e
        if response.status_code != 200 or body.get("status") != "success":
            raise PrometheusError(
                f"Query failed ({response.status_code}): {body.get('error', '')}"
            )
        return body["data"]
