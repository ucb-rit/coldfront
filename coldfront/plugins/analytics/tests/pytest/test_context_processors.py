"""Tests for analytics nav visibility."""

from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory
import pytest

from coldfront.plugins.analytics.context_processors import analytics_nav_visibility


def _context(user):
    request = RequestFactory().get("/")
    request.user = user
    return analytics_nav_visibility(request)


@pytest.mark.component
class TestAnalyticsNavVisibility:
    def test_cluster_user_sees_wait_times_only(self, cluster_user):
        context = _context(cluster_user)
        assert context["WAIT_TIMES_VISIBLE"] is True
        assert context["ANALYTICS_VISIBLE"] is False

    def test_user_without_cluster_access_sees_neither(self, regular_user):
        context = _context(regular_user)
        assert context["WAIT_TIMES_VISIBLE"] is False
        assert context["ANALYTICS_VISIBLE"] is False

    def test_viewer_sees_both(self, analytics_viewer):
        context = _context(analytics_viewer)
        assert context["WAIT_TIMES_VISIBLE"] is True
        assert context["ANALYTICS_VISIBLE"] is True

    def test_anonymous_sees_neither(self):
        context = _context(AnonymousUser())
        assert context["WAIT_TIMES_VISIBLE"] is False
        assert context["ANALYTICS_VISIBLE"] is False
