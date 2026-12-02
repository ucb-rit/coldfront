import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
import requests

from coldfront.core.project.models import ProjectUser
from coldfront.core.utils.common import import_from_settings
from coldfront.plugins.cluster_status.dev_data import history_lines_at, lines_at

# Lines per import request.
_CHUNK = 20000


class Command(BaseCommand):
    help = (
        "Development only. Load synthetic Slurm exporter series into the "
        "VictoriaMetrics the cluster status page reads, for every active "
        "user and project in the local database. With --follow, keep "
        "writing a current sample, like a live exporter."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--hours",
            type=int,
            default=7 * 24,
            help="Hours of history to generate (default: 168, the longest trend).",
        )
        parser.add_argument(
            "--step",
            type=int,
            default=300,
            help="Seconds between historical samples (default: 300).",
        )
        parser.add_argument(
            "--follow",
            action="store_true",
            help="After seeding, write a current sample every --interval seconds.",
        )
        parser.add_argument(
            "--interval",
            type=int,
            default=60,
            help="Seconds between samples with --follow (default: 60).",
        )

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("This command only runs with DEBUG enabled.")
        self.base_url = import_from_settings(
            "CLUSTER_STATUS_PROMETHEUS_URL", "http://127.0.0.1:8428"
        ).rstrip("/")

        memberships = ProjectUser.objects.filter(status__name="Active")
        users = sorted(set(memberships.values_list("user__username", flat=True)))
        accounts = sorted(
            set(
                memberships.exclude(project__name=None).values_list(
                    "project__name", flat=True
                )
            )
        )

        self._delete_existing()
        now = time.time()
        lines = []
        ts = now - options["hours"] * 3600
        while ts < now:
            lines.extend(history_lines_at(ts))
            ts += options["step"]
        self._import(lines)
        self.stdout.write(
            f"Wrote {len(lines):,} historical samples to {self.base_url}."
        )

        # Write the current sample after the history, which can take minutes
        # to import from a full database dump; a sample stamped before the
        # import would already be stale.
        self._import(lines_at(time.time(), users, accounts))
        self.stdout.write(
            self.style.SUCCESS(
                f"Wrote current samples for {len(users)} users and "
                f"{len(accounts)} projects."
            )
        )
        if not options["follow"]:
            return
        self.stdout.write(f"Writing current samples every {options['interval']}s.")
        while True:
            time.sleep(options["interval"])
            self._import(lines_at(time.time(), users, accounts))

    def _delete_existing(self):
        response = requests.post(
            self.base_url + "/api/v1/admin/tsdb/delete_series",
            params={"match[]": '{__name__=~"slurm_.+"}'},
            timeout=30,
        )
        if response.status_code not in (200, 204):
            raise CommandError(
                f"Deleting existing series failed ({response.status_code})."
            )

    def _import(self, lines):
        for i in range(0, len(lines), _CHUNK):
            body = "\n".join(lines[i : i + _CHUNK]) + "\n"
            try:
                response = requests.post(
                    self.base_url + "/api/v1/import/prometheus",
                    data=body.encode(),
                    timeout=30,
                )
            except requests.RequestException as e:
                raise CommandError(f"Could not reach {self.base_url}: {e}") from e
            if response.status_code not in (200, 204):
                raise CommandError(
                    f"Import failed ({response.status_code}): {response.text[:200]}"
                )
