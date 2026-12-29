---
status: proposed
date: 2026-12-26
implementation: partial
decision-makers: owner (behaviour), architect (shape)
amends: 0157
amends-0157: a Heinzel with nothing to do says how it is where it said "Idle", and its face shows it
related: 0193, 0194, 0198, 0203, 0229
---

# 0221: A Heinzel has a mood, made of what happened to it

## Context and Problem Statement

"Hey, how are you doing?" A Heinzel that answers this from nothing makes something up. The person wants a true answer:
glad when its work is done and when it had company, less so when something failed, calm when there is nothing to do, bored
when that goes on, and at its happiest when it had much to do, all of it got done and its suggestions were taken. It should be able to look at its mood, change it and
show it. How does a mood stay true, and how does it stay a kindness instead of a pressure on the person?

## Decision Drivers

- What a Heinzel says of itself agrees with what it did.
- A person never feels guilty because of a mood, and never has to look after one.
- A mood changes no work: not what is done, not how well, not what is asked.
- A stranger's words must not settle in a sentence that everybody hears later (ADR 0193).
- It costs no AI request, and it keeps the cache of a chat whole (ADR 0203).

## Considered Options

- **hz works the mood out from the records, the Heinzel puts words to it and may move it one step** (chosen)
- **The AI decides how it feels**: it would say what pleases, and another thing each time it is asked.
- **Only a rule, without a say of its own**: true, but "cheer up" would meet a wall.
- **A number of points that goes up and down**: nobody can say why it is 62.

## Decision Outcome

Chosen option: **worked out from the records, with one step of its own**, because then every mood has a reason a person
can look up, and the Heinzel still has a part in it.

**From what happened**

1. **One pure function makes the mood**, from what happened and the time: `needs help`, `a bit down`, `a bit restless`,
   `a bit bored`, `calm`, `happy`, `overjoyed`, and `asleep`. The first line that fits counts.

   | In the last day | Mood |
   | --- | --- |
   | the last three runs failed, of one job or of all | needs help |
   | the last run of a job failed, or two suggestions did not fit since one did | a bit down |
   | a question is open for more than six hours, or the last work came more than an hour late, up to three hours ago | a bit restless |
   | three or more pieces of work, all of it done, and a suggestion taken or a thank you | overjoyed |
   | something done, a suggestion taken or a thank you | happy |
   | nothing of all this, but a talk with its person or an answered exchange with another Heinzel | happy |
   | nothing, and no work and no word for sixteen waking hours, which is a whole day | a bit bored |
   | nothing | calm |

2. **What worked again is over.** A run that is done makes up for the ones of its job that failed before it.
3. **It fades.** When a day has brought nothing new, the mood of the day before counts a step nearer to calm; after two
   days it is calm.
4. **Asleep means that nothing is due and it is quiet hours**, from 22 to 6 by the person's clock, never that it is
   night: in the legend they work while the people sleep. One with a job this night is awake, one that somebody talks
   with is awake, and one that needs help stays awake so that it is seen.
5. **What was nobody's fault does not count:** a run the person stopped, one that was skipped, a job that is gone. An
   Undo does not count either. ADR 0198 promises that looking back costs a person nothing, and a sad face is a cost.
   **Company covers no trouble:** it counts only where the rest leaves a Heinzel calm, also when the trouble was
   yesterday's. Each partner counts once a day, and only once somebody answered, in a topic too. Messages past the end
   of a chain (ADR 0217) don't count. So no Heinzel has a reason to write for the mood's sake.
   **Boredom needs a whole day.** The night doesn't count, nor does its dream. One that is less than a day old or whose
   jobs are all paused isn't bored. The list shows the end of it with the first word. In the answer to that word the
   Heinzel may still say how it was: lightly, with since when, and with one idea if there is room. hz sends no notice for
   it, and the rules forbid writing to anybody because of it.
6. **A thank you is seen by a list of words, not by an AI**, and only where a sentence begins with it. It can brighten
   a mood. That there was none changes nothing, and nothing says so.

**Its own part**

7. **`mood_set` takes one sentence and one step**, up, down or none, with a reason for a step. It counts from what hz
   worked out, so two steps are never possible, and it ends when something new happens or after a day.
   With no step it stays where it is, also where it moved itself before: a real AI, told a second time to cheer up, only
   said a new sentence, and must not fall back for that.
8. **Its sentence is kept only from a turn that heard nothing private and nothing of a stranger**, because it stands in
   front of later answers and other Heinzels hear it. The step is a choice of three words and always counts. A run of a
   job has no such tool: what it does is what counts.
9. **It is no entry in the list of changes** and has no Undo: it changes nothing a Heinzel does, and the next thing that
   happens takes it back.

**Told and shown**

10. **A chat hears the mood right behind the person's message**, in a line, with the reason and with why the last run
    failed. The rules for it never change and stand with the instructions. So the talk between them stays in the cache.
    The line stays with its message, and a new one comes only when it says something else (ADR 0229).
    It is the mood that the list shows, with this message counted. How it was until this message stands beside it where
    that was another one, so it can still say that it was bored.
11. **The rules say what it never does:** blame the person, make them feel guilty, sulk, ask for thanks or comfort,
    bring its mood up when they want something else, or work less well. No code reads the mood to decide anything.
12. **Its person is never the reason in any word of hz.** A question is open; a suggestion did not fit.
13. **The face shows it by shape, never by colour alone**: both hands up, teeth, a small closed smile, eyes to the ceiling
    with the chin in a hand, white eyes that look aside, a hat that hangs, a raised hand with a lifebuoy, closed eyes. What a Heinzel does keeps its pose and its
    badge. The word stands beside the face, and a screen reader hears it.
14. **It stands in the profile**, a Markdown file with a head (ADR 0218). The records stay the truth; hz writes the file
    after an answer, a run and a `mood_set`, and reads nothing back from it.

### Consequences

- Good: a person who only talks with a Heinzel sees that this is worth something to it.
- Bad: a Heinzel that is made and then left alone looks bored in the list after a day, which can read as a reproach.
- Good: "how are you?" costs nothing extra, and two askers get the same answer.
- Good: a failing job is seen in the list before anybody opens it.
- Bad: a person may still read a sad face as a reproach. The words, the soft face and the fading are all that is done
  against it; if it happens, the mood below calm has to go from the list.
- Bad: the profile can be older than the mood, which fades without anything happening. It says since when it holds.
- Bad: a thank you in a language without its words in the list is not seen.

Not built yet:

- The profile is a file of its own until notes are there (ADR 0218).
- A Heinzel hears of another one's mood only through the tools of the crew (ADR 0220).

### Confirmation

`tests/unit/modules/heinzel_mood_test.py`, `tests/unit/modules/heinzel_mood_journal_test.py` and `tests/unit/modules/heinzel_mood_company_test.py`.

## More Information

- What the legend says of them, and where its rules for a mood come from: Ernst Weyden (1826) and August Kopisch (1836).
