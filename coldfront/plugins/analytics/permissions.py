from coldfront.core.allocation.utils import has_cluster_access


def user_can_view_wait_times(user):
    """Return True if user may access the queue wait time pages: users with
    cluster access, plus those who may view analytics.

    The pages show only partition and QoS aggregates, which cluster users can
    also get from Slurm.
    """
    if not user.is_authenticated:
        return False
    return has_cluster_access(user) or user_can_view_analytics(user)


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
