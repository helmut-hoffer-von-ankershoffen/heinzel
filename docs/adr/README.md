# Architecture decision records

One record per decision that shapes the code ([ADR 0001](0001-record-architecture-decisions.md)), in a trimmed
[MADR 4](https://adr.github.io/madr/) format: [0000-template.md](0000-template.md).

Status says whether we agreed. The second line of the Status column says whether it runs: built, partial or planned.

<!-- adr-index:start -->
<div class="adr-index" markdown="1">

| ADR | Status | Pull requests |
| --- | --- | --- |
| [0001](0001-record-architecture-decisions.md) Record architecture decisions | accepted · 23 Oct<br>built |  |
| [0002](0002-modulith-with-kernel-modules-and-lets.md) A modulith of a kernel, modules and lets | accepted · 23 Oct<br>built |  |
| [0003](0003-heads-are-views-on-operations.md) Heads are views on head-agnostic operations | accepted · 23 Oct<br>built |  |
| [0004](0004-discovery-through-packages-and-entry-points.md) Discovery through packages, entry points and pluggy | accepted · 23 Oct<br>built |  |
| [0005](0005-dependency-injection-by-type.md) Dependency injection by type through ServiceLets | accepted · 23 Oct<br>built |  |
| [0006](0006-plugins-installed-through-the-uv-tool-receipt.md) Plugins are installed through the uv tool receipt | accepted · 23 Oct<br>built |  |
| [0007](0007-plugins-scaffolded-with-copier.md) Plugins are scaffolded with copier from this repository | accepted · 23 Oct<br>built |  |
| [0008](0008-release-from-conventional-commits.md) Releases are derived from conventional commits | accepted · 23 Oct<br>built |  |
| [0009](0009-test-taxonomy.md) Unit, integration and e2e tests, following a public SDK's test taxonomy | accepted · 23 Oct<br>built |  |
| [0010](0010-towards-a-reactive-workflow-engine.md) Towards a reactive workflow engine | proposed · 23 Oct<br>partial |  |
| [0011](0011-agentic-coding-standards-are-enforced-by-the-repository.md) Agentic coding standards are enforced by the repository | accepted · 23 Oct<br>built |  |
| [0012](0012-layered-configuration.md) Layered configuration with per-module settings | accepted · 23 Oct<br>built |  |
| [0013](0013-pull-request-based-development-and-releases.md) Pull-request-based development and releases | accepted · 23 Oct<br>built |  |
| [0014](0014-agent-skills-and-the-claude-code-plugin.md) Agent skills ship with Heinzelmännchen and as a Claude Code plugin | accepted · 23 Oct<br>built |  |
| [0015](0015-health-checks-as-lets.md) Health checks are lets, aggregated by `hz system doctor` | accepted · 23 Oct<br>built |  |
| [0016](0016-name-heinzelmaennchen.md) The project is called Heinzelmännchen; the command is `hz` | accepted · 23 Oct<br>built |  |
| [0017](0017-first-party-plugins-in-the-core-repository.md) First-party plugins live in the core repository as workspace packages | accepted · 23 Oct<br>partial | [#35](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/35) |
| [0018](0018-one-administrative-namespace.md) One administrative namespace: `hz system`; skills live in `agent-skills/` | accepted · 23 Oct<br>built |  |
| [0019](0019-mcp-and-rest-heads.md) MCP and REST heads derive everything from operations | accepted · 23 Oct<br>built |  |
| [0020](0020-daemon-head.md) Add a daemon head for background and reactive operation | proposed · 23 Oct<br>partial | [#7](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/7) |
| [0021](0021-workflow-contracts.md) Workflows are Markdown contracts with YAML frontmatter | proposed · 23 Oct<br>partial | [#11](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/11) |
| [0022](0022-embedded-workflows.md) Workflows embedded in documents are discovered by connectors and run only once registered | proposed · 23 Oct<br>planned |  |
| [0023](0023-inventory.md) The inventory is compiled from declared, discovered and plugin-contributed entries and published as graphs | proposed · 23 Oct<br>planned |  |
| [0024](0024-people-and-org.md) People and teams come from a directory of record, are referenced by role, and are minimised | proposed · 23 Oct<br>partial | [#45](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/45) |
| [0025](0025-plugin-distributions-are-named-heinzel-name.md) Plugin distributions are named `heinzel-<name>` | accepted · 23 Oct<br>built |  |
| [0026](0026-plugin-api-versioned-with-semver.md) The plugin API is versioned with SemVer, and discovery checks each plugin's compatible core range | proposed · 23 Oct<br>partial |  |
| [0027](0027-nothing-is-sent-home.md) Nothing is sent home: no telemetry, crash reports or usage pings | accepted · 23 Oct<br>built |  |
| [0028](0028-integrations-are-capability-adapters.md) Integrations are capability adapters; workflows name capabilities, never vendors | proposed · 23 Oct<br>built | [#9](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/9) |
| [0029](0029-agent-runners-are-capability-adapters.md) Agent runners are capability adapters; core ships Claude Code and a generic command adapter | proposed · 23 Oct<br>built | [#9](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/9) |
| [0030](0030-credentials-live-in-the-os-keychain.md) Credentials live in the OS keychain behind a credentials service | accepted · 24 Oct<br>built | [#6](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/6) |
| [0031](0031-update-check.md) The CLI checks for a newer release hourly, anonymously and in the background, and says so on stderr | accepted · 24 Oct<br>built | [#8](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/8), [#21](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/21) |
| [0032](0032-modules-declare-interactive-setup-steps.md) Modules declare interactive setup steps; `hz setup` runs them all | proposed · 24 Oct<br>built | [#26](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/26) |
| [0033](0033-github-rest-api-over-urllib.md) Read GitHub through its REST API with urllib; merged pull requests from the pulls list | superseded · 24 Oct<br>built | [#35](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/35) |
| [0034](0034-atlassian-cloud-rest-apis-over-urllib.md) Read Jira and Confluence Cloud through their REST APIs with urllib, Basic auth and epoch-millisecond JQL | superseded · 24 Oct<br>built | [#35](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/35) |
| [0035](0035-integrations-go-through-vendor-clis-as-an-ordinary-employee.md) Integrations go through the vendor's CLI as an ordinary employee | accepted · 24 Oct<br>built | [#40](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/40), [#49](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/49) |
| [0036](0036-the-build-installs-its-own-tools.md) `make install` installs every tool the build needs, pinned and checksummed, on macOS and Linux | proposed · 24 Oct<br>built | [#43](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/43) |
| [0037](0037-plugins-bring-playbooks.md) Plugins bring playbooks: asset types with discovery hints, template contracts and recommended settings | proposed · 24 Oct<br>built | [#38](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/38) |
| [0038](0038-drafts-are-approved-in-place.md) Drafts are approved in place | proposed · 24 Oct<br>planned |  |
| [0039](0039-a-web-head-a-react-app-served-by-the-api-head.md) A web head: a React app served by the API head | proposed · 24 Oct<br>built | [#60](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/60) |
| [0040](0040-layers-and-playbooks-are-plugins.md) Layers and playbooks are plugins: a plugin may be a layer with a parent and a site, and layers stack general to specific | proposed · 24 Oct<br>partial | [#61](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/61) |
| [0041](0041-expert-mode-newcomers-see-the-everyday-commands.md) Expert mode: newcomers see the everyday commands, `hz system expert on` shows all | proposed · 24 Oct<br>built | [#65](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/65) |
| [0042](0042-google-workspace-through-the-gws-cli.md) Read Google Workspace through the Google Workspace CLI (`gws`) | accepted · 24 Oct<br>built | [#47](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/47) |
| [0043](0043-desktop-notifications-one-policy-shown-once.md) Desktop notifications: one policy in the core, shown once, by hz's own macOS app | proposed · 24 Oct<br>built | [#67](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/67), [#601](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/601) |
| [0044](0044-themes-are-data-a-plugin-ships.md) Themes are data a plugin ships: `module.theme(...)` offers them, `hz system theme use` picks one | proposed · 24 Oct<br>built | [#70](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/70) |
| [0045](0045-a-chat-that-acts-through-hz-with-confirmation-in-code.md) A chat that knows where you are and acts through hz, with every change confirmed in code | proposed · 24 Oct<br>built | [#71](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/71) |
| [0046](0046-an-installable-web-app-with-paired-devices.md) An installable web app on a fixed port, with paired devices and notifications from its service worker | proposed · 24 Oct<br>built | [#72](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/72) |
| [0047](0047-plugins-are-managed-from-the-web-app-after-a-confirmation.md) Plugins are managed from the web app, and adding one shows what it installs before it is confirmed | proposed · 24 Oct<br>built | [#74](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/74) |
| [0048](0048-a-terminal-in-the-web-head.md) A terminal in the web head | proposed · 24 Oct<br>built | [#68](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/68) |
| [0049](0049-heinzelmaennchen-are-durable-agents-one-session-each-owned-by-hz.md) Heinzelmännchen are durable agents: one session each, owned by hz | proposed · 24 Oct<br>partial | [#165](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/165), [#167](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/167), [#263](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/263), [#831](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/831) |
| [0050](0050-pydantic-ai-runs-a-turn-a-coding-agent-is-a-handoff.md) Pydantic AI runs a turn; a coding agent is a handoff | proposed · 24 Oct<br>built | [#167](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/167) |
| [0051](0051-the-workflow-module-becomes-the-heinzel-module.md) The workflow module becomes the heinzel module | accepted · 24 Oct<br>built | [#94](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/94) |
| [0052](0052-the-graph-emerges-from-recorded-reads-and-writes.md) The graph emerges from recorded reads and writes | proposed · 24 Oct<br>partial | [#80](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/80) |
| [0053](0053-the-team-graph-is-drawn-with-react-flow-and-elk.md) The team graph is drawn with React Flow and laid out by elk; Mermaid is only an export | proposed · 24 Oct<br>built | [#77](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/77) |
| [0054](0054-observability-is-whether-each-team-promise-is-kept.md) Observability is whether each team promise is kept: telemetry in, a graph out | proposed · 24 Oct<br>built | [#80](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/80) |
| [0055](0055-connectors-show-their-sign-in-test-live-on-demand-and-bind-themselves-when-alone.md) Connectors show their sign-in, test live on demand, and bind themselves when they are alone | accepted · 24 Oct<br>built | [#84](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/84), [#91](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/91) |
| [0056](0056-modules-contribute-status-items-actions-and-widgets-as-data.md) Modules contribute status items, header actions and Today widgets as data, viewed from their own operations | proposed · 24 Oct<br>built | [#140](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/140), [#147](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/147) |
| [0057](0057-ai-access-is-a-module-one-choice-like-the-theme.md) AI access is a module: one choice like the theme, options are adapters of `ai-access` | proposed · 24 Oct<br>built | [#92](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/92) |
| [0058](0058-soundscapes-are-data-a-plugin-ships-chosen-like-a-theme.md) Soundscapes are data a plugin ships, chosen like a theme: `module.soundscape(...)`, `hz system sound use` | proposed · 24 Oct<br>built | [#140](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/140) |
| [0059](0059-the-calendar-and-the-mail-write-through-hz-after-a-confirmation.md) The calendar and the mail write through hz, after a confirmation | proposed · 24 Oct<br>built | [#140](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/140) |
| [0060](0060-themes-follow-the-time-of-day-and-the-weather.md) Themes follow the time of day and the weather: variants on a closed vocabulary of signals | proposed · 24 Oct<br>built | [#120](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/120) |
| [0061](0061-plugins-ship-skills-every-ai-path-can-use.md) Plugins ship skills every AI path can use: `module.skill(...)`, read-only tools, an explicit export | proposed · 24 Oct<br>partial | [#140](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/140) |
| [0062](0062-heinzelmaennchen-find-the-mcp-servers-and-skills-you-gave-claude.md) Heinzelmännchen find the MCP servers and skills you already gave Claude, read-only first | proposed · 25 Oct<br>partial | [#132](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/132) |
| [0063](0063-world-clock-is-a-local-interactive-globe.md) World Clock is a local interactive globe in the right panel | proposed · 25 Oct<br>built | [#162](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/162) |
| [0064](0064-themes-can-dress-the-core-heinzelmaennchen.md) Themes can dress the core Heinzelmännchen with a palette and snow | proposed · 25 Oct<br>built | [#163](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/163) |
| [0065](0065-plugins-may-ship-versioned-react-views.md) Plugins may ship versioned React views alongside their Python declarations | proposed · 25 Oct<br>partial |  |
| [0067](0067-hz-owns-sessions-across-pydantic-and-native-cli-turns.md) hz owns sessions across Pydantic and native CLI turns | proposed · 25 Oct<br>partial |  |
| [0068](0068-human-approval-proofs-and-head-parity.md) Human approval is a scoped proof carriable by every authorized head | proposed · 25 Oct<br>partial | [#168](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/168) |
| [0071](0071-text-branding-uses-the-name-and-original-artwork.md) Text branding uses the name and original artwork | proposed · 25 Oct<br>built | [#170](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/170) |
| [0072](0072-plugins-declare-navigation-and-settings-as-data.md) Plugins declare navigation and Settings metadata as checked data | proposed · 25 Oct<br>built | [#173](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/173) |
| [0073](0073-themes-supply-safe-avatar-layers.md) Themes supply safe SVG layers for personal avatars | proposed · 25 Oct<br>built | [#175](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/175) |
| [0074](0074-machine-resource-meters-use-bounded-local-sampling.md) Machine resource meters use bounded local sampling | proposed · 25 Oct<br>built | [#188](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/188) |
| [0078](0078-native-desktop-uses-the-shared-lifecycle-and-daemon.md) Native desktop uses the shared lifecycle service and existing daemon | proposed · 25 Oct<br>partial | [#208](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/208), [#211](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/211), [#284](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/284) |
| [0079](0079-core-pypi-trusted-publishing-is-isolated-from-builds.md) Core PyPI trusted publishing is isolated from builds | proposed · 25 Oct<br>built | [#188](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/188) |
| [0080](0080-one-invite-line-and-a-reviewed-first-win.md) One invite line and a reviewed first win | proposed · 25 Oct<br>partial |  |
| [0081](0081-state-repositories-one-writer-per-branch-the-daemon-pushes.md) State repositories: one writer per branch, append-only segments, the daemon pushes | proposed · 25 Oct<br>built | [#134](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/134) |
| [0082](0082-plugin-documentation-is-generated-from-the-kernel-and-recorded-by-shared-tooling.md) Plugin documentation is generated from the kernel and recorded by the tooling every plugin shares | proposed · 24 Oct<br>built | [#135](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/135) |
| [0083](0083-restart-and-apply-verifies-the-replacement-server.md) Restart and apply verifies the replacement server | proposed · 25 Oct<br>built | [#188](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/188) |
| [0084](0084-explicit-https-origins-for-private-web-sharing.md) Private web sharing admits exact HTTPS origins and keeps device authentication | proposed · 25 Oct<br>built | [#188](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/188) |
| [0085](0085-web-updates-verify-the-reloaded-frontend.md) Web updates verify the reloaded frontend | proposed · 26 Oct<br>built | [#188](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/188) |
| [0087](0087-managed-backend-ownership-is-independent-of-the-window.md) Managed backend ownership is independent of the native window | proposed · 27 Oct<br>built | [#221](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/221) |
| [0088](0088-collapsed-sidebar-keeps-sound-controls.md) The collapsed sidebar keeps sound controls | proposed · 27 Oct<br>built | [#240](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/240) |
| [0089](0089-one-selected-workspace-panel.md) One selected workspace panel on every screen size | proposed · 27 Oct<br>built | [#240](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/240) |
| [0090](0090-installed-apps-share-their-authenticated-url.md) Installed apps share their authenticated URL | proposed · 28 Oct<br>built | [#247](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/247) |
| [0091](0091-plugin-add-uses-server-owned-operation-receipts.md) Confirmed plugin adds use server-owned operation receipts | proposed · 28 Oct<br>built | [#248](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/248) |
| [0092](0092-youtube-sign-in-is-an-explicit-player-choice.md) YouTube sign-in is an explicit player choice | proposed · 28 Oct<br>built | [#250](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/250) |
| [0093](0093-touch-update-pane-remains-inspectable.md) Touch users inspect updates before installing | proposed · 28 Oct<br>built | [#256](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/256) |
| [0094](0094-plugins-own-features-and-independent-delivery.md) Plugins own their features and independent delivery | accepted · 29 Oct<br>built | [#270](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/270) |
| [0095](0095-standard-heinzel-theme-owns-bundled-soundscapes.md) The standard Heinzelmännchen theme owns the bundled soundscapes | accepted · 29 Oct<br>built | [#270](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/270) |
| [0096](0096-release-plugin-boundary-at-the-first-unused-version.md) Release the plugin boundary at the first unused version | accepted · 29 Oct<br>built | [#270](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/270) |
| [0097](0097-plugin-authors-use-one-small-artifact-based-toolchain.md) Plugin authors use one small artifact-based toolchain | proposed · 29 Oct<br>built | [#270](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/270) |
| [0098](0098-pages-showcases-the-product-and-discovers-public-plugin-metadata.md) Pages showcases the product and discovers public plugin metadata | proposed · 30 Oct<br>built | [#278](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/278) |
| [0099](0099-reviewed-connected-reads-and-local-agent-notifications.md) Review connected reads and local agent notifications separately | proposed · 30 Oct<br>built | [#282](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/282) |
| [0104](0104-reviewed-item-evidence-for-local-notifications.md) Bind notification deduplication to observed source items | proposed · 30 Oct<br>built | [#291](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/291) |
| [0105](0105-status-detail-designations-and-state-icons.md) Status detail rows carry provider designations and work state icons | proposed · 30 Oct<br>built | [#292](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/292) |
| [0106](0106-source-bound-connected-provider-loading.md) Bind connected providers to source-only loading | proposed · 30 Oct<br>built | [#295](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/295) |
| [0107](0107-propose-bounded-connected-read-sets.md) Propose bounded connected read sets separately | proposed · 30 Oct<br>built | [#299](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/299) |
| [0108](0108-record-owned-installation-continuity-after-verified-changes.md) Record owned installation continuity after verified changes | proposed · 30 Oct<br>built | [#300](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/300), [#1281](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/1281) |
| [0109](0109-adopt-plugin-playbook-terms-as-inert-chat-drafts.md) Adopt plugin playbook terms as inert chat drafts | proposed · 30 Oct<br>built | [#303](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/303), [#307](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/307) |
| [0110](0110-one-versionless-launcher-installs-and-opens-the-standard-app.md) One versionless launcher installs and opens the standard app | proposed · 30 Oct<br>built | [#304](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/304), [#310](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/310), [#513](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/513) |
| [0111](0111-plugins-recommend-the-default-theme-with-a-core-recovery-fallback.md) Plugins recommend the default theme with a Core recovery fallback | proposed · 30 Oct<br>built | [#304](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/304) |
| [0112](0112-modules-declare-external-tool-prerequisites.md) Modules declare external tool prerequisites | proposed · 31 Oct<br>partial | [#322](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/322) |
| [0114](0114-green-main-releases-to-dev-and-acceptance-promotes-to-stable.md) Tested main commits release Dev candidates on demand, and a daily full suite promotes one to stable | proposed · 31 Oct<br>partial |  |
| [0115](0115-merge-unfinished-work-dark-behind-named-feature-flags.md) Merge unfinished work dark behind named feature flags | accepted · 1 Nov<br>built | [#354](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/354) |
| [0116](0116-automatic-updates-are-scheduled-by-the-running-app-server.md) Automatic updates are scheduled by the running app server | proposed · 2 Nov<br>built | [#452](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/452) |
| [0117](0117-persistent-web-access-has-an-owned-os-controller.md) Persistent web access has an owned OS controller | proposed · 3 Nov<br>partial | [#485](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/485) |
| [0118](0118-contribution-declared-footer-retention.md) Contributions declare footer retention priority | proposed · 3 Nov<br>built | [#488](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/488) |
| [0119](0119-interactive-cli-reads-local-overview-records.md) Interactive CLI reads local overview records | proposed · 3 Nov<br>partial | [#492](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/492) |
| [0120](0120-channels-carry-notices-and-approval-claims.md) Channels carry notices and approval claims | proposed · 4 Nov<br>partial |  |
| [0121](0121-confirm-each-captured-write-before-one-attempt.md) Confirm each captured write before one attempt | rejected · 28 Nov<br>planned |  |
| [0122](0122-preserve-authoritative-chat-history.md) Preserve authoritative chat history independently of model context | proposed · 30 Oct<br>partial |  |
| [0123](0123-plugin-previews-read-public-inert-metadata.md) Plugin previews read public inert metadata | proposed · 4 Nov<br>built | [#319](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/319) |
| [0124](0124-native-public-media-links-require-trusted-clicks.md) Native public media links require trusted clicks | proposed · 4 Nov<br>built | [#319](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/319) |
| [0125](0125-prepare-locked-isolated-build-dependencies.md) Prepare locked dependencies before isolated local builds | proposed · 4 Nov<br>built |  |
| [0126](0126-calendar-reminders.md) Calendar reminder scheduling | proposed · 4 Nov<br>partial |  |
| [0127](0127-publish-a-bounded-standing-draft-append-grant.md) Publish a bounded standing grant for draft append | proposed · 4 Nov<br>partial |  |
| [0128](0128-conditional-credential-health.md) Optional credentials do not degrade unused features | proposed · 4 Nov<br>partial |  |
| [0129](0129-explicit-web-serving-and-separate-service-consent.md) Explicit web serving and separate service consent | proposed · 4 Nov<br>partial |  |
| [0130](0130-on-demand-health-preserves-runtime-requirements.md) On-demand health preserves runtime requirements | proposed · 4 Nov<br>partial |  |
| [0131](0131-offline-uninstall-has-private-installer-authority.md) Offline uninstall keeps private installer and recovery authority | proposed · 4 Nov<br>partial |  |
| [0132](0132-explicit-legacy-daemon-retirement.md) Retire legacy daemon definitions only through an explicit bound recovery plan | superseded · 5 Dec<br>partial |  |
| [0133](0133-owned-host-integrations-join-maintenance.md) Owned host integrations join one maintenance inventory | proposed · 4 Nov<br>partial |  |
| [0134](0134-promote-signed-core-release-artifacts-to-pypi.md) Promote signed core release artifacts to PyPI | proposed · 5 Nov<br>partial |  |
| [0135](0135-distribute-a-managed-macos-desktop-app.md) Distribute a managed macOS desktop app | proposed · 6 Nov<br>planned |  |
| [0136](0136-connectors-run-their-vendors-sign-in-in-the-app.md) Connectors run their vendor's sign-in in the app | accepted · 7 Nov<br>partial |  |
| [0137](0137-tagged-git-plugins-update-automatically-with-what-they-need.md) Tagged git plugins update automatically, with what they need | proposed · 7 Nov<br>built |  |
| [0138](0138-log-structured-events-with-stdlib-logging.md) Log structured events with stdlib logging | proposed · 7 Nov<br>partial |  |
| [0140](0140-isolate-sidebar-browser-content-in-the-desktop.md) Isolate sidebar browsing from the workspace | proposed · 5 Nov<br>partial |  |
| [0141](0141-task-tracking-is-a-capability-the-tracker-is-a-connector.md) Task tracking is a capability; the tracker behind it is a connector | proposed · 7 Nov<br>partial | [#572](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/572), [#1509](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/1509) |
| [0142](0142-mcp-over-http-takes-per-agent-bearer-tokens-with-read-and-write-scopes.md) MCP over HTTP takes per-agent bearer tokens with read and write scopes | proposed · 8 Nov<br>built |  |
| [0145](0145-installing-a-company-plugin-sets-it-up.md) Installing a company plugin sets it up | proposed · 8 Nov<br>built | [#672](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/672) |
| [0146](0146-found-mcp-servers-are-on-by-default-and-each-can-be-switched-off.md) Found MCP servers are on by default, and each can be switched off | accepted · 12 Nov<br>partial |  |
| [0147](0147-use-a-swift-shell-for-apple-workspaces.md) Use a Swift shell for Apple workspaces | proposed · 15 Nov<br>partial |  |
| [0148](0148-delete-a-heinzel-for-good.md) Delete a Heinzel for good, with one press and one question | proposed · 13 Nov<br>partial |  |
| [0157](0157-one-kind-of-chat-every-chat-is-with-a-heinzel.md) One kind of chat: every chat is with a Heinzel, and a default Heinzel is named at first start | accepted · 14 Nov<br>built |  |
| [0158](0158-intelligence-level-per-heinzel-auto-routed-by-code.md) Intelligence level per Heinzel; Auto is routed by code | proposed · 14 Nov<br>partial |  |
| [0159](0159-plugins-bring-their-own-ai-models-through-pydantic-ai.md) Plugins bring their own AI models through Pydantic AI | proposed · 14 Nov<br>partial |  |
| [0160](0160-chat-is-an-extra-place-for-notices-and-questions.md) Chat is an extra place for notices and questions | proposed · 14 Nov<br>built |  |
| [0161](0161-several-adapters-serve-documents-at-once.md) Several adapters serve documents at once | proposed · 14 Nov<br>built |  |
| [0162](0162-agents-control-the-built-in-browser.md) Agents control the built-in browser | proposed · 15 Nov<br>built |  |
| [0164](0164-discover-external-chat-tools-on-demand.md) Discover external chat tools on demand | proposed · 15 Nov<br>built |  |
| [0165](0165-electron-workspace-switching-and-remote-isolation.md) Electron workspace switching and remote isolation | accepted · 15 Nov<br>partial |  |
| [0166](0166-soundscapes-may-play-native-tracks-from-an-allowlisted-media-host.md) Soundscapes may play native tracks from an allowlisted media host | proposed · 22 Nov<br>built | [#950](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/950), [#1085](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/1085) |
| [0167](0167-sonar-ratings-judge-pr-new-code-main-carries-the-overall-bar.md) Sonar ratings judge a pull request's new code; main carries the overall bar | proposed · 28 Nov<br>built |  |
| [0168](0168-tagged-plugins-install-their-attested-release-wheel.md) Tagged plugins install their attested release wheel | proposed · 28 Nov<br>planned |  |
| [0169](0169-the-background-service-is-a-resident-scheduler.md) The background service is a resident scheduler | accepted · 28 Nov<br>partial |  |
| [0170](0170-native-actions-and-chat-links-contract-v1.md) Native actions and chat links share one versioned contract, and text they carry is sent at once | accepted · 28 Nov<br>partial |  |
| [0171](0171-hz-installs-itself-into-coding-harnesses.md) hz installs itself into coding harnesses, at user level by default | accepted · 28 Nov<br>partial |  |
| [0172](0172-releases-run-end-to-end-in-ci.md) Releases run end to end in CI | proposed · 28 Nov<br>partial |  |
| [0173](0173-the-person-imports-chrome-sign-ins-into-the-built-in-browser.md) The person imports Chrome sign-ins into the built-in browser, one chosen site at a time | accepted · 28 Nov<br>partial |  |
| [0174](0174-built-in-module-implementations-load-on-first-use.md) Built-in module implementations load on first use | accepted · 28 Nov<br>built |  |
| [0175](0175-the-native-mcp-controller-is-the-one-owner-cli-and-web-ask-it.md) The native MCP controller is the one owner of the managed MCP server; CLI and web ask it | proposed · 28 Nov<br>partial | [#1085](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/1085) |
| [0176](0176-push-notices-through-a-heinzel-relay-end-to-end-encrypted.md) Notices also reach your Apple devices as pushes, end-to-end encrypted, through a Heinzel relay | proposed · 28 Nov<br>partial |  |
| [0177](0177-modules-offer-the-known-values-of-a-setting-looked-up-when-settings-shows-it.md) Modules offer the known values of a setting, looked up when Settings shows it | proposed · 28 Nov<br>built |  |
| [0178](0178-a-tracker-issue-is-created-with-its-fields-in-one-call.md) A tracker issue is created with its fields in one call | proposed · 29 Nov<br>built |  |
| [0179](0179-the-shared-link-is-shown-with-its-token-masked.md) The shared link is shown with its token masked | proposed · 5 Dec<br>built |  |
| [0180](0180-updates-start-from-0-9-66-or-later.md) Updates start from 0.9.66 or later | accepted · 5 Dec<br>built |  |
| [0181](0181-a-paired-devices-action-key-signs-background-actions.md) A paired device's action key signs background actions | proposed · 5 Dec<br>partial |  |
| [0182](0182-live-activities-show-the-next-meeting-and-a-heinzel-at-work-sealed.md) Live Activities show the next meeting and a Heinzel at work, sealed, started by hz through the relay | proposed · 5 Dec<br>partial |  |
| [0183](0183-send-to-heinzel-a-share-extension-writes-into-a-heinzels-inbox-with-the-action-key.md) Send to Heinzel: a share extension writes into a Heinzel's inbox with the device action key | proposed · 5 Dec<br>partial |  |
| [0184](0184-the-process-shows-where-its-time-goes.md) The process shows where its time goes | proposed · 6 Dec<br>partial |  |
| [0185](0185-extending-a-meeting-tells-the-next-one-and-moves-your-own.md) Extending a meeting tells the next one and moves your own | proposed · 8 Dec<br>built |  |
| [0186](0186-a-small-private-write-may-save-on-the-click-that-asked-for-it.md) A small private write may save on the click that asked for it | proposed · 17 Dec<br>built | [#1302](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/pull/1302) |
| [0187](0187-a-plugin-view-may-ask-a-read-by-key.md) A plugin view may ask a declared read by key | proposed · 17 Dec<br>planned |  |
| [0188](0188-a-view-refetches-when-its-source-says-it-changed.md) A view refetches when its source says it changed | proposed · 17 Dec<br>planned |  |
| [0189](0189-the-signed-mac-app-reads-chromes-key-and-imports-the-cookies-itself.md) The signed Mac app reads Chrome's key and imports the cookies itself | accepted · 20 Dec<br>partial |  |
| [0190](0190-an-invitation-asks-once-and-waits-in-the-calendar.md) An invitation asks once and then waits in the calendar | proposed · 22 Dec<br>partial |  |
| [0191](0191-ending-is-easy-and-what-comes-next-decides-the-choices.md) Ending is easy, and what comes next decides the choices | proposed · 22 Dec<br>partial |  |
| [0192](0192-a-heinzel-works-in-a-folder-you-give-it-as-a-hosted-coding-session.md) A Heinzel works in a folder you give it, as a hosted coding session | proposed · 24 Dec<br>partial |  |
| [0193](0193-a-heinzel-reads-a-kind-of-your-data-once-you-pressed-yes.md) A Heinzel reads a kind of your data once you pressed yes | proposed · 24 Dec<br>built |  |
| [0194](0194-a-heinzel-has-jobs-and-you-approve-what-it-may-use.md) A Heinzel has jobs, and you approve what it may use | proposed · 25 Dec<br>partial |  |
| [0197](0197-a-heinzel-uses-the-tools-of-a-place-you-named.md) A Heinzel uses the tools of a place you named | proposed · 25 Dec<br>partial |  |
| [0198](0198-a-heinzel-changes-itself-and-every-change-can-be-undone.md) A Heinzel changes itself, and every change can be undone | proposed · 25 Dec<br>partial |  |
| [0199](0199-a-folder-needs-you-yourself-so-your-mac-asks-for-your-finger-or-password.md) A folder needs you yourself, so your Mac asks for your finger or password | proposed · 25 Dec<br>partial |  |
| [0200](0200-your-accounts-come-together-and-each-keeps-its-own-key.md) Your accounts come together, and each keeps its own key | proposed · 25 Dec<br>partial |  |
| [0202](0202-a-heinzel-works-through-any-ai-that-can-run-it.md) A Heinzel works through any AI that can run it | proposed · 25 Dec<br>partial |  |
| [0203](0203-what-a-heinzel-costs-is-seen-kept-small-and-limited.md) What a Heinzel costs is seen, kept small and limited | proposed · 25 Dec<br>built |  |
| [0206](0206-a-heinzel-wakes-itself-at-times-it-sets-and-its-person-sees-them.md) A Heinzel wakes itself at times it sets, and its person sees them | proposed · 26 Dec<br>partial |  |
| [0209](0209-dev-offers-only-what-passed-its-tests.md) Dev offers only what passed its tests, and says what it left out | proposed · 25 Dec<br>built |  |
| [0212](0212-one-ai-key-on-all-of-a-persons-macs.md) One AI key on all of a person's Macs | proposed · 25 Dec<br>partial |  |
| [0213](0213-a-heinzel-searches-the-web-and-asks-once-it-has-read-something-private.md) A Heinzel searches the web, and asks once it has read something private | proposed · 25 Dec<br>partial |  |
| [0214](0214-files-and-pictures-are-things-a-heinzel-has.md) Files and pictures are things a Heinzel has | proposed · 26 Dec<br>built |  |
| [0215](0215-a-heinzel-searches-for-the-tools-of-its-connectors.md) A Heinzel searches for the tools of its Connectors | proposed · 26 Dec<br>partial |  |
| [0216](0216-one-list-of-your-places-and-one-press-to-sign-in.md) One list of your places, and one press to sign in | proposed · 26 Dec<br>partial |  |
| [0217](0217-heinzels-write-to-each-other.md) Heinzels write to each other | proposed · 26 Dec<br>partial |  |
| [0218](0218-heinzels-share-notes-as-linked-markdown-files.md) Heinzels share notes: linked Markdown files that their person can open and correct | proposed · 26 Dec<br>built |  |
| [0219](0219-two-workspaces-of-one-person-are-connected-directly.md) Two workspaces of one person are connected directly, and each can do little at the other | proposed · 26 Dec<br>partial |  |
| [0220](0220-one-heinzel-knows-changes-and-makes-heinzels-at-its-persons-word.md) One Heinzel knows, changes and makes Heinzels at its person's word | proposed · 26 Dec<br>partial |  |
| [0221](0221-a-heinzel-has-a-mood-made-of-what-happened-to-it.md) A Heinzel has a mood, made of what happened to it | proposed · 26 Dec<br>partial |  |
| [0222](0222-a-heinzel-looks-up-what-was-said-in-its-own-records.md) A Heinzel looks up what was said in its own records | proposed · 26 Dec<br>built |  |
| [0223](0223-a-heinzel-thinks-back-on-its-day-once-a-night.md) A Heinzel thinks back on its day once a night | proposed · 26 Dec<br>built |  |
| [0224](0224-a-heinzel-runs-commands-behind-a-fence.md) A Heinzel runs commands behind a fence | proposed · 26 Dec<br>built |  |
| [0225](0225-a-heinzel-moves-between-connected-workspaces.md) A Heinzel moves whole between connected workspaces, and never works in two | proposed · 26 Dec<br>built |  |
| [0226](0226-who-searches-the-web-is-a-plugin-or-else-the-heinzels-own-ai.md) Who searches the web is a plugin, or else the Heinzel's own AI | proposed · 26 Dec<br>partial |  |
| [0227](0227-the-talk-with-a-heinzel-has-a-model-and-an-effort-of-its-own.md) The talk with a Heinzel has a model and an effort of its own | proposed · 26 Dec<br>built |  |
| [0228](0228-a-heinzel-sends-helpers.md) A Heinzel sends helpers | proposed · 26 Dec<br>built |  |
| [0229](0229-a-heinzel-senses-its-surroundings.md) A Heinzel senses its surroundings, and hears only what is different | proposed · 26 Dec<br>partial |  |
| [0230](0230-speech-becomes-words-on-the-persons-own-mac.md) Speech becomes words on the person's own Mac | accepted · 26 Dec<br>built |  |
| [0231](0231-a-topic-is-a-tag-that-heinzels-follow-and-write-to.md) A topic is a tag that Heinzels follow and write to | proposed · 26 Dec<br>built |  |
| [0232](0232-a-person-points-with-an-at-and-a-heinzel-works-on-a-copy.md) A person points with an @, and a Heinzel works on a copy | proposed · 26 Dec<br>built |  |
| [0233](0233-a-screenshot-goes-into-the-message-by-one-press.md) A screenshot goes into the message by one press | proposed · 26 Dec<br>built |  |
| [0234](0234-a-chat-is-walked-by-its-time-and-its-sections.md) A chat is walked by its time and its sections | proposed · 26 Dec<br>partial |  |
| [0235](0235-a-small-model-on-this-mac-names-and-sorts.md) A small model on this Mac names and sorts | proposed · 26 Dec<br>partial |  |
| [0236](0236-a-heinzel-works-on-pictures-and-makes-files.md) A Heinzel works on pictures and makes files | proposed · 26 Dec<br>partial |  |
| [0237](0237-a-heinzel-has-skills-makes-them-and-changes-them.md) A Heinzel has skills, makes them and changes them | proposed · 26 Dec<br>partial |  |
| [0238](0238-a-heinzel-makes-artifacts-and-the-first-kind-is-a-widget.md) A Heinzel makes artifacts, and the first kind is a widget | proposed · 26 Dec<br>partial |  |
| [0239](0239-what-a-heinzel-says-it-did-is-held-against-what-it-did.md) What a Heinzel says it did is held against what it did | proposed · 26 Dec<br>built |  |
| [0241](0241-a-heinzel-opens-any-public-address-and-after-something-private-only-a-chosen-one.md) A Heinzel opens any public address, and after something private only one the person chose | proposed · 26 Dec<br>built |  |
| [0242](0242-everything-about-a-heinzel-can-be-seen-in-one-place.md) Everything about a Heinzel can be seen in one place | proposed · 26 Dec<br>partial |  |
| [0243](0243-a-chat-with-a-heinzel-on-another-own-computer-is-carried-through-the-connection.md) A chat with a Heinzel on another own computer is carried through the connection | proposed · 28 Dec<br>built |  |
| [0244](0244-a-page-of-a-heinzel-is-built-from-parts-that-hz-draws.md) A page of a Heinzel is built from parts that hz draws | proposed · 26 Dec<br>partial |  |
| [0245](0245-a-heinzel-brings-an-alert-up-only-at-its-persons-word.md) A Heinzel brings an alert up only at its person's word | proposed · 26 Dec<br>partial |  |
| [0246](0246-files-and-skills-are-the-same-on-all-macs-of-a-person.md) Files and skills are the same on all Macs of a person, and words in them are found on each | proposed · 26 Dec<br>partial |  |
| [0247](0247-an-outside-agent-gives-a-heinzel-a-task.md) An outside agent gives a Heinzel a task | proposed · 26 Dec<br>partial |  |
| [0248](0248-a-heinzel-works-in-its-persons-calendar-and-files.md) A Heinzel works in its person's calendar and files | proposed · 26 Dec<br>partial |  |
| [0249](0249-a-native-widget-of-a-heinzel-is-data-that-one-widget-of-the-app-draws.md) A native widget of a Heinzel is data that one widget of the app draws | proposed · 26 Dec<br>partial |  |
| [0250](0250-a-heinzel-takes-over-a-scheduled-task-of-claude-beside-the-old-one-first.md) A Heinzel takes over a scheduled task of Claude, beside the old one first | proposed · 28 Dec<br>partial |  |
| [0251](0251-two-places-and-two-clocks-the-persons-and-the-workspaces.md) Two places and two clocks: the person's and the workspace's | proposed · 28 Dec<br>partial |  |
| [0252](0252-an-answer-shows-its-steps-and-each-of-them-opens.md) An answer shows its steps, and each of them opens | proposed · 28 Dec<br>built |  |
| [0255](0255-every-change-of-a-heinzel-is-told-once-with-a-number-and-seen-everywhere.md) Every change of a Heinzel is told once, with a number, and seen everywhere | proposed · 28 Dec<br>partial |  |
| [0256](0256-every-job-says-which-model-version-and-effort-it-runs-on.md) Every job says which model, version and effort it runs on | proposed · 28 Dec<br>built |  |
| [0257](0257-a-heinzel-shows-pictures-from-the-web-that-hz-fetches-and-keeps.md) A Heinzel shows pictures from the web that hz fetches and keeps | proposed · 28 Dec<br>built |  |
| [0258](0258-hz-looks-at-a-web-page-for-a-heinzel-and-wakes-it-only-when-it-has-turned-so.md) hz looks at a web page for a Heinzel, and wakes it only when it has turned so | proposed · 28 Dec<br>built |  |
| [0259](0259-a-heinzel-says-what-it-did-from-hzs-record.md) A Heinzel says what it did from hz's record | proposed · 28 Dec<br>built |  |
| [0264](0264-a-task-runs-on-a-schedule-or-on-a-trigger-that-hz-checks-without-ai.md) A task runs on a schedule or on a trigger that hz checks without any AI | proposed · 29 Dec<br>partial |  |
| [0265](0265-a-heinzel-knows-the-connected-workspaces-their-status-and-version.md) A Heinzel knows the connected workspaces, their status and their version | proposed · 29 Dec<br>built |  |
| [0266](0266-a-note-links-files-and-shows-pictures.md) A note links files and shows pictures by where they are, never by a copy | proposed · 29 Dec<br>built |  |
| [0267](0267-the-places-its-triggers-use-move-with-a-heinzel.md) The places its triggers use move with a Heinzel | proposed · 30 Dec<br>built |  |

</div>
<!-- adr-index:end -->

The pull requests are the ones that built the record, empty where none is known (the founding records came with the
first commit).

ADRs 0021–0024 are
proposed together and disagree on a few points (data file format, the shared `inventory` module, canonicalization,
selector grammar); each lists them under More Information.

## Rules

- **Statuses:** `proposed` → `accepted` or `rejected`; later `deprecated` or `superseded` (with `superseded-by`).
- **Accepted records are immutable.** Only their front matter changes (`status`, `superseded-by`, `amended-by`); a
  changed decision is a new ADR that supersedes or amends the old one, with the links set on both.
- **Numbers** are sequential and never reused; files are `NNNN-title-in-kebab-case.md`.
- **This index** is generated from the records' front matter by `make docs` (`scripts/generate_docs.py`): title, status,
  date and `implemented-by` (the pull requests that built it, by number, never the one that only wrote the record).
  `tests/unit/documentation_test.py` checks the template, this table and the links between records.
- New ADR: copy [0000-template.md](0000-template.md) or use the `write-adr` skill.
