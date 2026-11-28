---
status: accepted
date: 2026-11-28
implementation: partial
decision-makers: owner (need, 0.9.59), architect (shape)
related: 0045, 0117, 0140, 0162
---

# 0173: The person imports Chrome sign-ins into the built-in browser, one chosen site at a time

## Context and Problem Statement

The built-in browser of the desktop app keeps its own website partition (`persist:hz-browser`, ADR 0140), so a
person starts signed out everywhere and signs in again site by site. The owner asked for an import of Chrome's
cookies in 0.9.59. Cookies are sign-ins: whoever holds them is the person on that site. Chrome encrypts them with a
key in the person's Keychain. Agents use the built-in browser (ADR 0162), so whatever lands in it is used by
Heinzels and outside agents too. Who may start an import, what does the person agree to, how is the key read, and
where may a value go?

## Decision Drivers

- Only the person starts an import or an undo; no agent, Heinzel, token, paired device, plugin or the daemon can.
- The person agrees per site, after seeing every site, and sees the key being read in macOS's own dialog.
- A value goes from Chrome's file into the built-in browser's own store and nowhere else: never a log, an answer,
  chat, MCP, a plugin, telemetry or a file of hz.
- The key is asked for every import and kept by nobody.
- Every imported site can be taken out again on its own.
- No new dependency.

## Considered Options

- **hz reads and decrypts, the desktop writes; person-only operations on the CLI and web heads** (chosen)
- **Everything in the desktop's main process** (the first proposal, PR #928): values never enter hz, but the
  terminal could not start it, the key came from the `security` tool rather than the Keychain API, and the native
  Swift app needed a second copy of the crypto.
- **Chrome's own export**: Chrome exports passwords, bookmarks and history, not site sessions; there is no
  supported cookie export.
- **Sign in again per site** (status quo): safest, and what the owner wants to save the person.
- **An agent tool to import**: refused: a session is the person's to hand over, never an agent's to take.

## Decision Outcome

Chosen option: **hz reads and decrypts, the desktop writes, person-only operations**, because it gives the person
both the Settings action and the terminal, reads the key through the system's Keychain API with macOS's own prompt,
and keeps values between Chrome's file and the browser's store.

### Who may

`hz ui browser cookies` (`profiles`, `preview`, `import`, `imported`, `remove`) is on the `cli` and `web` heads only,
never MCP, so no agent sees it as a tool and no chat tool policy offers it. Every call checks, in the service, that
the head named the person as caller (`Caller.kind == "person"`) and that the authentication is `cli` or
`web-session`; a Heinzel's turn, `mcp-stdio`, a token (`api-bearer`, even the owner's), a paired device or the widget
(`web-device`), the daemon and a call with no caller (a plugin calling the service) are refused before Chrome's
files are touched. On the terminal an import also needs a terminal and a yes to a question that lists the sites
(default no); without a terminal nothing is imported. The writes are `agents="never"`.

### What the person agrees to

