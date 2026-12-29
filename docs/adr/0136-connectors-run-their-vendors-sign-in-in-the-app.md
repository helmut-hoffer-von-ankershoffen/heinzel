---
status: accepted
date: 2026-11-07
implementation: partial
decision-makers: maintainer
amends: 0055
amended-by: 0200
related: 0028, 0035, 0047, 0068, 0094
---

# 0136: Connectors run their vendor's sign-in in the app

## Context and Problem Statement

A connector's sign-in is a command the person runs in a terminal (ADR 0055): `gws auth login --scopes ...` for
Google. The calendar footer needs Google Calendar write access to decline, extend or annotate a meeting, and the
maintainer asked that the app wrap whatever permissions it needs: "The user must not be forced to use the gws CLI
themselves to auth." How does a person connect a tool, see what it was granted, and allow more, without a terminal,
while the vendor's tool keeps owning the secrets?

## Decision Drivers

- The vendor's tool owns the sign-in and its secrets (ADR 0035); hz never sees, stores or logs a token.
- The person's click on the vendor's own consent screen is the only manual step; nothing may automate it.
- Ask for the minimum: write access only when a feature that needs it is first used, explained in plain words.
- Generic: Google first; Slack and Atlassian follow through the same contract. Core never names a plugin (ADR 0094).
- Unknown stays unknown: a grant is shown granted only when the vendor confirms it.

## Considered Options

