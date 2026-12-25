---
status: accepted
date: 2026-12-20
implementation: partial
decision-makers: owner (product: the Mac app only), security review (shape)
amends: 0173
amends-0173: the signed Mac app alone reads Chrome's key, decrypts and writes; hz names sites and keeps names; the desktop app only removes
related: 0115, 0117, 0140, 0162
---

# 0189: The signed Mac app reads Chrome's key and imports the cookies itself

## Context and Problem Statement

[ADR 0173](0173-the-person-imports-chrome-sign-ins-into-the-built-in-browser.md) lets hz's Python read Chrome's
Safe Storage password, decrypt the chosen sites' cookies and hand the values to the desktop app over the browser
bridge. Two limits of that are written in it. A program of the same macOS user can take the bridge while no desktop
app is connected, answer the consent itself and receive the values. And macOS grants the Keychain item to the program
that asked, which is the Python interpreter: after "Always Allow", every script that interpreter runs reads Chrome's
key without a prompt. Where must the key be read and the values live so that neither holds?

## Decision Drivers

- No cookie value and no key on the bridge, the relay socket or in any process of hz.
- A Keychain grant that binds to one signed program, not to an interpreter.
- No cookie in the built-in browser without an undo record, also when an answer is refused or lost.
- Agents keep the browser they have.

## Considered Options

- **The signed Mac app reads, decrypts and writes; hz orchestrates and keeps names** (chosen)
- **Authenticate the bridge taker by its code signature and keep decrypting in Python**: closes the fake taker, but
  the Keychain grant still covers the interpreter.
- **A signed helper tool that prints the key to hz**: the grant binds to the helper, but any program can run the
  helper, so it is the interpreter again.
- **The Electron desktop decrypts**: a second copy of the crypto in a second app; the owner chose the Mac app only.

## Decision Outcome

Chosen option: **the signed Mac app reads, decrypts and writes**, and nothing else does. It replaces ADR 0173's sections
"Reading and decrypting" and "Where values go" and the desktop's part of "Who decides".

**hz (Core)** checks the person, has the app list profiles and sites (see "Listing" below), asks for consent
(`cookies_consent`), then sends `cookies_import {grant, profile, sites}` with at most 25 sites and keeps the ledger.
There is no command that would hand a value over, and no code in hz that asks for Chrome's key or opens a value
(a test keeps it so); where hz reads Chrome's cookie file itself, it reads hosts and expiry alone. Without the Mac app connected an import
is refused before any dialog and says so.

**The Mac app has a place of its own on the bridge, for these commands alone.** It hands `hz ui attach` a bridge token
on stdin with the option `--cookie-bridge-token-stdin`; the service keeps it in a slot beside the desktop app's
(`BridgeSlots`), and the kernel has a `CookieBridge` beside the `BrowserBridge`. So the desktop app keeps the browser
agents open tabs in while the Mac app is open, and neither can take the other's place. A service that restarts itself
hands both tokens on, and the app opens its socket again.

The token goes over the owner-only control socket and never over hz's port, since another program may listen there while
hz is down. hz shows first that it knows the token, by a keyed hash (HMAC-SHA256) over a random value of each side and
the port; then the app shows the same, and only then it answers. Each attach has a new token. A restarted service gets it
only together with the socket itself: on a port that was free for a moment another program may sit in between.

The option is no authentication: any program of the same user can register a token while the app is not connected. It then
learns which sites the person chose, the profile and the counts, at a removal also the names and paths of the imported
cookies, and no value. For five seconds after a restart only the app that had the place gets it.

An hz from before the option refuses it as unknown (a usage error); the app then attaches without it. `HZ_CALLER`, the label the desktop apps may set on their own commands, is no longer refused when an
attach has to install the service.

While hz doesn't serve the app, it looks every 30 seconds which process of the service answers, and attaches again with a
new token, once for each (three times if that fails). So an app that attached before an update reached the service, or
whose service crashed, has its place back without being quit. The desktop app does the same (ADR 0162).

