---
status: proposed
date: 2026-12-26
implementation: partial
decision-makers: owner (behaviour), architect (shape)
amends: 0146, 0162
amends-0146: hz also reads the MCP servers in Codex's settings, which start off, and has a list of its own
amends-0162: hz signs in at a remote MCP server by itself, instead of leaving that to another app
related: 0136, 0164, 0180, 0193, 0197, 0215
---

# 0216: One list of your places, and one press to sign in

## Context and Problem Statement

A Heinzel can use MCP servers, but only those that are set up in Claude's settings and need no sign-in. Most of what a
person has connected in other apps needs one: hz said "held by another app" and stopped there. A person also could not
see what there is. The owner's words: "build it so i can see with + in the chat which MCPs are available, which are
authenticated, and enable one tap auth." Which places does hz show, what does it need from each, and how does it get
a sign-in without ever using that of another app?

What the servers people use most ask for was tried with hz's own client, reading only, without an account and without
registering hz anywhere:

| Place | On 26 December 2026 |
| --- | --- |
| PubMed, bioRxiv, ChEMBL, Clinical Trials, Claude's and Cloudflare's manuals | open: 32 tools that only look |
| alphaXiv, Brevo, Strava, Zapier | sign-in, and an app registers itself |
| GitHub, Slack, Zoom, Docusign, and Google's six | sign-in, only for apps the maker has registered |
| Audible, Booking.com | answer HTTP 403 to every app they don't know |
| Wispr Flow | shows its address in its own settings only |
| Suno, Uber, Anthropic Economic Index | no public address was found |
| Atlassian | not asked; its address stands in its public documents |

## Decision Drivers

- One look tells what can be used, and one press does what is missing. No file, no key and no JSON for a person.
- hz never uses the sign-in another app holds, and never says that it is another app.
- A token is worth as much as the account behind it: nobody but its own server may ever see it.
- Looking at the list costs nothing, and no server hears of it that the person has not switched on.

## Considered Options

- **One list from four sources, with a sign-in of hz's own by OAuth 2.1** (chosen)
- **Take the tokens Claude or Codex keep**: they were given to those apps, and a renewal there would sign hz or the
  other app out.
- **Let the person paste a token**: many places give none, and a person would have to know what it may do.
- **One app "hz" registered with every maker**: needed for GitHub, Slack, Zoom, Docusign and Google, and possible only
  as a business of the owner with each of them. It can be added later without changing the list.
- **A gateway that holds everybody's sign-ins**: one more company that sees all of it.

## Decision Outcome

Chosen option: **one list from four sources, with a sign-in of hz's own**, because it is one look and one press for the
person and hands no token to anybody new.

**The list**

1. **Five sources**: the person's Claude account (see "Your Claude account" below), what Claude's settings have (ADR 0146), what Codex's have, what the person added by its address,
   and a small list of known places inside hz. The same server in two of them is one place. A place has a name that says
   nothing: a digest of its address, or of its entry for a program. No row has a program, an address or a key.
2. **Eight states**: ready, signed in, one press to sign in, the sign-in has ended, one press in Claude, off, not
   possible, and unknown. Not possible says at once why, and what the person can do instead, such as "Slack lets in only
   apps it knows; hz isn't one yet. Add the Slack plugin in Settings with an app of your own." Unknown is a place that
   never answered hz, for "ready" would be a guess.
3. **Reading the list asks no server that is off, and none a second time.** A known place is asked nothing before a
   press. One that is on and never answered is asked once, beside the list, so that its row is right a moment later.
   What a place offers comes from the lists hz remembers (ADR 0197).
4. **What nobody switched on is off.** Codex's servers and the known places start off, for nobody told the person yet
   that hz would use them. Claude's are on, as before.
5. **hz changes only its own files.** A place from another app's settings is switched or hidden in hz and stays there as
   it is. What is hidden is not used, and one press brings it back as it was.
6. **An address has to be https, on the public internet and without a key in it.** One with a key is refused with the
   advice to add it without, for hz then asks for a sign-in.
