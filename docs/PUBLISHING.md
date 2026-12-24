# Publishing

How a release reaches PyPI and the website, and what a maintainer does by hand.

## Core PyPI release

The release pull request, the tag and the GitHub release are the source of the version. After the tag, the Release tail
workflow uploads the release's own wheel to PyPI and runs its acceptance on macOS and Linux: clean install, update from
the release before, and the app in real browsers. Its verdict is the file `acceptance.json` on the GitHub release.

By hand, only when that upload did not happen:

```bash
gh workflow run pypi.yml --ref vX.Y.Z
```

The workflow refuses branches, missing releases, tags outside main, version mismatches and incomplete core artifacts. It
publishes only `heinzel`; each plugin has its own release and its own PyPI project.

The trusted publisher is configured for the core repository, workflow `pypi.yml`, environment `pypi`. The environment
permits version tags only. No PyPI password or long-lived API token belongs in GitHub secrets or local configuration.
See [ADR 0079](adr/0079-core-pypi-trusted-publishing-is-isolated-from-builds.md) and the
[PyPI security model](https://docs.pypi.org/trusted-publishers/security-model/).

PyPI versions and files cannot be replaced. If a run reports a partial or duplicate upload, inspect the registry's actual
files before retrying. Do not hide an uncertain outcome with `skip-existing` or delete and recreate a version.

## Before advertising a new way to install

Show it on a clean machine with the exact release: install it, open the app, get a first useful result, change a setting,
add a plugin, update, uninstall, and find your settings kept. A recording names its release and platform and shows only
what is in that release.

## Website catalog pipeline

How the public website builds its plugin catalog, and how to build and check the site locally. Plugin authors need only the [catalog guide](guides/catalog.md).

### Refresh and publication

- Per-source project and blob limits, an aggregate project cap and a refresh API budget keep one topic repository from crowding out healthy entries.
- An incomplete discovery or a failure in a required source keeps the previously deployed site.
- Publication checks public visibility again for every included source. Removing a project or making it private takes effect on the next successful refresh.
- The Docs workflow refreshes public metadata hourly, on relevant changes to `main`, on manual dispatch and on release publication.
- It checks out current `main` for publication, so an older release cannot roll back site code.
- One production deployment queue serializes publication.
- Provider media recording is a separate explicit job and is never part of metadata refresh.
- No cross-repository publishing credential is required.
- The installation call to action advances only when a complete standard profile, matching release artifact hashes and the published core PyPI wheel can be verified.

The publishing boundary is in [ADR 0098](adr/0098-pages-showcases-the-product-and-discovers-public-plugin-metadata.md).

### Build and verify the website

```sh
make docs-site          # deterministic build from checked-in public metadata
make docs-site SERVE=1  # local preview with reload
make docs-site-check    # browser behavior, phone layouts, light/dark and accessibility
make docs-catalog       # explicit online refresh; needs gh authentication
```

`docs/_data/catalog.json` is the offline snapshot. `HZ_SITE_CATALOG=/path/to/catalog.json` selects another snapshot for a site build.
Unit tests use synthetic unknown projects and hostile metadata. Browser checks exercise the built site, including keyboard filtering and a catalog without JavaScript.