Connected, the app answers `cookies_probe`, `cookies_profiles`, `cookies_sites`, `cookies_consent`, `cookies_import`,
`cookies_ack`, `cookies_remove` and `cookies_end` for the agent `person:cookie-import`, and refuses every tab command and `cookies_set`.

**Listing.** macOS 27 keeps every program out of Chrome's folder, also out of its `Local State`,
until the person allows that program in System Settings, Privacy & Security, Files & Folders. Apple's release notes say
that such access is denied by default, that the person can manage it there, and that a process without a bundle
identifier can't be given it. hz's service is a Python process without one, so it can never be allowed; the signed app
can. Therefore the app lists:

- `cookies_profiles {}` answers `{state: "listed", profiles: [{id, name}]}`, and `cookies_sites {profile}` answers
  `{state: "listed", sites: [{site, cookies}], skipped}`. The app reads hosts and expiry for it, never a cookie's name or
  value. hz checks the answer as strictly as an import's: exact fields, at most 100 profiles and 10,000 sites, every site
  a registrable domain; anything else is refused whole.
- Without a list the answer is `{state}` alone: `blocked` (macOS did not allow it), `waiting`, `missing` (no Chrome, no
  such profile) or `unreadable`. hz has the sentences, so an app never puts words of its own on hz's page. A refusal is
  told as one, by the error macOS gives, and never taken for a missing Chrome.
- macOS may hold a read until the person has answered. The app reads on a thread of its own, one read at a time, and
  answers `waiting` after 45 seconds, before hz stops waiting at 60.
- `cookies_probe` says `lists: true` where the app can do this. It touches no file. Like an import, a list needs the
  released, signed app: what the person allows binds to that signature.
- Neither command needs a grant. Heinzel's own dialog still comes before anything is imported.

Looking is what makes macOS ask or tell the person, so only an act of the person looks: opening the import dialog, once
per opening, its "Try again", and the two commands in the terminal. Settings asks `hz ui browser cookie status` on load,
which only asks whether the app is there. A refresh, a reconnect or a failure never repeats a look.

hz reads Chrome's folder itself only when no app that lists is connected: an app from before this, or none. That works up
to macOS 26 and wherever macOS lets it. If macOS refuses, hz says to open the app, or to update it. After the app was
kept out hz does not try on its own: that would go around the person's answer. An older hz ignores `lists` and goes on
reading the folder itself.

**Consent** is the Mac app's own alert (`NSAlert`), in front, Cancel as the default, closed unanswered after the
asked seconds, no new question for 10 seconds after a Cancel. It lists every site with its count and kind, the
profile, and the sentence "Heinzels and other agents that use the built-in browser can then act as you on these
sites." Only the click on Import or Remove issues a grant: 32 random bytes, bound to the purpose, the Chrome profile
and the sites the alert listed, five minutes at most, one live grant. An import grant ends the moment its token is
named, whatever else the request says: one grant, one import, one Keychain read, no replay, no other profile. A
removal grant covers the batches of one removal until `cookies_end`, and never opens an import.

**Sites** are registrable domains by the same Public Suffix List file, which the app carries in its bundle and reads
with the same rules as hz (compared on every rule of the list in the tests). The alert is not shown for a name that
is no registrable domain, and a cookie belongs to a site only if its host's registrable domain is that site, so a
grant for `amazonaws.com` never covers `bucket.s3.amazonaws.com`, and `co.uk` or `github.io` is nobody's site, also
when what talks to the app is not hz.

**Reading and decrypting** happen in the app: a private copy of the profile's `Cookies` file (0700 folder, read-only,
deleted afterwards; a link refused, as the file and as its folder), `SecItemCopyMatching` for `Chrome Safe Storage`, PBKDF2-HMAC-SHA1 and
AES-128-CBC through CommonCrypto, the SHA-256 of the host checked on every value, and a value Chrome did not encrypt left out. Cookie files older than version 24
(Chrome before 130) are refused: without that hash only "it is text" would tell a wrong key. macOS's prompt names
Heinzel, and "Always Allow" binds to the app's designated requirement (bundle identifier and team). So only a build
that is Developer ID signed by Heinzel's own team, with hardened runtime and none of `get-task-allow`, `disable-library-validation`,
`allow-dyld-environment-variables` and the like ever shows the alert for an import or asks the Keychain; a Debug or
ad-hoc build refuses, because macOS would bind such a build to its code hash only and a debugger could attach.

