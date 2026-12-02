"""Tests for the cluster status read layer: viewer scoping, the label
guard, and freshness."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from coldfront.plugins.cluster_status.prometheus import PrometheusError, Series
from coldfront.plugins.cluster_status.queries import (
    FRESHNESS_QUERY_NAME,
    QUERIES,
    RANGE_SECONDS,
    RANGE_STEP_SECONDS,
    Kind,
    Query,
    Scope,
)
from coldfront.plugins.cluster_status.selectors import (
    QueryResult,
    accounts_regex,
    build_expr,
    filter_series,
    get_cluster_status,
    get_freshness,
    get_viewer_accounts,
    promql_string,
    run_query,
)
from coldfront.plugins.cluster_status.tests.pytest.fakes import FakeClient

NOW = 1_800_000_000.0

USER_QUERY = Query("u", 'm{user="$user"}', Scope.USER)
ACCOUNT_QUERY = Query("a", 'm{account=~"$accounts"}', Scope.ACCOUNT)
CLUSTER_QUERY = Query("c", "m", Scope.CLUSTER)
RANGE_QUERY = Query("r", "m", Scope.CLUSTER, Kind.RANGE)


def _viewer(username="alice"):
    return SimpleNamespace(username=username)


# ── Escaping and expression building ─────────────────────────────────────────


@pytest.mark.unit
class TestEscaping:
    def test_promql_string_escapes_quotes_and_backslashes(self):
        assert promql_string('a"b\\c') == 'a\\"b\\\\c'

    def test_accounts_regex_is_an_alternation(self):
        assert accounts_regex(["fc_a", "ac_b"]) == "fc_a|ac_b"

    def test_accounts_regex_escapes_metacharacters(self):
        # re.escape gives "fc\.a" and "co\|b"; each backslash is then
        # doubled for the PromQL string literal.
        assert accounts_regex(["fc.a", "co|b"]) == "fc\\\\.a|co\\\\|b"


@pytest.mark.unit
class TestBuildExpr:
    def test_user_scope_substitutes_username(self):
        assert build_expr(USER_QUERY, username="alice") == 'm{user="alice"}'

    def test_user_scope_escapes_username(self):
        assert build_expr(USER_QUERY, username='a"}') == 'm{user="a\\"}"}'

    def test_account_scope_substitutes_accounts(self):
        expr = build_expr(ACCOUNT_QUERY, accounts=["fc_a", "ac_b"])
        assert expr == 'm{account=~"fc_a|ac_b"}'

    def test_account_scope_without_accounts_returns_none(self):
        # An empty alternation would match every account.
        assert build_expr(ACCOUNT_QUERY, accounts=[]) is None

    def test_cluster_scope_is_unchanged(self):
        assert build_expr(CLUSTER_QUERY) == "m"


@pytest.mark.unit
class TestRegistry:
    @pytest.mark.parametrize("query", list(QUERIES.values()), ids=lambda q: q.name)
    def test_scoped_queries_carry_their_placeholder(self, query):
        if query.scope is Scope.USER:
            assert 'user="$user"' in query.expr
        elif query.scope is Scope.ACCOUNT:
            assert 'account=~"$accounts"' in query.expr
        else:
            assert "$" not in query.expr


# ── The label guard ──────────────────────────────────────────────────────────


@pytest.mark.unit
class TestFilterSeries:
    def test_cluster_scope_drops_user_and_account_labels(self):
        series = [
            Series(labels={"partition": "savio3"}),
            Series(labels={"user": "bob"}),
            Series(labels={"account": "fc_x"}),
        ]
        kept = filter_series(CLUSTER_QUERY, series)
        assert [item.labels for item in kept] == [{"partition": "savio3"}]

    def test_user_scope_keeps_only_the_viewer(self):
        series = [
            Series(labels={"user": "alice"}),
            Series(labels={"user": "bob"}),
            Series(labels={}),
        ]
        kept = filter_series(USER_QUERY, series, username="alice")
        assert [item.labels for item in kept] == [{"user": "alice"}]

    def test_account_scope_keeps_only_viewer_accounts(self):
        series = [
            Series(labels={"account": "fc_a"}),
            Series(labels={"account": "fc_other"}),
            Series(labels={}),
        ]
        kept = filter_series(ACCOUNT_QUERY, series, accounts={"fc_a"})
        assert [item.labels for item in kept] == [{"account": "fc_a"}]


# ── Running queries ──────────────────────────────────────────────────────────


@pytest.mark.unit
class TestRunQuery:
    def test_instant_query_is_filtered(self):
        client = FakeClient(
            {
                'm{user="alice"}': [
                    Series(labels={"user": "alice"}, value=1.0),
                    Series(labels={"user": "bob"}, value=2.0),
                ]
            }
        )
        result = run_query(USER_QUERY, _viewer(), client, now=NOW)
        assert [item.labels["user"] for item in result.series] == ["alice"]
        assert client.calls == [("query", 'm{user="alice"}')]

    def test_range_query_uses_the_trend_window(self):
        client = FakeClient()
        run_query(RANGE_QUERY, _viewer(), client, now=NOW)
        assert client.calls == [
            ("query_range", "m", NOW - RANGE_SECONDS, NOW, RANGE_STEP_SECONDS)
        ]

    def test_range_query_uses_its_own_window(self):
        client = FakeClient()
        weekly = Query("w", "m", Scope.CLUSTER, Kind.RANGE, 7 * 86400, 3600)
        run_query(weekly, _viewer(), client, now=NOW)
        assert client.calls == [("query_range", "m", NOW - 7 * 86400, NOW, 3600)]

    def test_no_accounts_sends_no_query(self):
        client = FakeClient()
        result = run_query(ACCOUNT_QUERY, _viewer(), client, accounts=[], now=NOW)
        assert result == QueryResult()
        assert client.calls == []

    def test_backend_error_is_reported_not_raised(self):
        client = FakeClient({"m": PrometheusError("down")})
        result = run_query(CLUSTER_QUERY, _viewer(), client, now=NOW)
        assert result.error == "unavailable"
        assert result.series == []


# ── Freshness ────────────────────────────────────────────────────────────────


@pytest.mark.unit
class TestGetFreshness:
    def _result(self, value):
        return QueryResult(series=[Series(labels={}, value=value)])

    def test_recent_sample_is_fresh(self):
        freshness = get_freshness(
            self._result(NOW - 60), now=NOW, stale_after_seconds=180
        )
        assert freshness.state == "fresh"
        assert freshness.age_seconds == 60

    def test_old_sample_is_stale(self):
        freshness = get_freshness(
            self._result(NOW - 600), now=NOW, stale_after_seconds=180
        )
        assert freshness.state == "stale"
        assert freshness.last_sample_at is not None

    @pytest.mark.parametrize(
        "result",
        [
            QueryResult(error="unavailable"),
            QueryResult(),
            QueryResult(series=[Series(labels={}, value=None)]),
        ],
        ids=["error", "no-series", "nan"],
    )
    def test_no_usable_sample_is_unknown(self, result):
        assert get_freshness(result, now=NOW).state == "unknown"


@pytest.mark.unit
class TestGetClusterStatus:
    freshness_expr = QUERIES[FRESHNESS_QUERY_NAME].expr

    @patch(
        "coldfront.plugins.cluster_status.selectors.get_viewer_accounts",
        return_value=["fc_a"],
    )
    def test_fresh_data_runs_every_query(self, _accounts):
        client = FakeClient({self.freshness_expr: [Series(labels={}, value=NOW - 30)]})
        status = get_cluster_status(_viewer(), client=client, now=NOW)
        assert status.freshness.state == "fresh"
        assert set(status.results) == set(QUERIES) - {FRESHNESS_QUERY_NAME}
        assert status.accounts == ["fc_a"]
        assert len(client.calls) == len(QUERIES)

    @patch("coldfront.plugins.cluster_status.selectors.get_viewer_accounts")
    def test_stale_data_runs_nothing_else(self, accounts):
        client = FakeClient(
            {self.freshness_expr: [Series(labels={}, value=NOW - 3600)]}
        )
        status = get_cluster_status(_viewer(), client=client, now=NOW)
        assert status.freshness.state == "stale"
        assert len(client.calls) == 1
        assert all(result == QueryResult() for result in status.results.values())
        accounts.assert_not_called()

    @patch("coldfront.plugins.cluster_status.selectors.get_viewer_accounts")
    def test_unreachable_backend_costs_one_query(self, _accounts):
        client = FakeClient({self.freshness_expr: PrometheusError("down")})
        status = get_cluster_status(_viewer(), client=client, now=NOW)
        assert status.freshness.state == "unknown"
        assert len(client.calls) == 1


# ── Project membership ───────────────────────────────────────────────────────


@pytest.mark.component
class TestGetViewerAccounts:
    def test_only_active_memberships(self, regular_user, make_membership):
        make_membership(regular_user, "fc_active")
        make_membership(regular_user, "fc_removed", status="Removed")
        make_membership(regular_user, "ac_pending", status="Pending - Add")
        assert get_viewer_accounts(regular_user) == ["fc_active"]

    def test_other_users_projects_are_excluded(
        self, regular_user, staff_user, make_membership
    ):
        make_membership(staff_user, "fc_staff")
        assert get_viewer_accounts(regular_user) == []
