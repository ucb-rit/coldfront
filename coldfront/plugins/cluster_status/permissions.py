def user_can_view_cluster_status(user):
    """Return True if user may access the cluster status page: members of the
    'cluster_status_viewers' group only. Being staff or a superuser doesn't
    grant access."""
    if not user.is_authenticated:
        return False
    return user.groups.filter(name="cluster_status_viewers").exists()