**Writing and the undo.** The app writes into the built-in browser's website store
(`WKWebsiteDataStore(forIdentifier:)`, ADR 0140) and nowhere else, then answers counts and the ledger (url, name,
domain, path). hz checks the answer strictly (any other field, a cookie outside the asked sites, counts that do not
match: refused whole). Five rules keep every written cookie undoable:

1. The app writes a cookie only if hz's ledger can name it: host in `[a-z0-9.-]`, inside the site, a path that
   starts with `/` and is at most 1024 long, name and value at most 4096. Others count as skipped.
2. An import stays only when hz acknowledges it. The process that keeps the ledger sends `cookies_ack {grant}`
   after the ledger file is written. The app takes the import out again when its answer could not be sent, when
   `cookies_end` comes without that acknowledgement (hz refused the answer or stopped waiting), when none comes
   within 15 seconds (the terminal command was ended), and at its next start if it ended in between: the names of
   what an import writes are in a private file (0600, names and places, never a value) from before the first
   cookie is written until the acknowledgement. Without that file nothing is imported. A lock beside it
   keeps a second copy of the app from taking a running import for a left-over, or from importing meanwhile.
3. Taking an import back gives the browser back as it was: what the import brought goes, and a cookie it replaced is put
   back, so a person who was signed in there stays so. Where the site has given a newer one since, that one stays. Such a
   cookie is not in the file, so a start after a crash leaves it alone; if the app ended while it wrote, Chrome's sign-in
   stays there in place of the person's own.
4. hz waits 60 seconds for an answer. An import whose Keychain question took more than 45 seconds writes nothing,
   and one still writing after 50 seconds stops and takes back what it wrote.
5. hz believes nothing of a refused answer and does not acknowledge it, but keeps the entries of it that name a
   cookie of an asked site, so the person can remove them if the app could not.

**Two browsers.** The Mac app and the desktop app each have a built-in browser, and each has a list of its own:
`ui/browser-cookies-app.json` for what the Mac app imported, `ui/browser-cookies.json` for what an older hz handed to the
desktop app, which only gets shorter. A site is shown once and removed wherever it is; if an app that holds it is not
open, hz names it and removes nothing yet. An older hz never sees the new list.

### Consequences

- Good, because whoever holds the bridge or the relay learns site names and counts, and receives no value and no key.
- Bad, because on macOS 27 those names and counts are something a program can no longer read by itself. Once the person
  has allowed Heinzel, a program of the same user can get them through the relay or by running hz, without a question of
  macOS to that program. It gets no cookie name and no value. Before the person allows Heinzel it gets nothing.
- Bad, because on macOS 27 the first import takes a detour: macOS blocks the first look, and the person has to allow
  Heinzel in System Settings and try again. The app can't do that for them.
- Good, because the Keychain grant binds to the signed app; a fake taker gets a grant it made itself and nothing to
  open with it.
- Bad, because hz cannot change Chrome's Keychain item. If the person ever chose "Always Allow" for Python there, any
  script that interpreter runs can still ask macOS itself, with or without hz's code. **The person must remove
  Python from the item**: Keychain Access, login, "Chrome Safe Storage", Access Control. The app's dialog, the terminal,
  Settings > Browser and the release notes say so.
