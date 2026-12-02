def user_can_view_wait_times(user):
    """Return True if user may access the queue wait time pages.

    These show only partition and QoS aggregates, so any authenticated user
    may see them.
    """
    return user.is_authenticated


def user_can_view_all_qos_wait_times(user):
    """Return True if user may see every QoS on the wait time pages, including
    condo and other per-group QoSes. Others see the shared QoSes only."""
    return user_can_view_analytics(user)


def user_can_view_analytics(user):
    """Return True if user may access analytics views.

    Grants access to superusers, staff, and members of the
    'analytics_viewers' group.  Anonymous users always return False.
    """
    if not user.is_authenticated:
        return False
    if user.is_superuser or user.is_staff:
        return True
    return user.groups.filter(name="analytics_viewers").exists()
