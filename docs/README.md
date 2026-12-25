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

## Documentation map

The menu of [the site](https://heinzel.team/) lists every page. Good places to start:
[install](guides/install.md), [first steps](guides/first-steps.md), [your Heinzelmännchen](HEINZELMAENNCHEN.md),
[build a plugin](PLUGIN_AUTHORING.md), [contribute](guides/contribute.md), [decisions](adr/README.md) and
[names and claims](BRANDING.md).
