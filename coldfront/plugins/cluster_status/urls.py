from django.urls import path

from .views import ClusterStatusView

app_name = "cluster_status"

urlpatterns = [
    path("", ClusterStatusView.as_view(), name="cluster-status"),
]
