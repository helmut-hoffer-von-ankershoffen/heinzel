---
title: Heinzelmännchen — Heinzels for good work
description: Heinzelmännchen is an open-source crew of Heinzels that drafts your team's busywork and asks before anything leaves your machine.
template: home.html
hide:
  - navigation
  - toc
---

<div class="hz-hero" markdown>
<div class="hz-hero-copy" markdown>

# Less busywork.<br>More good work.

<p class="hz-lead">Durable agents accelerating product teams, like the little elves from Cologne. They draft the Friday report, the meeting brief, the tracker update. You say yes, no or like so.</p>

<!-- hz:try -->

<div class="hz-hero-next" markdown>
[Install Heinzelmännchen](guides/install.md){ .hz-button } <span>macOS and Linux · open source · runs on your machine</span>
</div>

<a class="hz-hero-way" href="#look-inside">Look inside</a>
</div>
<figure class="hz-hero-art">
<a class="hz-feature" href="guides/tour/#ask-here-review-the-action-before-it-runs" aria-label="See this screen in the product tour"><picture><source media="(prefers-color-scheme: dark)" srcset="assets/website/approval-post-dark.webp"><img src="assets/website/approval-post.webp" alt="The Heinzel proposes to post the Friday report to #team in Slack. Below the exact text stand two buttons: Confirm and Decline." width="806" height="638" fetchpriority="high"></picture></a>
<img class="hz-hero-otto" src="assets/website/helper-reviewer.svg" alt="" width="512" height="860">
<figcaption>A Heinzel asks before it posts the Friday report to #team. <span>Real screen, made-up data.</span></figcaption>
</figure>
</div>

<!-- hz:house -->

<section class="hz-section" markdown>

## Small jobs. A little time back.

<p class="hz-sub">Real screens, made-up data. Select one to zoom.</p>

<!-- hz:home-gallery -->

[Take the product tour](guides/tour.md){ .hz-button .hz-button-quiet }
</section>

<section class="hz-manifesto" markdown>

## Let Heinzels do the drafting.<br>Let people make the decisions.

The goal: a crew of Heinzels for all the busywork, and people who approve. Today you get the foundation. Heinzels that work together across a team are not built yet.

[Read the vision](VISION.md) [See every decision](adr/README.md)

<img src="assets/hero-light.svg" alt="Five Heinzels standing in a row" width="1000" height="360" loading="lazy">
</section>

<section class="hz-section" markdown>

## A small core. A growing world.

<!-- hz:featured -->

[Explore all plugins and themes](CATALOG.md){ .hz-button .hz-button-quiet }
</section>

<section class="hz-section hz-build" markdown>
<div markdown>

## Your first contribution can be a plugin.

Scaffold a repository, write one operation, test it.

<div class="hz-actions" markdown>
[Build a plugin](PLUGIN_AUTHORING.md){ .hz-button }
[Find your contribution path](guides/contribute.md){ .hz-button .hz-button-quiet }
</div>
</div>

```sh
hz system plugin new heinzel-harbor --defaults \
  --data plugin_name=harbor --data github_owner=your-account
cd heinzel-harbor
make setup
make check-fast
```

</section>

<section class="hz-trust" aria-labelledby="hz-trust-title">
<h2 id="hz-trust-title">Open code. Visible checks.</h2>
<div class="hz-trust-links">
<a href="https://github.com/helmut-hoffer-von-ankershoffen/heinzel/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-MIT-44bb00" alt="MIT license" height="20" loading="lazy"></a>
<a href="https://www.bestpractices.dev/en/projects/15863"><img src="https://img.shields.io/cii/level/15863?label=OpenSSF%20Best%20Practices" alt="OpenSSF Best Practices: view the project's criteria" height="20" loading="lazy"></a>
<a href="https://github.com/helmut-hoffer-von-ankershoffen/heinzel/actions/workflows/codeql.yml?query=branch%3Amain"><img src="https://img.shields.io/github/actions/workflow/status/helmut-hoffer-von-ankershoffen/heinzel/codeql.yml?branch=main&amp;label=CodeQL" alt="CodeQL analysis on main: view the workflow runs" height="20" loading="lazy"></a>
<a href="https://sonarcloud.io/summary/new_code?id=helmut-hoffer-von-ankershoffen_heinzel"><img src="https://img.shields.io/sonar/quality_gate/helmut-hoffer-von-ankershoffen_heinzel?server=https://sonarcloud.io&amp;label=Quality%20Gate%20Status" alt="Quality gate: new core code" height="20" loading="lazy"></a>
<a href="https://sonarcloud.io/summary/overall?id=helmut-hoffer-von-ankershoffen_heinzel"><img src="https://sonarcloud.io/api/project_badges/measure?project=helmut-hoffer-von-ankershoffen_heinzel&amp;metric=security_rating" alt="Security rating: overall core code" height="20" loading="lazy"></a>
</div>
<p class="hz-trust-note">The badges load live from shields.io and SonarCloud. The gate checks new code; the security rating covers all analyzed core code.</p>
</section>

<details class="hz-documentation-map" markdown>
<summary>Browse every guide and reference</summary>

## Documentation map

Build a custom plugin in its own public or private repository with the [plugin author guide](PLUGIN_AUTHORING.md).

Find what you need by who you are. Files marked *generated* are written by `make docs` from the code, and CI fails when
they are out of date, so they can't drift.

