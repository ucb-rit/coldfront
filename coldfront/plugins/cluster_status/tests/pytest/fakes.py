"""Test doubles for cluster status plugin tests."""


class FakeClient:
    """Stand-in for PrometheusClient. Returns ``responses[expr]`` (a list of
    Series) for each query, or raises it if it is an exception, and records
    every call."""

    def __init__(self, responses=None):
        self.responses = responses or {}
        self.calls = []

    def query(self, expr):
        self.calls.append(("query", expr))
        return self._respond(expr)

    def query_range(self, expr, start, end, step):
        self.calls.append(("query_range", expr, start, end, step))
        return self._respond(expr)

    def _respond(self, expr):
        response = self.responses.get(expr, [])
        if isinstance(response, Exception):
            raise response
        return response
