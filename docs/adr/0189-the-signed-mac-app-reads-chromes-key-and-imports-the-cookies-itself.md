---
status: proposed
date: 2026-12-20
implementation: partial
decision-makers: owner (product: the Mac app only), security review (shape)
amends: 0173
amends-0173: with the flag `app_cookie_import` the signed Mac app reads Chrome's key, decrypts and writes; hz names sites and keeps names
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
- Nothing changes until the person switches it on; a folder hz is started in can switch nothing.

## Considered Options

- **The signed Mac app reads, decrypts and writes; hz orchestrates and keeps names** (chosen)
- **Authenticate the bridge taker by its code signature and keep decrypting in Python**: closes the fake taker, but
  the Keychain grant still covers the interpreter.
- **A signed helper tool that prints the key to hz**: the grant binds to the helper, but any program can run the
  helper, so it is the interpreter again.
- **The Electron desktop decrypts**: a second copy of the crypto in a second app; the owner chose the Mac app only.

## Decision Outcome

Chosen option: **the signed Mac app reads, decrypts and writes**, behind the flag `app_cookie_import`
([ADR 0115](0115-merge-unfinished-work-dark-behind-named-feature-flags.md)). Off, ADR 0173 holds unchanged.
On, this replaces its sections "Reading and decrypting" and "Where values go" and the desktop's part of "Who
decides".

**The flag** is read from the person's own files only, afresh on every use; a project's `hz.toml` can neither switch
the app's import on nor switch hz's own Keychain read back on. Unreadable files count as off.

**hz (Core)** checks the person, lists profiles and sites from hosts alone, asks for consent
(`cookies_consent`), then sends `cookies_import {grant, profile, sites}` with at most 25 sites and keeps the ledger.
It refuses `cookies_set` outright. `chrome_password` and `derive_key` refuse before the Security framework is
loaded, and the cookie service loads neither `_keychain` nor `_crypto`. Before any dialog it asks the taker whether
it imports by itself (`cookies_probe` answers `{imports: true}`); a desktop that does not (the Electron app) is told
"Sign-ins from Chrome are imported by the Heinzel Mac app", and the web app shows no import there. Removal is
unchanged and works in both desktops.

**The Mac app is the bridge taker for these commands alone.** It hands `hz ui attach` a bridge token of its own on
stdin with the option `--cookie-bridge-token-stdin`; hz registers that token only while the flag is on, so without
the flag the Electron desktop keeps the bridge and agents keep their browser. An hz from before this option refuses
it as unknown (a usage error); the app then attaches without it and never takes the bridge there. The option is a
switch, no authentication: any program of the same user can register a token with the desktop's option, as before.
`HZ_CALLER`, the label the desktop apps may set on their own commands, is no longer refused when an attach has to
install the service. Connected, the app answers `cookies_probe`, `cookies_consent`, `cookies_import`, `cookies_ack`,
`cookies_remove` and `cookies_end` for the agent `person:cookie-import`, and refuses every tab command and
`cookies_set`. Consequence: while the Mac app holds the bridge, agents have no
built-in browser (the app does not drive tabs for them), and an Electron desktop started later is refused the
bridge, as ADR 0162's `BridgeSlot` refuses any second holder.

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
deleted afterwards, a symlink refused), `SecItemCopyMatching` for `Chrome Safe Storage`, PBKDF2-HMAC-SHA1 and
AES-128-CBC through CommonCrypto, the SHA-256 of the host checked on every value. Cookie files older than version 24
(Chrome before 130) are refused: without that hash only "it is text" would tell a wrong key. macOS's prompt names
Heinzel, and "Always Allow" binds to the app's designated requirement (bundle identifier and team). So only a build
that is Developer ID signed, with hardened runtime and none of `get-task-allow`, `disable-library-validation`,
`allow-dyld-environment-variables` and the like ever shows the alert for an import or asks the Keychain; a Debug or
ad-hoc build refuses, because macOS would bind such a build to its code hash only and a debugger could attach.

**Writing and the undo.** The app writes into the built-in browser's website store
(`WKWebsiteDataStore(forIdentifier:)`, ADR 0140) and nowhere else, then answers counts and the ledger (url, name,
domain, path). hz checks the answer strictly (any other field, a cookie outside the asked sites, counts that do not
match: refused whole). Three rules keep every written cookie undoable:

1. The app writes a cookie only if hz's ledger can name it: host in `[a-z0-9.-]`, inside the site, a path that
   starts with `/` and is at most 1024 long, name and value at most 4096. Others count as skipped.