| You want to… | Read |
| --- | --- |
| **Get started**: bootstrap a team as its manager, or join one with the line your manager posted | [guides/manager.md](guides/manager.md) · [guides/joining.md](guides/joining.md) |
| **Use** Heinzelmännchen: install, commands, configuration | [README](../README.md) · [MODULES](MODULES.md) *(generated)* · [CLI_REFERENCE](CLI_REFERENCE.md) *(generated)* · [MCP_REFERENCE](MCP_REFERENCE.md) *(generated)* · [CONFIGURATION](CONFIGURATION.md) *(generated)* · [recover an interrupted update](DAEMON_RECOVERY.md) |
| **Your Heinzelmännchen**: the journey from nothing to a scheduled team contract, and the contract reference | [HEINZELMAENNCHEN](HEINZELMAENNCHEN.md) (was [WORKFLOWS](WORKFLOWS.md)) · [playbooks: your first contract from a plugin](PLAYBOOKS.md) |
| **Draft release poems**: publish a bounded recurring workflow and approve its edited document link | [Release drafts](RELEASE_DRAFTS.md) |
| **Work as a team**: create, join and add to the team repository | [TEAMS](TEAMS.md) |
| **Build durable turns**: typed outcomes, checkpoints and offline engine tests | [DURABLE_TURNS](DURABLE_TURNS.md) |
| **Build the desktop lifecycle foundation** | [Shared runtime authority](DESKTOP_RUNTIME_AUTHORITY.md) · [Production gates still open](DESKTOP_PRODUCTION_GATES.md) |
| **Understand** why it exists and how it is built | [INTENT](../INTENT.md) · [ARCHITECTURE](ARCHITECTURE.md) · [decisions (ADRs)](adr/README.md) · research: [daemon head](research/daemon-head.md) · [workflow contracts](research/workflow-contracts.md) · [embedded workflows](research/embedded-workflows.md) · [inventory](research/inventory.md) · [people and org](research/people-and-org.md) · [onboarding](research/onboarding.md) · [plugin extraction opportunities](research/plugin-extraction-opportunities.md) |
| **Pick a plugin**: the gallery, one page per plugin with what it brings in every head, its settings, themes and recordings | [Public plugin catalog](CATALOG.md), with immutable source revisions and theme previews · `hz system plugin search` discovers available plugins |
| **Extend** it with modules and plugins | [Plugin extension guide](PLUGINS.md) · [README: Extend](../README.md#extend) · [ARCHITECTURE: Plugins](ARCHITECTURE.md#plugins) · [writing a playbook](PLAYBOOKS.md#writing-a-playbook) · [themes, and how to make a weather theme](THEMES.md) · [settings that need no explaining](SETTINGS_UX.md) · [which settings need a restart](SETTINGS_RESTART.md) · [screenshot playbook](SCREENSHOT_PLAYBOOK.md) · the template's AGENTS.md (`hz system plugin new`) |
| **Publish and verify a release** | [Install internals](INSTALL_INTERNALS.md) · [Publishing acceptance](PUBLISHING.md) · [the signed channel file](CHANNEL_FILE.md) · [the Chrome import by hand](CHROME_IMPORT_CHECK.md) |
| **Contribute** to the core | [CONTRIBUTING](../CONTRIBUTING.md) · [CODING_STANDARDS](CODING_STANDARDS.md) · [Sonar security lessons](SONAR_SECURITY.md) · [docs style check](dev/DOCS_CHECK.md) · [durable session storage](SESSIONS.md) · [shipping small changes with a small model](SHIP_SMALL.md) · [CHANGELOG](../CHANGELOG.md) *(generated at release)* |
| Check the **names, taglines and claims** | [BRANDING](BRANDING.md) |
| Work on it **as a coding agent** | [AGENTS](../AGENTS.md) and the scoped AGENTS.md files it lists |
| Report a **vulnerability** | [SECURITY](../SECURITY.md) |
| Read the **legal notices** of the website | [Imprint](imprint.md) · [Privacy notice](privacy.md) |

How drift is prevented:

- Everything that can be derived from the code is generated: the module catalog, the CLI and configuration
  references, the README's module list, every plugin's page (`hz system plugin docs build`, ADR 0082), the changelog
  and the release notes.
- What can't be generated is checked: every operation needs a docstring and every parameter and setting a
  description (they become help text in every head), every relative link must resolve, and every document in `docs/`
  must be listed here.
- The README's install, use and uninstall instructions are run as tests on macOS and Linux.
- The `docs-reviewer` agent reviews prose against the code in every pull request that changes behaviour.

- [Private HTTPS web sharing](PRIVATE_WEB_SHARING.md): exact proxy origins, pairing and terminal security.
- [AI settings and their scope](AI_SETTINGS.md): provider controls, budget limits and chat retention.


Site guides: [Install](guides/install.md) · [First steps](guides/first-steps.md) · [Product tour](guides/tour.md) · [How hz works, cut open](guides/how-it-works.md) · [Calendar and meetings](guides/calendar-and-meetings.md) · [iPhone and iPad](guides/iphone-and-ipad.md) · [Troubleshooting](guides/troubleshooting.md) · [Contribute](guides/contribute.md) · [Architecture tour](guides/architecture.md) · [Service composition](SERVICE_COMPOSITION.md) · [Catalog metadata and automation](guides/catalog.md) · [Vision](VISION.md) · [Catalog](CATALOG.md).

</details>
