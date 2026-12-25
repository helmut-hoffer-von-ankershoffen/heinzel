---
title: Privacy notice
description: What data is processed when you visit heinzel.team or use the hz app.
---

# Privacy notice

*Status: 25 December 2026.*

## In short

- Visiting this website sets **no cookies** and uses **no analytics, tracking or advertising services**. It loads
  **no fonts, scripts or videos from third parties**. The only images from third parties are the five status badges
  on the homepage, which your browser loads from `img.shields.io` and `sonarcloud.io` (section 7); otherwise your
  browser contacts only `heinzel.team`. A real browser checks this automatically with every change to the website.
- The website is hosted on **GitHub Pages**. GitHub necessarily processes your IP address when you visit
  (section 3).
- The **hz app** runs on your computer. It sends **no telemetry** to us (section 9).

## 1. Controller

The controller within the meaning of Art. 4(7) GDPR is:

Helmut Hoffer von Ankershoffen<br>
[Postal address in the imprint](imprint.md)

Email: [helmut@heinzel.team](mailto:helmut@heinzel.team)

Use the same address for any data protection question.

## 2. What we process ourselves

The website consists of static files. We run no web server of our own, keep no access logs of our own and do not analyse
visits. The only data we receive ourselves is what you write to us (section 5), what the push relay needs if you switch
it on in the app (section 9) and, in future, reports you explicitly send (section 10).

## 3. Hosting on GitHub Pages

The website is served by GitHub Pages, a service of GitHub Inc., USA (part of Microsoft). According to GitHub, your IP
address is logged and stored for security purposes when you visit a page, whether or not you are signed in to GitHub.
GitHub's privacy statement says further technical details may be collected, such as the time of the request, the page
and the referrer. We have no influence on these logs.

- *Purpose:* secure and stable delivery of the project website.
- *Legal basis:* Art. 6(1)(f) GDPR (legitimate interest in publishing the website).
- *Recipient:* GitHub Inc., as processor or as an independent controller for its own security logs.
- *Third country:* USA. GitHub states that it participates in the EU-U.S. Data Privacy Framework (adequacy decision of
  the European Commission, Implementing Decision (EU) 2023/1795, Art. 45 GDPR) and otherwise relies on standard
  contractual clauses (Art. 46 GDPR).
- *Retention:* determined by GitHub.

We use neither cookies nor scripts for this, and in our checks GitHub sets no cookies when pages are fetched (see
section 6).

## 4. Domain and redirects: Cloudflare

The domain `heinzel.team` uses Cloudflare's name servers (Cloudflare, Inc., USA). When your device or internet provider
resolves the website's address, Cloudflare sees the IP address of the requesting DNS resolver and the name asked for.
The pages themselves are not served through Cloudflare; your browser connects directly to GitHub Pages.

Other domains that forward to this website are operated through Cloudflare. For that, Cloudflare processes the
visitor's IP address and the requested address to carry out the redirect.

- *Purpose:* reachability of the domains and redirects to the website.
- *Legal basis:* Art. 6(1)(f) GDPR.
- *Third country:* USA. Cloudflare states that it participates in the EU-U.S. Data Privacy Framework and relies on
  standard contractual clauses as a fallback.

## 5. Contact by email: Cloudflare Email Routing and Resend

**Incoming email** to addresses on `heinzel.team` is received by Cloudflare (Email Routing) and forwarded to a mailbox
of the controller. Cloudflare processes sender and recipient addresses, metadata and the message content as far as
needed for forwarding. Please do not send sensitive data by ordinary email.

**Outgoing email** from addresses on `heinzel.team` is sent through the Resend service (Resend, USA). Resend processes
recipient address, metadata and message content. In its data processing agreement Resend states that it applies
standard contractual clauses and refers to the EU-U.S. Data Privacy Framework.

- *Purpose:* answering your enquiry and communicating with you.
- *Legal basis:* Art. 6(1)(b) GDPR if your enquiry aims at a contract or pre-contractual measures, otherwise
  Art. 6(1)(f) GDPR (legitimate interest in answering enquiries).
- *Retention:* we delete your message once your enquiry is dealt with and no legal retention duty applies. Cloudflare and
  Resend apply their own periods.

## 6. Cookies and browser storage (§ 25 TDDDG)

The website sets **no cookies**.

The page theme (Material for MkDocs) writes one entry to your browser's local storage when a page opens (`localStorage`,
key ending in `__palette`). It holds the colour scheme, light or dark, so that it stays the same on the next pages.

The entry stays on your device, is not transmitted and holds no identifier. We regard it as strictly necessary to provide
the display switch that is offered (§ 25(2) no. 2 TDDDG), so we do not ask for consent. You can delete the entry in your
browser settings at any time.

Search and the copy buttons run entirely in your browser; search terms are not transmitted.

## 7. Links to other websites