7. **Off for one chat** is a switch in the Heinzel's own record. The next question goes out without the tools of that
   place. Its jobs go by their own yes (ADR 0197).
8. **Only the person sees the list and presses on it.** No agent has any of it as a tool.

**The sign-in**

9. **One press, one try.** hz reads what the server says of its sign-in (RFC 9728, RFC 8414), registers itself for this
   one press (RFC 7591) and opens the maker's page. The answer comes to a port on this computer that is open only while
   hz waits, five minutes at most. A one-time `state` binds the answer to the press, PKCE with S256 binds the code to
   hz, `iss` to the maker and `resource` to the server.
10. **Whom a maker's word is for.** Everything a server and its maker say is a stranger's word. A server counts only for
    addresses below its own. A maker's document has to carry the name the server gave. Only Strava's, whose address hz
    knows, may name the bare host instead, with every address on it: anybody with a folder on a host could write such a
    document. Its page and the address that trades the answer are of one host, or the maker names itself in the answer.
    If it lists its servers, this one has to be among them.
11. **Who sends whom.** A server may name the page of somebody else's maker and would get that sign-in. So hz opens the
    page by itself only where both are of one house by their names. Else it says "words.example asks you to sign in at
    maker.example, and gets what you allow there", and the person opens the page.
12. **A maker that does not say that it checks PKCE is refused**, as the MCP specification asks. The one exception is
    Strava, which says nothing about it. hz knows its address, sends the proof all the same, and takes the answer only
    on its own port with its own `state`.
13. **Tokens lie in the keychain**, one entry for each place, with the client the maker gave hz. They are never in a
    file, a log, an answer or a page. A small file beside the switches says since when, as whom and whether it has
    ended.
14. **A token goes to its own address only.** The maker's addresses have to be https and on the public internet, and
    each is looked up once and then held, so that no name can lead into the person's own network.
    Behind a proxy a name this computer can't look up is asked through the proxy, over https. So a server can make hz
    ask for a name that only the proxy knows; it hears nothing of the answer.
15. **hz renews a token by itself**, one at a time for each place, so that a slow maker holds up no other. When the
    maker refuses, the row says that the sign-in has ended, and the place is left alone until the next press.
16. **Disconnect** takes the entry out of the keychain and tells the maker where that is offered; the row stays.
    **Remove** disconnects first. A sign-in that a new one takes the place of, or that the keychain did not take, is
    ended at the maker, too.

**Your Claude account** (28 December 2026, behind the flag `claude_connectors`)

Many makers let in only the apps they know, and Claude is one of them. A person who has connected Gmail or Slack in Claude
has done the work already. hz asks their own Claude Code, unchanged and signed in by them, for it.

17. **How.** hz starts Claude Code with its control protocol and asks for two things: which connectors there are
    (`mcp_status`) and one call of one tool (`mcp_call`). No model runs for either. hz never sees a token: the sign-ins stay
    in the Claude account. Without Claude Code, a sign-in there or a version that checks permissions at each call, one
    plain line says so.
18. **What hz remembers** is one private file: name, host, digest of the address, whether it works, and the names of the
    tools with their makers' marks. It is read when the person opens the list, every five minutes at most, and once a day.
19. **Off until the person says yes**: one press for all that work, or one switch each. The yes is for the address of a
    place, not for the account behind it. Whoever signs in to Claude with another account finds the same places on, with
    what is in that account.
20. **What a session may do is fixed before it starts**, in a private settings file that is gone with it: only the hosts of
    the places that are on, and only their tools that are marked as reading. One session stays warm for the looks and ends
    when no Heinzel has used it for a while. Claude Code refuses everything else, and hz refuses a name that is not on the
    list before it asks.
21. **A change** waits on a card. Only the press starts a session of its own that may call that one tool, once. It is never
    sent again, also when no answer came back, and then nobody says that it failed. Whether a tool needs a card hz knows
    from its list, which can be a day old. If the session says by then that the tool can change things, nothing is called,
    the list is read again, and from the next question on the tool waits on a card.
