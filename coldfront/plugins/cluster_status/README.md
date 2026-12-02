# cluster_status

A page showing current cluster conditions and the viewer's own load: partition capacity, node and GPU availability, the viewer's running and pending jobs, and their projects' load.

The portal reads the data from a Prometheus-compatible query API (VictoriaMetrics, Mimir or Prometheus). It never exposes that API to the browser. Results are filtered to the viewer twice:

1. The viewer's username or active projects are substituted into the query.
2. Every returned series is checked by its `user` and `account` labels.

See `queries.py` for the queries and their scopes.

## Settings

| Environment variable | Default | Meaning |
|---|---|---|
| `HPCS__PLUGIN_CLUSTER_STATUS_ENABLED` | `false` | Install the plugin |
| `HPCS__PLUGIN_CLUSTER_STATUS_PROMETHEUS_URL` | `http://127.0.0.1:8428` | Base URL of the query API |
| `HPCS__PLUGIN_CLUSTER_STATUS_STATUSPAGE_URL` | empty | Link to the public status page; hidden when empty |

Optional Django settings:
- `CLUSTER_STATUS_TIMEOUT_SECONDS` (default 5) is the per-query timeout.
- `CLUSTER_STATUS_STALE_AFTER_SECONDS` (default 180) is how old the newest sample may be before the page shows nothing.

## Access

Only members of the `cluster_status_viewers` group can see the page and its menu item. Being staff or a superuser doesn't grant access. Add people to the group to widen access.

## Local development

`bootstrap/development/docker/docker-compose.victoriametrics_extension.yml` adds two services and enables the plugin on `web`, `app-shell` and `qcluster`:

- a VictoriaMetrics instance
- a seeder that loads synthetic Slurm series for every active user and project in the local database, then writes a current sample every minute

Run it with the base compose file:

```bash
echo "EXTENSIONS := victoriametrics" >> local.mk
make up-d
```

Then add your dev user to `cluster_status_viewers` and open `/cluster-status/`. On a full database dump, the first seed takes a few minutes; until it finishes, the page shows "Unavailable" or "Out of date".

To seed by hand instead (`DEBUG` only):

```bash
python manage.py seed_cluster_status_dev_data           # 24h of history plus one current sample
python manage.py seed_cluster_status_dev_data --follow  # then a current sample every minute
```

The synthetic data uses generic partition names. It also includes a few users and accounts that aren't in the database (`seed_other_*`), which must never appear on the page.