- **A sign-in let: the connector's provider runs its vendor's supported flow; core runs and tracks it** (chosen)
- **Open the in-app terminal with the sign-in command** (ADR 0055's plan): still a terminal, and a phone has none.
- **hz runs OAuth itself** with its own client and stores the tokens: hz would hold every vendor's secrets.

## Decision Outcome

Chosen option: **a sign-in let**, because the vendor's tool already has a supported flow that prints its consent page
and stores its own credentials; hz only needs to start it, show the page and read back the outcome.

- **`module.sign_in(grants=[...])(Provider)`** declares a `SignInLet`. Each `Grant` has a name, a short title, a
  plain-words explanation, the capability and modes it serves, the vendor scopes it takes (shown, never secret) and
  whether a first sign-in asks for it. The provider implements `SignInProvider`: `status(live=...)` (who, which
  grants are granted, missing or unknown, whether the tool is ready or how to install it through its supported path,
  any expiry or refresh problem), `sign_in(grants, progress, stop)` and `sign_out()`. Its `Login` checks stay as
  they are: doctor and `hz system connector list` are unchanged and offline.
- **`system.connector`** runs sign-ins: `access` (status, `--live` asks the vendor once), `connect` (asks for every
  grant that is granted, needed by what is bound, or a default nothing confirms either way, plus `--allow`; a vendor
  that replaces its scopes on each sign-in keeps the others), `flow`, `cancel`, `open` and `disconnect`. A sign-in
  runs in a thread of the serving process with a fifteen-minute limit; a second `connect` stops the first. The CLI
  waits, says the consent page and opens it in this machine's browser; the web app polls.
- **Where consent happens**: progress carries the consent page, a device code when the vendor offers one, and
  `finish_on`. `host` means the vendor returns the browser to a local address on the machine hz runs on, so the page
  is opened there, and a phone reaching hz over Tailscale is told so instead of getting a page that could not
  complete.
- **Secrets**: only https consent pages, codes and plain words cross the contract, each cleaned to one line. The
  service writes no log. The operations are on the CLI and the private web head only: not MCP, nor the open REST
  head (ADR 0047, ADR 0068), so no agent is handed a tool that starts a sign-in. That is not a hard boundary: an
  agent with a shell can run the CLI, as it can run a vendor's own sign-in command today. What holds either way is
  that a grant takes effect only on the vendor's consent page, from the person's click. Only the CLI waits for the
  sign-in; on the web head `connect` returns at once, and the page opens through `show` or `open`.

**Amendment: one press, from any device.**

A person in front of their calendar's "could not be read" was told to run a command, and on a tablet was only told to
go to the computer. So the button stands wherever such a finding stands, on every paired device, and one press is all:

- **`connect --show`** opens the consent page on the machine hz runs on as soon as the vendor's tool names it. The web
  head asks for it on every device, because the vendor's answer goes to a local address there: opened on the device at
  hand, that page could not complete. `open` stays for opening it again. From a cancel or the time limit on nothing
  opens any more, also while the tool still stops. The flow says whether a browser took the page (`opened`).
- **`access` names the computer** (its name in System Settings, else its host name), so that another device can say
  "Go to '<name>': the page is open there". A vendor whose page finishes anywhere (`finish_on` `anywhere`, a device
  code) opens in the browser at hand instead.
- **One press never asks for more than the person chose, and takes nothing away unnoticed.** `access` says what it
  would ask for (`asks`): what holds or is needed, and what was allowed the last time a sign-in through hz succeeded.
  Every card, the connector's page included, says it in one line with a way to change it. hz keeps the names of those
  grants for each connector (`<state>/sign-in-grants/`), nothing of the account. A sign-out and `hz setup` of the
  connector, which may sign in with others, forget them, and nothing is asked for a capability the person has since
  given to another connector or to none. When hz does not know what was allowed (`remembered` is false) and the vendor
  does not say either, the card asks "Read only, or read and change?" first, and names what neither asks for. `gws auth
  status` names the scopes of a sign-in Google still accepts, by asking Google for a new token; of one that ended, which
  is when the card stands there, it can't.
- **A sign-in names its account** once it worked. The vendor's page is answered at another place than the press, and a
  tool may not check who answered (`gws` checks no `state`), so a strange account must be seen. When the tool does not
  say who it was, hz asks the vendor once.
- **A sign-in that runs is one for all heads**: whoever looks sees it and can cancel it, also when it was started on
  another device.
- **Not taken: finishing on the other device.** `gws` takes the answer at a random port of its own machine and checks
  no `state`; having the person copy the failed address over would train them to hand a one-time code to a page. The
  safe way is an app that listens on its own device's local address (RFC 8252) and hands the answer to the flow it
  started over the paired connection. That needs the contract to take an answer, and stays open.

Who can press: what could before, the CLI and a session or paired device of the web head, whose requests another site
can't send (Host, Origin and `Sec-Fetch-Site`). A press only ever opens the vendor's own https page.

### Consequences

- Good: Settings can say "signed in as ada@example.com", list each grant with what it permits, and offer Connect,
  Reconnect, Allow and Disconnect, with no terminal.
- Good: a feature that needs write access can ask for exactly that grant when first used.
- Bad: a sign-in in progress lives in one process; if hz restarts, the person starts it again.
- Bad: a vendor without a device flow (`gws`) can only finish on the machine hz runs on.

### Confirmation

`tests/unit/kernel/sign_in_test.py` (declarations and cleaning) and `tests/unit/modules/connector_sign_in_test.py`
(grant choice, progress, wait, cancel, timeout, isolation of a failing provider, open, disconnect) with a fake
provider; `web/src/layout/ConnectorSignIn.test.tsx` and `web/e2e/sign-in.mjs` for the button. The Google plugin's
sign-in is tested against a fake `gws` that prints a consent page and succeeds. Still to come: Slack and Atlassian
sign-ins.

## More Information

Amendment, a secret no sign-in can fetch: some vendors issue a secret only on their own settings page (Slack's
app-level token and Client Secret). Sending the person to a terminal for it breaks the flow, so a `SignInStatus` may
list `secrets`: the name of a credential, a title, a hint, how such a value begins and whether one is stored. The web
app shows a password field for each and posts the value once to `system.connector.store-secret`, which writes it to
the credential store (ADR 0030) and never returns it. A value that begins otherwise is refused before it is stored.

The operation is private and web-only, like `ai access set-key`, and writes only a name the sign-in asks for that the
sign-in's own distribution declares, so it is not a general way to write credentials from a page. This amends the
first decision driver: for these values hz receives the secret from the person, stores it and never logs or shows it.
