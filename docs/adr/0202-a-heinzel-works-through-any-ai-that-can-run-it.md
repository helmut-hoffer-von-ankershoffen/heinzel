---
status: proposed
date: 2026-12-25
implementation: partial
decision-makers: owner (behaviour), architect (shape)
amends: 0057, 0158, 0159
amends-0057: an option says whether Heinzels can work through it, who gets the texts and who pays
amends-0158: a Heinzel's own AI may be Claude Code beside another configured one
amends-0159: a plugin's models may say who pays, whose prices hold and how they are signed in, and take a typed key
amended-by: 0214
related: 0045, 0180, 0194
amended-by: 0212
---

# 0202: A Heinzel works through any AI that can run it

## Context and Problem Statement

An installation can reach an AI in several ways: with a key that is billed for each answer, on a plan the person pays
for already, through a company's own proxy, or in a way an installed plugin brings. A Heinzel ran only on Claude Code,
checked by name, or on a plugin's models ([ADR 0159](0159-plugins-bring-their-own-ai-models-through-pydantic-ai.md)).
A person who chose another way learned it from a failed message, and with a key nothing said or limited what a Heinzel
costs. Which ways may run a Heinzel, how does a person see the one in use, and what holds the bill of a key?

## Decision Drivers

- The person picks the way, sees it, and is told before the first message when it can't work.
- A plan is paid for already, a key costs money for each answer: hz never goes from one to the other by itself.
- Jobs work while nobody watches, so a limit has to hold without anybody looking.
- One engine keeps the tools, limits, approvals and records (ADR 0159), whichever way is chosen.

## Considered Options

- **Each way is an AI access option of its own, and says whether Heinzels can work through it** (chosen)
- **One option for each vendor that takes the plan or the key, whichever is there**: a lost sign-in would turn into a
  bill without a word.
- **A list of names in Core**: each new plugin would need a release of hz.

For the bill of a key:

- **hz writes a request down before it is sent, as the most it can cost** (chosen)
- **hz adds up what the answers say**: a request that times out says nothing, so a job that times out each time would
  never reach a limit.
- **Only the limits the provider offers**: they hold for the whole account, and no Heinzel could say why it stopped.

## Decision Outcome

Chosen option: **each way is an option of its own, and says whether Heinzels can work through it**, because then the
choice is the person's, and a failure stays a failure.

1. **What an option can do decides, not its name.** `AccessStatus.heinzels` is true for Claude Code and for every plugin
   with `ai-models`. Settings says so where it is false, and the Heinzel's page offers only the others. `chatgpt`,
   `pydantic-ai`, `gateway` and `codex` answer a question; nobody has shown yet that they hold a Heinzel's tools and
   limits.
2. **A Heinzel may have its own way** (ADR 0158), now also Claude Code beside another configured one, whatever agent
   runner is bound: the runner belongs to the configured option.
3. **hz says it before the first message.** An adapter may answer `sign_in()`: whether it is signed in, with which
   sign-in, and what is missing. When it is signed out, the chat, the jobs and the Heinzel's page show that sentence
   and the way to Settings, and a job waits as it does without an AI (ADR 0194). The answer is asked offline.
4. **A key is typed in Settings.** An adapter with `keep_key` and `forget_key` gets a password field. hz hands the key
   over at once; it is in no address, log line or answer.
5. **An adapter says who pays and whose list prices hold** (`billing`, `prices`). Each request then goes into the usage
   record with its dollars, its Heinzel and its job. On a plan they are what a key would have cost, never a bill.
6. **Every option names who gets the texts.** `goes_to` is a company, or the address of a proxy. Settings shows it
   before the press that chooses the option.
7. **No fallback.** A turn runs on the way that is chosen or fails with a sentence. Nothing in hz picks another way.
8. **A key has limits in dollars**, in the table below, and the person changes them where the key is typed; it is kept
   only when the limits in force, read again after saving, are the ones shown there. At a limit the Heinzel says which
   one it was, with a button to that setting. "Go on" is a press, and gives the next answer as much again. The day only
   keeps a job from starting by itself: a run that has begun is finished, and Try it now still works. A plan is no bill
   and counts nothing here, but for that day: it holds on a plan too (ADR 0203).
9. **A request is written down before it is sent, as the most it can cost**: all it is given to read, kept in the
   prompt cache, and all it may write. Its price takes that place when the answer comes. A request that times out,
   breaks off, or ends with hz itself keeps the most. One that reached nobody, or that the provider refused, costs
   nothing. When hz can't write it down, it doesn't send it.
10. **The sum of all Heinzels is a journal of its own**, one for each month, beside the owner's other journals. Two
    Heinzels at work at the same moment ask it one after the other, so together they pass a limit by one request at
    most. It counts what this computer asks for: a key that is used on two computers has the limit on each,
    and the dialog says so. What holds across them is the provider's own limit, such as that of a workspace.
11. **A model hz knows no price for is not asked on a key.** The page says so before the first message. A plugin that
    says neither who pays nor whose prices hold works as before: only the most tokens of a turn hold it, and Settings
    offers no limits in dollars for it.
12. **Two things are counted closer**, or one press on Stop could use up a month. A picture counts as 5,000 tokens, the
    most a model reads of one, and not by its bytes; nothing counts for more than fits into the model's context
    window. After a Stop by the person hz has closed the line itself, so what
    was written counts as what a model writes in that time.

| Limit in dollars | Usually | Setting |
| --- | --- | --- |
| All Heinzels together, a calendar month | $20 | `heinzel.all_month_max_usd` |
| One Heinzel, a calendar month, its chat and its jobs | $10 | `heinzel.session_max_usd` |
| One answer, also a job's | $1 | `heinzel.message_max_usd` |
| The jobs of one Heinzel, a day | $1 | `heinzel.jobs_day_max_usd` |

### Consequences

- Good: a new way needs a plugin and no change in Core, and people see in one place what works and what it costs.
- Good: the plugin contract only grows. A plugin that says nothing works as before.
- Good: whatever goes wrong with a request, the sum is too high rather than too low.
- Bad: after some requests that timed out a Heinzel may stop before the bill has reached the limit.
- Bad: a limit can be passed by one request, which may read a long conversation.
- Bad: the limits hold what Heinzels do. Test in Settings asks one short question, and a contract file run by hand or by
  the daemon keeps to `heinzel.max_usd` for each run; neither is in these sums.
- Bad: a yes to read private data says nothing yet about the company whose AI reads. That comes with the first plugin
  of another company.

### Confirmation

`heinzel_key_limit_test.py` holds a chat, a job's run, a month, a day and all Heinzels together to their limits, with
requests that time out, break off, are refused or can't be written down. `levels_profile_test.py` holds a Heinzel's own
Claude Code and the words before the first message, `ai_access_key_test.py` that a typed key appears in no answer and
no log, and `PluginKey.test.tsx` that it is kept at no other limits than its form shows.