22. **What a tool is for** Claude Code tells only its model. Google's six tell everybody, so hz asks them. Any other is
    written down once by a small model in the person's Claude plan, which hears only the tools' names, when a Heinzel's
    search finds the tool, two at a time. Until then the search goes by the place, the tool's name and hz's own line. What
    the person says yes to is the name and the mark, not these words.
23. **What such a place answers is private**, except from PubMed, bioRxiv, ChEMBL, Clinical Trials, the Anthropic Economic
    Index, Audible and Booking.com. From then on a look at another server waits on a card in the chat and is refused in a
    job; the same place may be asked again. What hz's own connectors read goes to no connector of the account without that
    press either. A failed look counts, for its error may tell something. The rule goes along when the answer comes back
    another way: out of what was said before, by a helper, in a message or a report of another Heinzel, or in a note. Where
    the way does not tell which place it was, every other place waits. Once a place has answered a Heinzel, a widget, a
    command's output or a file written after a stranger's words counts as its answer, too, for hz can't tell them apart.
24. **One row for each address.** Where hz reaches a place itself, because it is open or the person signed in with hz, it
    does. hz itself and what Codex sets up for itself are no connectors.

| Place | Its way |
| --- | --- |
| Gmail, Google Calendar, Docs, Drive, Sheets, Slides | Claude account; else the Google plugin with the person's own key |
| GitHub | Claude account; else the GitHub plugin |
| Slack | Claude account; else the Slack plugin with the person's own app |
| Zoom | Claude account; else the Zoom plugin, which reads the summaries Zoom mails |
| Docusign, Audible, Booking.com, Uber, Strava | Claude account only |
| Suno, Wispr Flow, Linear, Notion, Miro, Canva | Claude account where it is connected there; else hz's own sign-in |

Strava's registration answered hz with HTTP 400 on 28 December 2026. Why is not known, so its Connect is gone.

No registration of hz is needed for any of these. Only if a place has to work without Claude would the owner register hz
there: GitHub (github.com/settings/developers), Zoom (App Marketplace, General app), Docusign (Admin, Apps and Keys; going
live needs their approval), Slack (api.slack.com/apps, with a Marketplace listing).

The flag stays off until Anthropic has said that an app may use a person's connectors this way: its terms bar other
apps from sending requests through a person's Claude plan.

### Consequences

- Good: with the flag on, everything a person connected in Claude works in hz without a second sign-in.
- Bad: with it, opening the list lets Claude Code connect to all of the account's connectors, so their makers hear of it.
  That is the one exception to "no server hears of it that the person has not switched on".
- Bad: what a Heinzel looks up there passes through Anthropic, also when the Heinzel's own AI is another company's.
- Bad: the first use of a tool takes ten to fifteen seconds longer, while its form is written down.
- Bad: a file the Heinzel gets from its person carries no such mark. If they put a place's answer into one and give it
  back, a look at another server that is not of the account does not wait.
- Bad: the control protocol is Claude Code's own and may change; then the line is "Update Claude Code".
- Good: alphaXiv, Brevo and Zapier become usable with one press, and so does every server that lets an app
  register itself.
- Good: a person sees in one place what their Heinzels can reach, and why something can't be reached.
- Bad: without a Claude account GitHub, Slack, Zoom, Docusign and Google's servers stay closed until "hz" is an app of
  each maker.
- Bad: the known places are a list somebody has to keep. An address that moves shows as a fault on its row.
- Bad: the sign-in is finished on the computer hz runs on. From a phone the person sees the row change, but says yes at
  that computer.

### Confirmation

Tests with a made-up maker cover each refusal of the sign-in and look for the token in every file, log and answer. Others
hold that reading the list asks no server that is off and that another app's settings stay byte for byte as they were.

## More Information

- [Authorization in the MCP specification](https://modelcontextprotocol.io/specification/latest/basic/authorization)
- The tools of many places at once are ADR 0215.