The pages link to GitHub, to YouTube (soundscapes), and to third-party documentation. **Only when
you follow a link** do you leave this website, and the operator of the target site processes your data under its own
privacy notice (for YouTube: Google Ireland Limited or Google LLC). Videos or thumbnails from YouTube are neither
embedded nor preloaded on this website.

Images from other repositories (screenshots) are downloaded once when the website is built and served from
`heinzel.team`; your browser does not fetch them from third parties.

**Status badges on the homepage.** The homepage shows five status badges (license, OpenSSF Best Practices, CodeQL,
quality gate and security rating) so that they show the current state. Your browser loads them when you open the
homepage: four from `img.shields.io` (Shields.io) and one from `sonarcloud.io` (SonarCloud). Like any web server,
these services receive your IP address and the usual request data (the badge's address, the time, your browser's
identification and the page that embeds it). No cookies are set by us for this. Their own privacy notices apply.

- *Purpose:* show the project's current license and quality checks before you install it.
- *Legal basis:* Art. 6(1)(f) GDPR (legitimate interest in showing current, verifiable project checks).
- *Recipients:* the operators of Shields.io and SonarCloud.

## 8. Disclosure

Apart from the service providers named (GitHub, Cloudflare, Resend) we do not pass personal data on. We use no credit
agencies, no advertising networks and no social plug-ins.

## 9. The hz app (Heinzelmännchen)

The `hz` app is free software that you install and run on your own computer. It sends nothing to a service of ours unless
you switch on push notices or play one of the project's albums (both below). Having reviewed the source code (the Python package, the web
interface and the desktop shell):

- **No telemetry.** The app contains no code that sends usage data, crash reports or metrics to us or to third parties; this is a
  project rule ([ADR 0027](adr/0027-nothing-is-sent-home.md)). The `hz report` command writes a local log in your state directory and copies it into your own team's repository only
  when you tell it to.
- **What hz's requests for versions and plugins carry.** Your IP address, the User-Agent `heinzel/<version>`, and an
  address that names the repository, packages and versions asked for. hz adds no identifier or data of yours. Where it
  reads `api.github.com` for plugins, it uses the GitHub CLI `gh` with your login if `gh` is installed, else the token you set
  as `GH_TOKEN` or `GITHUB_TOKEN`, else nothing.
- **Check for new versions (automatic).** When you run a command, `hz` asks `github.com` for the latest release in the
  background, at most once an hour. On the Beta and Dev channels it also asks `pypi.org`; `api.github.com` is the
  fallback ([ADR 0031](adr/0031-update-check.md)). No access token is sent. The check does not run in CI environments.
  Turn it off with the `update_check` setting or `HZ_UPDATE_CHECK=false`.
