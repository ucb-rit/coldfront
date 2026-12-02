from coldfront.plugins.analytics.permissions import (
    user_can_view_analytics,
    user_can_view_wait_times,
)


def analytics_nav_visibility(request):
    """Inject ANALYTICS_VISIBLE and WAIT_TIMES_VISIBLE into every template
    context.

    Delegates to the permissions module, the single source of truth for who
    may access which analytics pages.
    """
    return {
        "ANALYTICS_VISIBLE": user_can_view_analytics(request.user),
        "WAIT_TIMES_VISIBLE": user_can_view_wait_times(request.user),
    }