2. An import stays only when hz acknowledges it. The process that keeps the ledger sends `cookies_ack {grant}`
   after the ledger file is written. The app takes the import out again when its answer could not be sent, when
   `cookies_end` comes without that acknowledgement (hz refused the answer or stopped waiting), when none comes
   within 15 seconds (the terminal command was ended), and at its next start if it ended in between: the names of
   what an import writes are in a private file (0600, names and places, never a value) from before the first
   cookie is written until the acknowledgement.
3. hz waits 60 seconds for an answer. An import whose Keychain question took more than 45 seconds writes nothing,
   and one still writing after 50 seconds stops and takes back what it wrote.
4. hz believes nothing of a refused answer and does not acknowledge it, but keeps the entries of it that name a
   cookie of an asked site, so the person can remove them if the app could not.

**Two browsers.** The Mac app and the Electron desktop each have a built-in browser. A ledger site the Mac app wrote
says so (`taker: mac-app`; a site without it is the desktop's, as every older ledger, and a ledger without the Mac
app's imports is the file older versions read). A site whose cookies sit in the other app's browser is neither
removed nor imported again through this one; hz names the app to open. With the flag off an import is exactly the
old one and does not look at this.

### Consequences

- Good, because whoever holds the bridge or the relay learns site names and counts, which Chrome's cookie file shows
  anyway, and receives no value and no key.
- Good, because the Keychain grant binds to the signed app; a fake taker gets a grant it made itself and nothing to
  open with it.
- Bad, because hz cannot change Chrome's Keychain item. If the person ever chose "Always Allow" for Python there, any
  script that interpreter runs can still ask macOS itself, with or without hz's code. **The person must remove
  Python from the item**: Keychain Access, login, "Chrome Safe Storage", Access Control. The switch-on step says so;
  deleting `_keychain.py` and `_crypto.py` when the flag ships removes hz's own path, not that grant.
- Bad, because with the flag on agents lose the built-in browser while the Mac app holds the bridge, and the
  Electron desktop cannot import. The Mac app driving tabs for agents is a later step (ADR 0162's engine in Swift).
- Bad, because a program of the same user can still take the bridge and show nothing: it then makes its own consent
  and gets site names. It can also still read Chrome's cookie file and ask macOS for the key on its own behalf,
  behind macOS's prompt naming that program.
- Bad, because the acknowledgement can be lost after the ledger is written: the app then takes the cookies out
  although hz lists them, and hz says the import was taken back. The list then names cookies that are gone; a
  Remove clears it.
- Bad, because a removal still trusts the taker's word: hz drops a site from the ledger when `cookies_remove`
  answered, without counting what was removed (the answer has a number, not names, and a cookie the site let
  expire must still leave the list).
- Bad, because a person who switches the flag off again and imports a site into the desktop's browser that the Mac
  app also holds gets one ledger site for both; it is then removed through the desktop only.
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
  acknowledgement in time and at the next start); the cookie the browser's store gets (HttpOnly, Secure, SameSite,
  host-only for `__Host-`, session); the old cookie file; and the same site for every host as hz on every rule.
- `tests/unit/modules/ui_browser_cookie_app_test.py`: no Keychain, no cipher and no value in any frame with the flag
  on; the acknowledgement after the ledger is written and none for a refused answer; refused answers and the undo
  they keep; sites in the other app's browser; the Electron desktop told before any dialog; `chrome_password` and
  `derive_key` refusing before the Security framework loads; the flag read from the person's own files; and the
  gate that only `_keychain.py` and `_crypto.py` name Chrome's Keychain item under `src/heinzel`.
- `tests/integration/apple_local_service_test.py`: the app's attach with the bridge option against an hz that
  knows it and one that does not (the plain attach follows, nothing is served).
- `tests/integration/ui_attach_test.py`: the Mac app's bridge token registered only with the flag, the desktop's
  token whatever the flag says, and the usage error an older hz answers. `tests/integration/ui_service_test.py`:
  `HZ_CALLER` does not keep the service from being installed.
- Not confirmed by a test: the alert, the WebKit cookie store and the bridge socket in the running app, and that
  the shipped app is signed as required. Before the flag goes on: one manual run on a Mac with a throwaway Chrome
  profile (the prompt names Heinzel, "Always Allow" survives an app update, Deny reads nothing, Remove signs out),
  and a release check of the signature (`codesign -d --entitlements -`, `codesign -d -r-`).

## More Information

When the flag ships: delete `_keychain.py`, `_crypto.py`, `cookies_set` and the flag, empty the gate's set, and
tell the person to remove Python from the Keychain item in the release notes and in Settings > Browser.
