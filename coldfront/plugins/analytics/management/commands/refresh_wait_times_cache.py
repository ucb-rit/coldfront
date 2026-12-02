"""An admin command that refreshes the cached queue wait times. Schedule it
externally; results expire after --ttl-minutes."""

import logging

from django.core.management.base import BaseCommand

from coldfront.plugins.analytics import wait_times
from coldfront.plugins.analytics.tasks import refresh_wait_times_cache


class Command(BaseCommand):
    help = (
        "Recompute every queue wait time page, window and QoS setting, and "
        "cache the results, so that users never wait for the query."
    )
    logger = logging.getLogger("coldfront.commands")

    def add_arguments(self, parser):
        parser.add_argument(
            "--ttl-minutes",
            default=wait_times.TTL_SECONDS // 60,
            help=(
                "How long to keep each result, in minutes "
                f"(default: {wait_times.TTL_SECONDS // 60})."
            ),
            type=int,
        )

    def handle(self, *args, **options):
        refreshed = refresh_wait_times_cache(ttl_seconds=options["ttl_minutes"] * 60)
        self.logger.info(f"Refreshed {refreshed} cached queue wait time results.")
