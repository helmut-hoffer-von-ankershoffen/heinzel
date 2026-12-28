---
status: proposed
date: 2026-12-25
implementation: partial
decision-makers: owner (behaviour), architect (shape)
amends: 0194
amends-0194: the press in the app is enough for data; a folder also needs the person themself, whom macOS asks
related: 0046, 0068, 0115, 0117, 0181, 0189, 0224
---

# 0199: A folder needs you yourself, so your Mac asks for your finger or password

## Context and Problem Statement

A Heinzel with a folder runs any command there with the person's rights (ADR 0224). Its yes is a press in the signed-in
app, and that press proves little: any program of the same account can ask the web service's private socket for a
sign-in link and press for the person. A Heinzel that reads nothing gives such a program nothing. A folder gives a Heinzel, or
another agent that only meant well, hands nobody agreed to. How does hz know that the person said yes, and how sure can
it be?

## Decision Drivers

- The person sees one sentence: what is allowed, and to whom. One touch, and it is done.
- The proof is made and checked where the asking program can't reach.
- Where nobody can be asked, nothing is allowed, and hz says so.
- hz promises what is true: an account is one wall, and there is none inside it.

## Considered Options

- **The process that writes the yes asks macOS itself** (chosen)
- **The Mac app asks and signs its answer with a key in the Secure Enclave**: the key can't be stolen, but hz must
  believe a public key that lies among hz's own files, so whoever can change those is no further away than with the
  chosen way. It takes a protocol, a registration and the running app, and a browser without the app has nothing.
- **A passkey in the page**: its window can't say what is allowed, only where one signs in, and an address like
  `127.0.0.1` can't have one.
- **The password typed into the app's page**: hz would hold it, any page could ask for it in the same way, and people
  would learn to give it.
- **An administrator's window** (`sudo`): not every person is one, and the answer would be far more than a yes.

## Decision Outcome

Chosen option: **the process that writes the yes asks macOS itself**, because then no proof travels: nothing can be
copied, repeated or made up on the way.

1. **A yes that holds a folder needs two things**: the press on the card in the signed-in app, which names the exact
   text by its digest, and the person themself. That is so for a Heinzel's own access and for a new Heinzel that brings
   a folder. Data, words and times need the press alone, as before. A no, and taking back, need nothing.
2. **On the press the web service asks macOS** (LocalAuthentication, the owner of the device): a finger, the Apple Watch
   or the login password. The window belongs to macOS. Its sentence comes from the stored question and not from the
   page: "let “Pip” work by itself, with your rights and internet, in the folder “~/blog”", or for a rehearsal "let “Pip”
   rehearse by itself in a copy of the folder “~/blog”". Whoever pressed, the Mac hz runs on asks: from the Mac app, from a browser, and from a phone while the person is at that Mac.
3. **It asks in a process of its own**, started for this one question, and takes only that process's word. macOS shows
   the name of the program that asks, so where the Mac app is installed and signed by this project hz starts the app's own
   program for it, which then opens nothing else; elsewhere hz's Python asks. The window goes after 60 seconds. One
   stands at a time, and after a no hz does not ask again for 30 seconds.
4. **Everything else is a no**: a locked Mac, a session without a screen, another system, a wrong finger. The card says
   which, and that nothing is allowed.
5. **The yes says how it was given.** The journal takes none to a folder without that, whatever part of hz writes it,
   and a folder found without it is not used.
6. **The first run under a yes, and the first with new words of the job or of what the Heinzel is there for, is told to
   the person** on all their devices, at once and also at night, by the process of that run and not by the one that took
   the yes: which Heinzel works in which folder at which job, and where to take that back. With notifications switched
   off, the report in the chat says it instead.
7. **In a chat, a Heinzel with a folder changes neither its jobs nor what it is there for**, also not when it is told to.
   These words are orders with the person's rights, so the person writes them on its page or at a terminal; the Heinzel
   says so and suggests them. It can still pause a job. A card that another Heinzel leaves counts with its press.
8. **On the phone app, Face ID will do the same** without the Mac: a key in the phone's Secure Enclave that only the face
   or the phone's code opens signs the digest of the question, and hz believes that key once the person has let that
   phone say yes, asked by their Mac in the way above. Until this is built, a phone's press is answered on the Mac.

**Who could fake it**

| Who | What stands in the way | What stays possible |
| --- | --- | --- |
| A command of a run in a folder | The fence (ADR 0224): no way to hz's app, socket and files | It can open a window like this one for itself; hz never hears its answer |
| Another program of the account, or an agent, that presses in the person's place | The person's finger or password | It can make the window appear; the sentence is true, and says what a finger would allow |
| A page of another site | It has no sign-in and another origin (ADR 0039) | Nothing |
| A script in hz's own page | As for a program that presses | The same |
| A program that types and clicks for the person | It has no finger and doesn't know the password | The same |
| Another program of the account that writes new words into the job of a Heinzel with a folder | Nothing: words are the person's at a terminal, too (ADR 0194), and a password for each comma would only teach people to give it | The words are followed, and point 6 tells the person of them |
| **A program that changes hz's own files** | **Nothing: they belong to the account, and macOS has no wall inside one** | **It can write the yes itself, or change what hz does** |

The last two rows are no way to more rights: such a program has the person's rights already, and can start itself every
night without hz. What hz does is to make it seen: point 6, the runs in the Heinzel's chat with every step, and the page
that says what each Heinzel may use.

### Consequences

- Good: it works in the Mac app and in every browser on this Mac, without the signed app and without a key to keep.
- Good: the same question is there for the next thing that needs the person themself, such as a tool that changes
  something.
- Bad: without the signed Mac app, or with one from before this, macOS names hz's Python as the one that asks, and a
  person may not know that name.
- Bad: a Mac without a password for its account can't ask, and one used from afar shows the window at the Mac.
- Bad: whoever has a finger on this Mac, or knows its password, is the person for hz.
- Neutral: a folder needs macOS for this, as it does for the fence.

### Confirmation

`person_here_test.py` and `apple_person_check_test.py` hold every end of the question to "nothing is allowed", start no
app but the signed one, and ask macOS for real with windows forbidden; `heinzel_job_person_test.py` presses as a program
with the app's sign-in, over each way a folder can come, and finds no yes. The window itself, with the name at its head,
can only be tried by a person.

## More Information

Apple's word on the check: `LAPolicy.deviceOwnerAuthentication` and `LAContext.evaluatePolicy` of the
[LocalAuthentication framework](https://developer.apple.com/documentation/localauthentication). Tried from hz's Python
on macOS 27.2 with windows forbidden: it answers -1004, "User interaction required", after 20 ms.
