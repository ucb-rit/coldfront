# MyBRC/MyLRC User Portal

The MyBRC User Portal is an access management system for UC Berkeley Research IT's Berkeley Research Computing program. It enables users to create or join projects, gain access to the clusters managed by BRC, view the statuses of their requests and access, view their allocation quotas and usages, and update personal information. It enable administrators to handle these requests and manage users and projects.

The MyLRC User Portal is a second instance of the same system, developed for Lawrence Berkeley National Laboratory's Laboratory Research Computing program.

The portal is implemented on top of a fork of [ColdFront](https://coldfront.readthedocs.io/en/latest/).

## Getting started

1. After cloning the repository, prevent Git from detecting changes to file permissions.

   ```bash
   git config core.fileMode false
   ```

2. Install host development tools and register the pre-commit hooks.

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements-dev.txt
   pre-commit install                        # hooks on staged files
   pre-commit install --hook-type commit-msg # hooks on commit messages
   ```

3. Select one of the following options for setting up a development environment.

   - [Docker](bootstrap/development/docker/README.md) (Recommended)
   - [Vagrant VM on VirtualBox](bootstrap/development/docs/vagrant-vm-README.md)

## Testing

All tests run under pytest. Django `TestCase` tests are marked `acceptance` automatically; newer tests are marked `unit` or `component`. In the development environment:

```bash
pytest -m unit                  # fast; no database
pytest -m component             # uses the test database
pytest coldfront/core/project   # everything under a path, including slow acceptance tests
```

CI splits the suite into groups balanced by test duration (pytest-split), using the committed `.test_durations` file. Tests missing from that file are assigned the average duration, so balance drifts as tests are added.

**Refresh `.test_durations`** when the `test (n/3)` job times in a CI run differ by more than a minute or so, or at least every few months:

1. Download the `test-durations-1`, `-2`, and `-3` artifacts from a recent green run on `develop`.
2. Merge them and commit the result:

   ```bash
   jq -s -S --indent 4 add test-durations-*/.test_durations > .test_durations
   ```

## Documentation

Documentation resides in a separate repository. Please request access.

### Miscellaneous Topics

- [Deployment](bootstrap/ansible/README.md)
- [REST API](coldfront/api/README.md)

## License

ColdFront is released under the GPLv3 license. See the LICENSE file.