- **Automatic updates (on; turn them off in the footer's Updates pane or in Settings).** Only while the web app's
  server (`hz ui serve`) runs, and only for an installed hz (never from a source checkout, under tests or in CI). It
  looks 1 to 5 minutes after it starts, then about every 30 minutes, on the Dev channel about every minute:
  - `github.com`, `pypi.org` and `api.github.com` for the newest hz, as above, and when there is a newer one for that
    release's files, commit and test verdict.
  - `pypi.org` for the releases of each plugin installed from PyPI; `github.com` and `api.github.com` for those of
    plugins installed from GitHub.
  - When installing, after a 30-second warning: `uv` downloads exactly the announced versions from PyPI (`pypi.org`,
    `files.pythonhosted.org`) or from `github.com`, and may contact the git remote of a plugin you installed from git.
    The desktop app comes from `github.com`.
  - Turn automatic updates off with the `auto_update` setting or `HZ_AUTO_UPDATE=false`. With `update_check` off
    (`HZ_UPDATE_CHECK=false`), none of these requests is made
    ([ADR 0116](adr/0116-automatic-updates-are-scheduled-by-the-running-app-server.md)).
- **Plugin catalog and search (on your action).** The plugin area reads the catalog from `heinzel.team` (this website,
  section 3), and pictures of plugins from `raw.githubusercontent.com`. A search asks `api.github.com` with your search
  term. Adding a plugin from PyPI sends the package name to `pypi.org`. `hz system release` and
  `hz system changelog --newer` ask the same hosts for hz's releases and notes.
- **Push notices to your iPhone, iPad or Mac app (preview, off by default).** After you switch on `push_notices` and
  allow it in the app, your computer sends each notice to our relay `push.heinzel.team`, which hands it to Apple
  ([ADR 0176](adr/0176-push-notices-through-a-heinzel-relay-end-to-end-encrypted.md)).
  - *What the relay receives:* your computer's IP address, a public key of this installation, your device's Apple push
    token, and for each notice the time, the size and the encrypted text. Neither we nor Apple can read the text.
  - *Purpose:* delivering the notices you asked for.
  - *Legal basis:* Art. 6(1)(b) GDPR. <!-- LAWYER: legal basis is a proposal -->
  - *Recipients and third country:* Cloudflare, Inc., USA, which runs the relay for us (see section 4), and Apple Inc.,
    USA, which delivers the push. <!-- LAWYER: confirm the recipients and the transfer basis for Apple -->
  - *Retention:* the relay keeps no logs. It deletes the push token 60 days and the installation's key 90 days after
    they were last registered, the push token also when the device is unregistered.
- **AI providers (your choice).** By default the app uses the Claude Code CLI on your computer, which talks to
  Anthropic; other providers (for example OpenAI) can be configured. Prompts and content go to the provider you choose
  and are subject to its terms.
- **Soundscapes.** The local web interface embeds YouTube only after you press Play on a streamed soundscape (by default
  through `youtube-nocookie.com`).
- **Music tracks (the albums "Stay Close Until We See the Light" and "Dreaming of Electric Snow" by Latent Heinzels).**
  Nothing is requested from the music host before you press Play or open an album's track list. Then the app loads the
  catalog of both albums and, after Play, the tracks of the one you picked: the catalog from
  `https://latent-heinzels.heinzel.team/media/catalog.json` and the tracks from
  `https://latent-heinzels.heinzel.team/media/sha256/<hash>.mp4`, where `<hash>` is the file's SHA-256. The host is on
  Cloudflare. That host may redirect to the same file on `latent-heinzels.com` or `hard-felt.com`; saving files, the app accepts no
  other target; while streaming, the iPhone, iPad and Mac apps use the system player, which follows the host's redirects. A soundscape from a plugin may also name tracks on `media.heinzel.team`, only after Play; that host does
  not serve audio yet, and the app refuses the redirect it gives today.
  - *What it receives:* your IP address, browser and system details (the desktop app adds its name and version),
    language, which catalog and track files and parts of them load and when, and any cookie that host or
    `heinzel.team` had set. In the web page it gets no referrer and not the app's address.
  - *Purpose:* delivering the music you asked to play.
  - *Legal basis:* Art. 6(1)(f) GDPR. <!-- LAWYER: legal basis is a proposal -->
  - *Recipient and third country:* Cloudflare, Inc., USA, as described in section 4.
  - *Retention:* determined by Cloudflare. <!-- LAWYER: confirm once the host exists -->
- **Local data.** Configuration, profile (handle, GitHub login, name, work email, if you enter them), chat history,
  telemetry logs and caches are files in your user folders; credentials are in the operating system's keychain. The app
  transfers data only if you set a destination (for example `[system.state] personal`) or use team features, and then
  by Git to your own repository.

We have not examined the behaviour of third-party plugins, of programs the app calls (Claude Code, Codex, `gh`, `uv`,
`git`) or of services you connect; their own privacy notices apply. If you use the app for other people, you are
responsible for their data yourself.

## 10. Reports from the app (not available yet)

**This feature does not exist yet.** Today no part of the app or the website processes such a report. This section says
what will apply once it ships. We will change it, with the status above, at that point.

In future you can send a report to the maintainer from the app, the command line, the MCP server or the API, for
example about a bug or a wish. Then:

- *What is sent:* the text of your report and, if you choose, a screenshot or a selected element of the interface.
  You see exactly what will be sent beforehand and approve it explicitly. Nothing leaves without your approval.
- *Nothing automatic:* there are no automatic reports, no crash reports and no telemetry. A report exists only when
  you trigger it.
- *Purpose:* to read and answer the report and to fix the problem or consider the suggestion.
- *Storage:* privately by the maintainer, on their own systems in Germany. Reports are not placed in public issue
  trackers.
- *Legal basis:* your consent, Art. 6(1)(a) GDPR, which you give by sending. You may withdraw it at any time with
  effect for the future (Art. 7(3) GDPR).
- *Retention:* up to 12 months after the report is closed, then we delete it. <!-- LAWYER: retention period is a proposal -->
- *Deletion:* write to [helmut@heinzel.team](mailto:helmut@heinzel.team) naming the report, and we delete it sooner.

The existing `hz report` command is unrelated: it only writes a local log (section 9).

Screenshots can show third parties' data or your work. Check the preview before you send.

## 11. Your rights

You have the right against the controller to:

- access (Art. 15 GDPR)
- rectification (Art. 16 GDPR)
- erasure (Art. 17 GDPR)
- restriction of processing (Art. 18 GDPR)
- data portability (Art. 20 GDPR)
- **object** to processing based on legitimate interests (Art. 21 GDPR)

You may withdraw any consent at any time with effect for the future (Art. 7(3) GDPR). We rely on no consent. Write to us
at [helmut@heinzel.team](mailto:helmut@heinzel.team).

You also have the right to lodge a complaint with a data protection supervisory authority (Art. 77 GDPR), in particular
in the Member State of your habitual residence, place of work or the place of the alleged infringement.

## 12. Obligation to provide data, automated decisions

You are not obliged to provide us with data. A website cannot technically be delivered without an IP address. There is
no automated decision-making, including profiling (Art. 22 GDPR).

## 13. Changes

We update this notice when the website or the law changes. The status at the top of this page applies; the change history
is in the
[Git repository](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/commits/main/docs/privacy.md).
