# Heinzelmännchen

<!-- badges:start -->
[![CI](https://img.shields.io/github/actions/workflow/status/helmut-hoffer-von-ankershoffen/heinzel/ci.yml?branch=main&label=CI)](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/actions/workflows/ci.yml)
[![Coverage](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/helmut-hoffer-von-ankershoffen/heinzel/python-coverage-comment-action-data/endpoint.json)](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/tree/python-coverage-comment-action-data)
[![CodeQL](https://img.shields.io/github/actions/workflow/status/helmut-hoffer-von-ankershoffen/heinzel/codeql.yml?branch=main&label=CodeQL)](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/actions/workflows/codeql.yml)
[![OpenSSF Scorecard](https://img.shields.io/ossf-scorecard/github.com/helmut-hoffer-von-ankershoffen/heinzel?label=OpenSSF%20Scorecard)](https://scorecard.dev/viewer/?uri=github.com/helmut-hoffer-von-ankershoffen/heinzel)
[![OpenSSF Best Practices](https://img.shields.io/cii/level/15863?label=OpenSSF%20Best%20Practices)](https://www.bestpractices.dev/en/projects/15863/passing)
[![PyPI](https://img.shields.io/pypi/v/heinzel)](https://pypi.org/project/heinzel/)
[![Python](https://img.shields.io/badge/python-3.15-blue)](pyproject.toml)
[![Quality Gate Status](https://img.shields.io/sonar/quality_gate/helmut-hoffer-von-ankershoffen_heinzel?server=https://sonarcloud.io&label=Quality%20Gate%20Status)](https://sonarcloud.io/summary/overall?id=helmut-hoffer-von-ankershoffen_heinzel)
[![Security Rating](https://sonarcloud.io/api/project_badges/measure?project=helmut-hoffer-von-ankershoffen_heinzel&metric=security_rating)](https://sonarcloud.io/summary/overall?id=helmut-hoffer-von-ankershoffen_heinzel)
[![License: MIT](https://img.shields.io/badge/license-MIT-44bb00)](LICENSE)
<!-- badges:end -->

[**Install & explore →**](https://heinzel.team/) · [Plugin catalog](https://heinzel.team/CATALOG/) · [Build a plugin](docs/PLUGIN_AUTHORING.md)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/hero-dark.svg">
    <img src="docs/assets/hero-light.svg" alt="Heinzelmännchen: a small crowd of gnome-like Heinzels, old and young, walking along together" width="860">
  </picture>
</p>

**Heinzelmännchen is an open-source crew of Heinzels that drafts your team's busywork and asks before anything leaves your machine.**
Like the [Heinzelmännchen of Cologne](https://en.wikipedia.org/wiki/Heinzelm%C3%A4nnchen), they work in the
background; unlike them, they ask first ([why and where to](INTENT.md)).

**Try it** on macOS or Linux: `uvx heinzel@latest` ([other ways to install](#install)).

<picture>
  <source srcset="docs/assets/demo.png" media="(prefers-reduced-motion: reduce)" />
  <img src="docs/assets/demo.gif" alt="hz in the terminal and web app: first commands, Today, a contract and the team graph in light and dark mode" width="100%" />
</picture>

[Video](docs/assets/demo.mp4) · [Still](docs/assets/demo.png)

**Where it stands, honestly.** Released: the kernel, five heads (CLI, web app, MCP, REST and a background daemon),
contracts that draft on request or on a schedule, named Heinzels with their own chat, team repositories, the contract
graph and plugins. Drafts stay on your machine for you to edit. Contracts do not write into shared documents; a
[release-draft workflow](docs/RELEASE_DRAFTS.md) that you approve is the exception. No end-to-end journey has been
proven with a live provider, and Heinzels do not work with each other yet ([roadmap](INTENT.md#where-we-are)).

## See it working

Real screens of the web app, captured from the installed plugins with a fictional team and demonstration data.
Every image was inspected for private data before it was published.

<a href="https://heinzel.team/catalog/heinzel-acme-aa9ce1cf07/">
  <img src="https://raw.githubusercontent.com/helmut-hoffer-von-ankershoffen/heinzel-acme/7b8c4c1d114d37342d1229ba97aa972ec08de8c3/docs/assets/screenshots/company-workflow.png" alt="The workflow view of the web app: connected systems, the assets a playbook keeps, and the weekly-report contract they feed, drawn as a graph" width="100%">
</a>

**The team's real process, drawn from what is connected.** Systems, assets and contracts appear as a graph, so you
can see what feeds the Friday report. [Explore the ACME team stack →](https://heinzel.team/catalog/heinzel-acme-aa9ce1cf07/)

<a href="https://heinzel.team/catalog/heinzel-acme-payments-checkout-8a7d294621/"><img src="https://raw.githubusercontent.com/helmut-hoffer-von-ankershoffen/heinzel-acme/7b8c4c1d114d37342d1229ba97aa972ec08de8c3/plugins/heinzel-acme-payments-checkout/docs/assets/screenshots/draft-in-terminal.png" alt="A locally saved weekly-report draft, listed with hz heinzel drafts in the web app's terminal, ending: fictional local demonstration, review before sharing" width="100%"></a>

**A first draft you can edit.** Saved locally by a deterministic demo runner, ready to review.

<a href="https://heinzel.team/catalog/heinzel-clock-a8638667a9/"><img src="https://raw.githubusercontent.com/helmut-hoffer-von-ankershoffen/heinzel-plugins/57a26d579b1989febfc9b642d3e6f23097baa8fb/plugins/heinzel-clock/docs/assets/screenshots/world-clock.png" alt="Today and the World Clock: a globe with Berlin, New York and Los Angeles, and who is at work now" width="100%"></a>

**A time that works for everyone.** The Clock plugin shows who is at work, in demonstration time.

[See every screen in the plugin catalog →](https://heinzel.team/CATALOG/)

## Install

Supported on **macOS and Linux**. Windows may work, but is not supported.
If you already have [uv](https://docs.astral.sh/uv/), run:

<!-- install:start -->
<!-- docs-test -->
```sh
uvx heinzel@latest
```
<!-- install:end -->

**Need uv installed for you?** Use the guided installer instead:

<!-- install-script:start -->
```sh
curl -LsSf https://heinzel.team/install.sh | sh
```
<!-- install-script:end -->

It reuses uv or runs [Astral's official installer](https://docs.astral.sh/uv/getting-started/installation/)
([read the script](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/blob/main/docs/install.sh) first if you
like). Through the pipe it can't ask you anything: it installs, then stops and tells you to run `uvx heinzel@latest`. Open a new terminal window for that; it asks its questions and opens Heinzel.

The first start asks up to four questions, where Enter means yes, and then opens the Mac app or your browser. No
administrator access or separate Python is needed. Background services, updates and channels: the
[installation guide](docs/guides/install.md).

**From Claude Code**, add the plugin and let `/hz-init` set everything up:

```text
/plugin marketplace add helmut-hoffer-von-ankershoffen/heinzel
/plugin install heinzel@heinzel
/hz-init
```

**Uninstall:** a verified standard installation has `hz system uninstall`, which works offline, lists what goes and
what stays, and asks first; remove the desktop app before it with `hz app uninstall`
([details](docs/guides/install.md#uninstall-offline)). For other installations use `/hz-uninstall` in Claude Code, or:

<!-- docs-test -->
```bash
hz system daemon uninstall            # remove the background service, if installed
hz system agent uninstall             # remove the skills from your agents
uv tool uninstall heinzel      # remove Heinzelmännchen and its plugins
```

Your configuration files stay.

## Use

<!-- docs-test -->
```bash
hz system info                 # versions, settings, modules, what plugins report
hz system doctor               # every module's health checks; exits 1 if anything is down
hz system modules              # every module and submodule with what it brings
hz system config show          # configuration files and settings in effect
hz system update               # update hz, every plugin and the desktop app
```

`hz ui open` opens the web app, and `hz --help` lists the everyday commands. Next:

- [See your day](docs/guides/calendar-and-meetings.md): connect Google Calendar.
- [Bootstrap your team](docs/guides/manager.md) or [join your team](docs/guides/joining.md).
- [Your first contract](docs/HEINZELMAENNCHEN.md): the work a Heinzel drafts.
- [Configuration](docs/CONFIGURATION.md) · [commands](docs/CLI_REFERENCE.md) · [MCP tools](docs/MCP_REFERENCE.md) ·
  [modules](docs/MODULES.md) · [architecture](docs/ARCHITECTURE.md) · [all documentation](docs/README.md#documentation-map)

## Extend

A module is a package that declares `module = Module(name, summary)`; operations are typed functions; services and
settings are injected by type (put injected parameters first):

```python
from typing import Annotated

from pydantic import Field

from heinzel import Module, ModuleSettings

module = Module("greet", "Greet people.")


@module.settings
class GreetSettings(ModuleSettings):
    greeting: str = Field(default="Hello", description="How to greet.")


@module.operation
def hello(settings: GreetSettings, name: Annotated[str, Field(description="Who to greet.")] = "world") -> str:
    """Greet someone."""
    return f"{settings.greeting}, {name}!"
```

That is `hz greet hello --name Ada` in the CLI, with `--json`, help text, argument validation and
`HZ_GREET__GREETING`, and the same operation is an MCP tool and a REST endpoint. `hz system plugin new ../heinzel-mine`
scaffolds a plugin repository with tests and CI; the [author guide](docs/PLUGIN_AUTHORING.md) takes it from there.

## Plugins

The standard installation brings the Clock, Resource, Tailscale and theme plugins; the
[plugin catalog](https://heinzel.team/CATALOG/) shows all of them, and `hz system plugin add <name> --confirm` adds one.

## Standing on the shoulders of giants

`hz` is a thin layer on a lot of brilliant open-source work, and we are deeply grateful to everyone who writes,
maintains and shares it. **Thank you.** Among many others: [Typer](https://typer.tiangolo.com) and
[Rich](https://github.com/Textualize/rich) for the CLI; [FastAPI](https://fastapi.tiangolo.com),
[Starlette](https://www.starlette.io) and [Uvicorn](https://www.uvicorn.org) for the API;
[Pydantic](https://docs.pydantic.dev) for every typed model; the
[MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) for the MCP head;
[pluggy](https://pluggy.readthedocs.io) for plugins and [uv](https://docs.astral.sh/uv/) for installing them. The web
app runs on [React](https://react.dev), [React Flow](https://reactflow.dev), [xterm.js](https://xtermjs.org) and
[TanStack Query](https://tanstack.com/query), built with [Vite](https://vite.dev) and styled with
[Tailwind CSS](https://tailwindcss.com).

[ATTRIBUTIONS.md](ATTRIBUTIONS.md) lists every package `hz` ships, with its license, homepage and license text.

## Contribute

You need git, make and [uv](https://docs.astral.sh/uv/); `make setup` installs everything else.
[CONTRIBUTING.md](CONTRIBUTING.md) takes you from a clone to a merged pull request; [AGENTS.md](AGENTS.md) is the guide for coding agents;
[docs/CODING_STANDARDS.md](docs/CODING_STANDARDS.md) the rules; [docs/adr/](docs/adr/) the decisions.
Bugs and ideas: [open an issue](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/issues/new/choose);
security issues privately, as [SECURITY.md](SECURITY.md) describes.

## License

Heinzelmännchen is free and open-source software under the [MIT license](LICENSE). The packages it ships keep their
own licenses, listed in [ATTRIBUTIONS.md](ATTRIBUTIONS.md). The app sends no telemetry. The website
[heinzel.team](https://heinzel.team/) has an [imprint](https://heinzel.team/imprint/) and a
[privacy notice](https://heinzel.team/privacy/).