- Bad, because an import now needs the Mac app, and its sign-ins are in that app's browser, which agents do not drive
  yet (ADR 0162's engine in Swift is a later step); the desktop app's browser gets no new ones.
- Bad, because a program of the same user can still take the bridge and show nothing: it then makes its own consent
  and gets site names. It can also read Chrome's cookie file where macOS lets it (up to macOS 26), and ask macOS
  for the key on its own behalf, behind macOS's prompt naming that program.
- Bad, because the acknowledgement can be lost after the ledger is written: the app then takes the cookies out
  although hz lists them, and hz says the import was taken back. The list then names cookies that are gone; a
  Remove clears it.
- Bad, because a removal still trusts the taker's word: hz drops a site from the ledger when `cookies_remove`
  answered, without counting what was removed (the answer has a number, not names, and a cookie the site let
  expire must still leave the list).
- Neutral, because the decrypted values live as Swift strings until the import ends; the key and the app's copy of
  the password are zeroed, other copies inside Foundation cannot be.

### Confirmation

- `tests/integration/apple_chrome_cookie_import_test.py` compiles the app's sources and runs them on synthetic Chrome
  folders with a made-up password: decryption and attributes, names only in the answer, hz's check taking the
  answer; a private-suffix host, a host with `_`, a long and a relative path not written; every misuse of a grant
  (another book, token, site, profile, purpose, a second use, too late) with no Keychain question; the taker with a
  fake dialog, Keychain, browser and clock (tab commands, another agent, `cookies_set`, a consent for a public
  suffix, an unreleased build, the replay, the slow Keychain and the slow write, the Cancel pause, removal
  batches; an import kept on its acknowledgement and undone on a lost answer, an end without acknowledgement, no
  acknowledgement in time and at the next start); the lists: what the app answers is what hz takes and equals hz's own
  read, no name or value in it, a folder or file with mode 000 told as `blocked` and a missing one as `missing`, a read
  that macOS holds told as `waiting` while the probe still answers, no second read at once; the cookie the browser's store gets (HttpOnly, Secure, SameSite,
  host-only for `__Host-`, session); the old cookie file; and the same site for every host as hz on every rule.
- `tests/unit/modules/ui_browser_cookie_test.py`: names only in every frame, answer, log and list; the acknowledgement
  after the list is written and none for a refused answer; refused answers and the undo they keep; the desktop app never
  asked to import, also over the relay; what an older hz imported removed by the app that holds it; and the gate that
  nothing under `src/heinzel` asks for Chrome's key, opens a value or knows `cookies_set`.
- `tests/unit/modules/ui_browser_cookie_list_test.py`: hz's checks of a list, the sentence for every state, both mixes of
  versions, and `status` looking at nothing. `tests/unit/gates/consent_test.py`: no list for the desktop app.
  `web/src/layout/ChromeCookies.test.tsx` and `tests/e2e/chrome_cookie_import_test.py`: opening Settings asks the probe
  alone, the reason stands on the page, and "Try again" reads again.
- `tests/unit/heads/web_browser_bridge_test.py`: the two apps side by side, whoever comes first; an agent's tab never at
  the Mac app; both tokens over a restart. `desktop/test/cookie-import.test.js`: the desktop app refuses an import and
  every value. `tests/integration/ui_attach_test.py` and `apple_local_service_test.py`: each app's option and slot, and an
  hz that does not know the option.
- Each release: `apple/scripts/verify-macos-developer-id.py` checks the signature, the team, the hardened runtime and that
  no entitlement lets other code in, before the notary and again on the app taken out of the archive; `package-macos` then
  has Apple's ticket and Gatekeeper's verdict checked.
- Not confirmed by a test: the alert, macOS's question for the key, macOS's block of Chrome's data with the way back
  through System Settings, and the WebKit cookie store in the running app.
  [Check the Chrome import by hand](../CHROME_IMPORT_CHECK.md) lists what to click and what must be seen, on another Mac
  with a throwaway Chrome profile and a made-up cookie. A candidate that changes the import does not ship before that.

## More Information

The app lists profiles and sites since the version after 0.9.99rc70; until then hz read them from Chrome's folder.

Before 0.9.99 this was built behind the flag `app_cookie_import`, which a setting may still name and which does nothing.
