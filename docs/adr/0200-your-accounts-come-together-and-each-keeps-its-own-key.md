---
status: proposed
date: 2026-12-25
implementation: partial
decision-makers: owner (need), builder (shape)
amends: 0136, 0161
amends-0136: a connector can have several accounts, and a person can hand it what its vendor's page does not ask for
amends-0161: several connectors serve mail at once, and ids without a link name their connector
related: 0026, 0028, 0030, 0055, 0193
---

# 0200: Your accounts come together, and each keeps its own key

## Context and Problem Statement

A morning brief shall cover "all my email and calendar, including the family calendar". A person has a private and a
family account at Google, and perhaps a mailbox at iCloud, Fastmail or a company's server. Until now a connector knew
one account (ADR 0136), and one connector served mail (ADR 0161). How do all of them come together, without one
account's key ever opening another's mail, and with every adapter that exists still working?

## Decision Drivers

- One list, and each thing in it says whose it is.
- One account that fails hides nothing of the others, and is named.
- An answer goes out from the account the mail came to.
- An adapter, a plugin or an hz of before keeps working unchanged.
- No tool, chat or agent ever sees a password.

## Considered Options

- **The connector joins its vendor's accounts, and the kernel joins connectors** (chosen)
- **Each account is a connector of its own**, such as `google-family`: bindings and settings would have to be made while
  hz runs, and every plugin would show up once for each account.
- **The capabilities take an account** (`messages(query, window, account)`): it changes every protocol, every adapter and
  every caller, for something only the adapter knows.
- **The mail module joins connectors itself**: contracts and plugins that read mail would each see one mailbox only.

## Decision Outcome

Chosen option: **the connector joins its vendor's accounts, and the kernel joins connectors**, because who holds the
keys then also decides which key is used, and no caller has to change.

**Several accounts of one connector**

1. A sign-in provider that has `SeveralAccounts` can list its accounts, give the sign-in of one by the person's name for
   it, and rename one. A name nobody has yet adds an account once its sign-in succeeded; signing it out removes it.
   A provider without it has one account, as before.
2. The connector's adapter reads all accounts at once. A mail says whose it is in `MailMessage.account`, an entry of the
   calendar by its calendar's name. Ids are unique across accounts, and the first account's stay as they were.
3. An account that can't be read is one of `Gathered.failures`, by its name and with a reason for people, or an error of
   its calendar. Only when none can be read does the call fail.
4. A change goes to the account that holds the thing, a new draft or event to the first.
   Removing or renaming an account first stops its sign-in that is still open, so nothing comes back afterwards.
5. A connector keeps each account's sign-in apart and never falls back to another one. What it stores where stands in
   its own documentation.
6. The card before a yes names every account that is read, and says which one is signed out while the others are read:
   the card for a job or for more access, and the question in the chat, where *For an hour* and *Always* are pressed.
   With one account the question says no more than before. A yes for an hour covers the accounts it was asked over; one
   added later ends it. One that was there and is let read during the hour ends it up to 30 seconds late, for so long hz
   keeps what a connector said of its sign-in.

**What a person hands over**

7. A provider that has `SignInForm` lists what it needs besides its vendor's page: an address and an app password where
   there is no page, or a key file. When all of it is optional, the vendor's page follows.
8. The values come from hz's own page on this computer in one private request, `system connector enter`. They are on no
   command line, in no address, log or answer, and not on MCP. hz passes them on once; the provider tries them and
   keeps them only when the vendor accepted them. A field marked secret never shows what is kept.

**Mail from several connectors**

9. `mail` may be bound to a list, such as `mail = ["google", "imap"]`. `messages` asks all and sorts by time. It stays
   the person's explicit choice (ADR 0055).
10. With several bound, hz writes the connector's name before each id it hands out, such as `imap:…`, and takes it off
   again on the way back. So a mail finds back to its mailbox after a restart too. With one bound, ids are untouched.
   A mail whose adapter names no account, for it reads only one, carries the connector's name. A name that accounts of
   two connectors share carries the connector too: `Family (Google)`. A connector that is chosen but not there, for its
   plugin is missing or did not load, is one of the failures, also when it is the first of the list.
11. A reply goes to the connector that holds the mail. A new draft goes to the first one that can write. One that only
    reads says so when it is asked to write, and a Heinzel hears it before an answer stands on a card.
12. `read_several` is an optional read: hz asks each connector for its own mails, and reads one after the other where a
    connector lacks it. The files of a mail (`attachment`, `attachments`) are optional too, and come from the connector
    that holds the mail.

### Consequences

- Good: Today, contracts and plugins read all mailboxes without a change.
- Good: another vendor gets several accounts by adding one small protocol.
- Bad: an id a program kept from before the second mail connector was switched on is refused, with a sentence on how to
  name it.
- Bad: the short sign of a mail is made from its id, so it changes with the second mail connector too. "One mail gets
  one answer" (ADR 0197) then no longer knows the answers from before that day, and a Heinzel may write a second one; it
  still waits for a press.
- Bad: a configuration with a list for `mail` can't be read by an older hz, as with documents (ADR 0161).
- Bad: which connector serves `mail` counts from hz's next start. So the first mailbox of a further connector is read
  after a restart, and the last one is asked for until then; the connector's page says so and has the button.
- Neutral: the public API gains `SeveralAccounts`, `SignInAccount`, `SignInForm` and `SignInField`.

### Confirmation

`tests/unit/modules/connector_sign_in_test.py` holds the sign-in rules, `tests/unit/kernel/multi_adapter_test.py` the
routing, `tests/integration/mail_test.py` that a mailbox that fails is named, and
`tests/unit/modules/heinzel_job_two_accounts_test.py` a brief over two accounts, from the run to Today. What the card
names is in `tests/unit/modules/heinzel_several_sources_test.py`, and what the question in the chat names, with the mail
of two connectors in both orders, in `tests/unit/modules/heinzel_two_connectors_test.py`. That one account's
token never serves another is tested in the plugin that keeps it.

## More Information

Calendar and tracker stay served by one connector (ADR 0161); a second calendar vendor needs the same step as mail.
