---
status: proposed
date: 2026-12-26
implementation: partial
decision-makers: owner (behaviour), builder (shape)
related: 0057, 0115, 0193, 0226, 0228, 0230
---

# 0235: A small model on this Mac names and sorts

## Context and Problem Statement

A long talk needs headings, a note needs a tag, a dream needs a first sorting. These are thousands of small questions about
a person's own texts. Asking a big model costs money and sends the texts away; rules alone are coarse. Who answers them?

## Decision Drivers

- No text leaves the Mac, and nothing is downloaded without the person's press.
- It works everywhere, better on a Mac that has a model.
- It never makes a person wait, and a wrong answer does no harm.
- hz itself stays small.

## Considered Options

- **Two models side by side, rules below them** (chosen): Apple's, which comes with macOS, and a small open one that a
  plugin downloads.
- **Only what macOS brings**: free of any download, but missing on Macs where Apple Intelligence isn't ready, and Apple
  changes it with macOS.
- **An open model inside hz**: more than two gigabytes for everybody.
- **The language framework of macOS**: there on every Mac, but in the test no better than the rules.
- **The Heinzel's own AI**: costs money for each heading and sends every section away.

## Decision Outcome

1. **Six questions, each with a form**: a heading of at most five words, up to three topics, same subject or not, the
   mood, which tag fits, a short version. hz has the words of the question and checks every answer against its form; the
   answer says who gave it: `open`, `apple` or `rule`. Both models get the same questions.
2. **Rules are the ground.** Without a model, switched off, refused, busy or too slow: the rule answers, silently. Doctor and
   Settings say in one sentence why, and how to switch Apple's model on.
3. **The better one that is there answers.** In the test that is the open model; before it is downloaded, Apple's. A person
   can fix one (`[ai] model_on_this_mac`), and a Heinzel can name one for a helper.
4. **Apple's model** is asked by a small program of hz's own, `heinzel-mind`, because Python can't. It is built and shipped
   like the one for speech (ADR 0230), but is a second one: that lives for a recording, this one for a minute after the last
   question. It runs in a sandbox without a network, without a file to write, and can start or open nothing. Apple's
   framework also has a model on Apple's servers; the program doesn't name it, and a test keeps it so.
5. **The open model** is a capability, `local-model`, that a plugin provides: Ministral 3 3B, run by llama.cpp. Both are
   downloaded from their makers' own pages in a version that is pinned by size and SHA-256. The model's format holds numbers
   and words, no code. The program listens on a socket in a folder only this user can enter. Its sandbox gives it
   no network, no other socket of this Mac, no look-up of a name, no other program and none of the person's files but the
   model. It writes nothing down, and ends after a minute without a question, or with hz. Another maker's plugin may
   provide `local-model` too; then hz names the plugin and does not say that nothing leaves the Mac.
6. **One press downloads it**, in Settings or with `hz ai get-model`; installing the plugin downloads nothing. It goes on by
   itself after a broken connection, sleep and a restart. It looks at the free space first, and waits on a phone's
   connection unless the person says yes. A file with another checksum is thrown away and never used. `Remove` gives the
   space back. Another Mac of the person asks for itself.
7. **An answer is a guess.** It gives no right, starts nothing and is never the person's word. The text goes in as marked
   material; an order in it gets a heading like any other text. What comes out of a stranger's text is a stranger's text.
8. **In the background, one at a time**, twenty seconds at most. After "busy" the model has a minute's rest.
9. **Kept in memory only**, under a digest. What must stay is stored by whoever asked, beside the thing it is about, and
   goes with it.
10. **A Heinzel may hand it work** (ADR 0228): text in, a text or a typed answer out, no tools. Several at once on mains
    power, one on battery or on a busy Mac. An answer that is empty or out of form goes to the bigger model.

It is on by default: `[ai] on_this_mac`, in Settings under AI.

### Consequences

- Good: free and private, and in German as well.
- Bad: 2.2 GB on the disk, and about as much memory while it works; both only for who wants it.
- Bad: a small model gets things wrong. In the test it named a cancelled party an announced one.
- Bad: Apple's model itself is not tried yet: no Mac at hand had it ready. The card says so until it has answered once
  inside its sandbox.
- Bad: Apple's model changes with macOS, so headings may change with an update; those already stored stay.
- Bad: on Linux and on Macs with an Intel chip there are rules only.

### Confirmation

Forty made-up sections in German and English, by three open models and the rules side by side, headings judged blind. Tests
hold the sandbox, the missing network, the frame around a text and the download against a page that breaks off, is slow or
sends wrong bytes. Apple's model could not be measured: the Mac of the test had not got it ready.
