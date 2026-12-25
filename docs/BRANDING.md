# Branding

This page fixes the names, taglines and claims of Heinzelmännchen. `tests/unit/branding_test.py` keeps the key strings aligned.

## The name has five forms, each with one job

- **Heinzelmännchen** is the product. Use it in prose, titles and the web app.
- **`hz`** is the command. **`heinzel`** is the distribution on PyPI and the Python import.
- **heinzelmaennchen** is the ASCII form for identifiers, bundle names and package slugs. Do not use any other ASCII spelling.
- **a Heinzel, Heinzels** names one product actor or several: "Adi is a Heinzel who drafts weekly team status reports for approval." Always capitalize Heinzel and Heinzels. It is never the product name, so "Install Heinzel" is wrong.
- Reserve **helper** for technical functions and other non-product meanings.
- Never write that a named Heinzel is an agent, an AI or a bot. Describe it by name and job.
- **Heinzel Notifier** keeps its capital. It is the macOS notification app.

## Three sentences, each with a place

- **Tagline:** "Less busywork. More good work." It is the hero on the Pages home and the opening of `PYPI.md`.
- **Descriptor:** "Durable agents accelerating product teams, like the little elves from Cologne." It appears in the CLI banner, app about view, Pages home and web manifest. The CLI and app about view may break the sentence after the comma.
- **Description:** "Heinzelmännchen is an open-source crew of Heinzels that drafts your team's busywork and asks before anything leaves your machine."
- The description is the one-liner for `README.md`, `PYPI.md`, the home page description, the plugin marketplace and the MCP server.
- Where the field already names the project (`pyproject.toml`, `site_description`), drop the leading "Heinzelmännchen is".

## We do not claim what we have not shown

- We do not yet say autonomous, automatically, while you sleep, sends, publishes, delivers, secure or reliable.
- No run has been proven unattended with a live provider. Only the release-draft workflow writes into a shared
  document, after a person's approval.
- A claim needs a receipt beside it: a test, a release note or a recording that shows it.
- Heinzels draft, and a person approves. Write "drafts" where the product does not yet do more.

## ACME is the fictional company

- **ACME**, all caps, is the display name of the made-up company in prose and UI text.
- **`acme`** is the identifier in commands, package names and config, such as `acme-example` on GitHub.
- Mixed case is not used. Class names such as `AcmeService` follow code style. ADRs and research keep their history.

## Three guides, and only three

- **Pip** is young and slim, with a blue hat and a teal shirt. Pip guides time and first steps.
- **Ada** is grown, with a teal hat and a rose shirt. Ada guides inputs, connections and drafts.
- **Otto** is old, with a slate hat, an ochre shirt and a long beard. Otto guides decisions, review and reference.
- The art lives in `scripts/site_characters.mjs`. Alt text must describe these looks.

## Terminal art is a garnish

- The three-Heinzel product mark appears in bare `hz`, `hz --version`, setup and the installer welcome.
- A walking glyph shows during work, and a finish glyph shows when it ends.
- `hz --help` has no art, by design.
- Art is off with `--json`, `NO_COLOR`, `CI`, a dumb `TERM` or the playful setting turned off.

## A team is the logo, one Heinzel is one voice

- Heinzelmännchen is a team of Heinzels working together for people ([design/README.md](../design/README.md)), so the product mark is plural: the swarm, `mark.svg`, is the site logo, the theme logo, the sidebar header and its rail, the GitHub Pages header, footer and favicon, and the CLI banner. Never one Heinzel as the logo.
- One Heinzel stands for one voice: the chat button and the assistant in a conversation, a testimonial or quote, a named Heinzel on its page. Good: the chat button is a head; a quote shows the Heinzel who speaks. Bad: one bust beside the product name; the swarm as a chat avatar.
- The bust, `favicon.svg` and the app icons, is the app's icon (the web app and the notifier), not the logo. The desktop app's icon is the exception: three Heinzels, `desktop/assets/heinzel-trio.svg`, drawn into `heinzel.icns` (`uv run --script scripts/notifier.py desktop-icon` redraws only that one).
- All of them derive from `web/src/components/heinzel.ts`. Regenerate them with `make icons`.

## Domains

- `heinzel.team` is the canonical domain.
- `hz.team`, `heinzelmaennchen.team` and `heinzelmännchen.team` redirect to it.
