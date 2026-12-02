from coldfront.plugins.cluster_status.permissions import user_can_view_cluster_status


def cluster_status_nav_visibility(request):
    """Inject CLUSTER_STATUS_VISIBLE into every template context.

    Delegates to user_can_view_cluster_status, the single source of truth for
    who may access the cluster status page.
    """
    return {"CLUSTER_STATUS_VISIBLE": user_can_view_cluster_status(request.user)}