1. The dry run (`preview`, the dialog's list) reads only hosts and attributes from a private copy of the profile's
   `Cookies` database and lists registrable domains with their counts; expired and partitioned cookies are counted
   as skipped. No Keychain access.
2. Nothing starts ticked. Email, bank or payments and sign-in providers carry a badge and stay out of "Select all
   but sensitive"; the person ticks them one by one.
3. Import names the ticked sites. Sites not in the profile or not named as the dry run names them are refused
   before the Keychain is asked. Without a connected desktop app it is refused before the Keychain too.
4. macOS asks whether hz may read "Chrome Safe Storage"; Deny ends the import with nothing read.

### Reading and decrypting (macOS)

`SecItemCopyMatching` (Security framework, through ctypes) asks for the generic password `Chrome Safe Storage`,
account `Chrome`. hz is not on the item's access list, so macOS shows its prompt. The password is a `bytearray`;
the key is PBKDF2-HMAC-SHA1 (`saltysalt`, 1003 rounds, 16 bytes); values (`v10`/`v11`) are AES-128-CBC with an IV of
16 spaces, decrypted by CommonCrypto's `CCCrypt`. From database version 24 a plain text starts with SHA-256 of the
cookie's host, which must match its row, so a value moved to another host does not decrypt. Password and key are
overwritten after the read; copies Python made inside `hashlib` cannot be wiped and are dropped. Nothing caches the
key: every import asks macOS again.

### Other systems

They refuse, saying why: on **Windows** Chrome 127 and later binds its key to Chrome itself (app-bound encryption):
there is no supported route for another app. On **Linux** the key is in the desktop keyring (Secret Service,
`Chrome Safe Storage`); that route exists but is not built or tested, so it refuses. Every other system refuses.

### Where values go

Decrypted cookies exist in the hz process from decryption to the hand-over and are not returned, logged or kept.
The process that holds the desktop's bridge (the web server, ADR 0162) sends them as `cookies_set` frames to the
desktop app with the agent `{id: "person:cookie-import", kind: "person"}`; a terminal's import passes the same
frames through the owner-only relay socket (ADR 0117, 0162), whose end only checks their shape and forwards them.
The desktop takes cookie commands for that agent only, and no tab command for it. It checks each cookie (exact keys,
an http(s) URL, `secure` matching the scheme, a domain covering the URL's host) and sets it with
`session.fromPartition("persist:hz-browser").cookies.set`, never the product's session. Attributes are Chrome's:
host-only stays host-only, a domain cookie keeps its leading dot, path, `Secure`, `HttpOnly`, SameSite (`-1`
unspecified, `0` none, `1` lax, `2` strict) and expiry; a session cookie stays one. Partitioned and expired cookies
are skipped. The desktop answers counts and the indexes it refused, never a value.

The ledger `ui/browser-cookies.json` (state folder, mode 0600, read without following links) keeps per site the
Chrome profile, the time and each cookie's URL, name, domain and path, never a value; it is what `remove` undoes.
The audit lines `browser.cookies.import` and `browser.cookies.remove` hold who (`cli`/`web-session`), the profile
and counts. Results hold sites and counts. No telemetry event exists for any of this.

### Undo

`remove` with sites, or `--every`, sends `cookies_remove` for the ledger's entries of those sites and drops them from
the ledger; Settings has a Remove per imported site. A cookie the site set again under the same name and path after
the import is removed too. Clear browsing data (ADR 0140) still removes everything.

### Consequences

- Good, because the person signs in to chosen sites once, from Settings or the terminal, and can take each back.
- Good, because no agent path reaches the import, and macOS shows the key being read.
- Bad, because the values pass through the hz process and, from a terminal, the relay socket; both are the
  person's own processes, trusted as ADR 0117 trusts them.
- Bad, because agents then use those sessions in their own tabs (ADR 0162): an imported sign-in is available to them.
  The dialog says that only ticked sites come in, and sensitive ones are never pre-selected.
- Bad, because "Always Allow" in macOS's prompt lets later imports run without it; the per-site choice and the
  person-only check still hold.
- Neutral, because sites are registrable domains from a built-in subset of the Public Suffix List; an unknown
  multi-label suffix falls back to the last two labels, which the dry run shows before anything is imported.
- Neutral, because the native Swift app's browser keeps no cookies (`.nonPersistent()`) and has no bridge: an
  import there says it needs the desktop app.

### Confirmation

- `tests/unit/modules/ui_browser_cookies_test.py`: a synthetic Chrome folder and a made-up password; decryption
  (v10, v11, version 23 and 24, host binding, wrong key), the macOS cipher on macOS, sites and categories, profile
  path checks, the dry run without the Keychain, attribute mapping, refusals for every non-person caller and on
  other systems, no exposure on MCP or chat tools, no value in any log, result or the ledger, the per-site undo, the
  terminal's hand-over through the relay, and the relay end's shape check.
- `desktop/test/cookie-import.test.js`: the desktop's checks, the website-partition store, and the separation of
  person and agent commands.
- `web/src/layout/ChromeCookies.test.tsx` and the mounted journey `tests/e2e/chrome_cookie_import_test.py`
  (`web/e2e/chrome-cookies.mjs`): Settings > Browser through dry run, ticks, Import and Remove against the web head,
  with the desktop's own bridge client.
- Not verified: a real Chrome profile and the real Keychain prompt (never read on the build machine), and the packaged
  desktop app. One manual import on the owner's Mac, then a site's undo, confirms them. An independent security
  review is required before release.

## More Information

- Owner (2026-11-28): the Chrome cookie import ships in 0.9.59, built on this design: user-initiated only, per-site
  consent after a dry run, the Keychain through the system API, other systems refuse, values only into the built-in
  browser's store, per-site undo.
- Chrome's documented export: <https://support.google.com/chrome/answer/10248834>
