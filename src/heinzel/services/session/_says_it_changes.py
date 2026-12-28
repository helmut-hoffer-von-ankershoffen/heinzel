"""Whether a tool says of itself that it changes something, whatever its mark says (ADR 0197).

Whether a tool of an MCP server only looks is the server's own word. hz can't check it, but a run nobody watches holds
the server to its other words: a tool that is called `delete_page`, or says that it sends a message, waits for a press
although it is marked as one that only looks. It is read broadly: a wrong hit costs a card, a miss a change nobody
wanted. Only what the text plainly says it does not do is left out, and a word that is a thing where it stands, such as
the post of `get_post`. A server that lies in all of its words is not found out this way; the card says so.

A tool whose name says that it looks, such as `search_trials`, is read more closely. Real servers write whole manuals
into such a description ("Set `limit` to get more", "Put a phrase in quotes"), and of the tools that only look on six
public ones the broad reading held back four in ten. There the form of the verb decides: "sets the count" says what the
tool does, and "Set the count" speaks to whoever calls it. The second counts only for the plain cases, sending,
deleting, paying, posting, publishing and booking, and where it begins what the tool does.

A chat its person watches goes by the server's mark alone: whoever watches needs no press for each look.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from collections.abc import Iterator, Sequence
from typing import Final

from heinzel.spec._run_changes import Act


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


_CHANGES: Final = _words(
    """
    accept add append approve archive assign ban block book buy cancel change charge checkout clean clear close commit
    create deactivate del delete deploy destroy disable dismiss drop duplicate edit enable erase exec execute flush
    forward grant import insert install invite kill launch lock mark merge modify move mutate notify order overwrite
    patch pay post publish purchase purge push put reboot refund reject release remove rename renew replace reply
    reserve reset restart restore revoke rm run save schedule send set share shutdown start stop store submit subscribe
    terminate transfer trash trigger truncate tweet uninstall unlink unlock unsubscribe update upload upsert void vote
    wipe wire withdraw write
    """
)
_FIRST: Final[dict[str, Act]] = {
    "call": "send",
    "comment": "publish",
    "dial": "send",
    "email": "send",
    "message": "send",
    "phone": "send",
    "ring": "send",
    "sign": "change",
}
"""What is done only as the first word of a name: `email_user`, but not `list_email`."""
_RINGS: Final = _words("dial dials phone phones ring rings")
"""What a sentence says of a tool that calls somebody: "Phones the guest", but not "the phones of the guests"."""
_PAST: Final = _words("bought paid put reset sent set shut written")
_GERMAN: Final = _words(
    """
    ändern ändert aktualisieren aktualisiert anlegen bestellen bestellt bezahlen bezahlt buchen bucht entfernen
    entfernt ersetzen ersetzt erstellen erstellt hinzufügen kündigen kündigt löschen löscht loeschen aendern
    reservieren reserviert schicken schickt schreiben schreibt senden sendet speichern speichert stornieren storniert
    überweisen überweist umbenennen veröffentlichen veröffentlicht verschicken verschickt verschieben verschiebt
    """
)
_ALSO: Final = _GERMAN | _words("cancellation deletion removal")
_ACTS: Final[dict[Act, frozenset[str]]] = {
    "send": _words("forward invite notify reply send submit"),
    "publish": _words("deploy post publish release share tweet"),
    "create": _words("add append create duplicate import insert install write"),
    "delete": _words(
        "clean clear del delete destroy drop erase kill purge remove rm trash truncate uninstall unlink wipe"
    ),
    "pay": _words("buy charge checkout order pay purchase refund transfer wire"),
}
_THINGS: Final = _words(
    """
    archive ban block book change charge checkout clean close commit deploy drop edit flush forward grant import invite
    launch lock mark merge move order patch post push refund release reply reset run schedule set share start stop store
    transfer trash trigger update upload vote wire
    """
)
"""What is a thing as well: `get_post`, "a book", "the last order"."""
_LOOKS: Final = _words(
    """
    analyze analyzes compare compares
    check checks count counts describe describes explain explains export exports fetch fetches find finds get gets has
    inspect inspects is list lists lookup look preview previews query queries read reads retrieve retrieves return
    returns search searches show shows status summarize summarizes view views watch
    anzeigen finden findet lesen liest suchen sucht zeigen zeigt
    """
)
_BEFORE_A_THING: Final = _LOOKS | _words(
    """
    a an the these those each every any no of in for from with by per about my your its his her their our which what
    new last latest next previous recent open one two many more some
    der die das den dem ein eine einen einer kein keine von mit welche welcher neue letzte
    """
)
_COUNTED: Final = _words("book charge checkout commit deploy merge order refund release reply transfer vote")
_OF_A_THING: Final = _words("count date history lookup number price prices search status")
"""After one of `_COUNTED`: `order_status` is no order."""
_BY_SOMEBODY: Final = _words("am are be been being gets is was were will wird werden wurde")
_JOINS: Final = _words("and then or und dann oder")
_ANY: Final = re.compile(r"[^\W\d_]+|[.,;:!?\n(]")
_CASE: Final = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_PLAIN: Final = _words("book cancel reserve").union(*(_ACTS[act] for act in ("send", "publish", "delete", "pay")))
"""What counts also in the manual of a tool that is called a look: whatever hz itself calls sending or paying, too."""
_BY_THE_TOOL: Final = _words("also it this tool will") | {".", "!", "?", "\n", ""}
"""What stands before a verb that says what the tool itself does; an empty word is the beginning."""
_SPEAKS: Final = _words("block")
"""What a manual says of the things a tool finds: "INHIBITOR: Blocks a target"."""
_TO_A_THING: Final = _words("a all an any each every her his it its one that the their them these this those to your")
_AFTER_THINGS: Final = _words(
    """
    and are as at between by for from had has have in is of on or per since that to was were which who will with
    """
)
"""What follows where such a word is several things at the beginning: "Orders by date", "Transfers between accounts"."""
_THAT_IS: Final = _words("are had has have is was were will")
"""What follows "that" where it says more of a thing: "Posts that are open". "Posts that to a channel" does it."""
_NOW: Final = _words("are be gets is")
"""`is deleted` happens by the call; `was published` happened before it."""
_IS_DONE: Final = _words("bought paid sent")
"""What is done of the plain cases and does not end in -ed; "is set" and "is written" say how something stands."""
_ENDS: Final = frozenset(".!?\n")
_WILL_BE: Final = _words("wird werden")
_BEEN: Final = _words("hat haben ist sind war waren worden wurde wurden")
"""After one of `_GERMAN`: "was bestellt wurde" happened before the call."""
_GONE: Final = _words(
    """
    abgeschickt angelegt bestellt bezahlt entfernt ersetzt erstellt gebucht geändert gekauft gekündigt gelöscht
    geschickt geschrieben gesendet gespeichert reserviert storniert überwiesen veröffentlicht verschickt verschoben
    """
)
"""What is done to a thing by the call, at the end of its sentence: "Die Mail wird sofort gesendet"."""
_NOT: Final = _words("cannot never nicht nie not ohne t without")
_PASSED_OVER: Final = _JOINS | {",", "any", "ever"}


def _of(verb: str) -> set[str]:
    stem = verb.removesuffix("e")
    return {
        verb,
        f"{verb}s",
        f"{verb}es",
        f"{stem}ing",
        f"{verb}{verb[-1]}ing",
        *([f"{verb[:-1]}ies"] * verb.endswith("y")),
    }


def _done(verb: str) -> set[str]:
    return {f"{verb}d", f"{verb}ed", f"{verb}{verb[-1]}ed", *([f"{verb[:-1]}ied"] * verb.endswith("y"))}


_SAYS: Final = {form: verb for verb in _CHANGES for form in _of(verb)} | dict.fromkeys(_ALSO, "")
"""Each form of a change, with its verb."""
_DOES: Final = {
    form: verb
    for verb in _CHANGES - _SPEAKS
    for form in (f"{verb}s", f"{verb}es", *([f"{verb[:-1]}ies"] * verb.endswith("y")))
}
"""What a sentence says that the tool does, with its verb: `deletes`, `replies`."""
_WAS: Final = frozenset(form for verb in _CHANGES for form in _done(verb)) | _PAST
"""What happens to a thing, after `is` or `will be`; "events created by you" were made by somebody else."""


def _is_a_thing(words: Sequence[str], at: int, *, looked: bool) -> bool:
    verb = _SAYS[words[at]]
    after = words[at + 1] if at + 1 < len(words) else ""
    before = words[at - 1] if at else ""
    return (verb in _THINGS and (looked or before in _BEFORE_A_THING)) or (verb in _COUNTED and after in _OF_A_THING)


def _begins(words: Sequence[str]) -> Act | None:
    """What a name does that begins with a word which is a thing everywhere else, and looks nothing up."""
    act = _FIRST.get(words[0]) if words else None
    return None if act is None or (_LOOKS | _OF_A_THING) & set(words) else act


def _named(name: str) -> bool:
    words, looked = [each.lower() for each in _ANY.findall(_CASE.sub(" ", name))], False
    if _begins(words) is not None:
        return True
    for at, word in enumerate(words):
        if word in _SAYS and not _is_a_thing(words, at, looked=looked):
            return True
        looked = word in _LOOKS or (looked and word not in _JOINS)
    return False


def _rings(words: Sequence[str], at: int) -> bool:
    """Whether the word there says that somebody is called: it begins what the tool does, and names whom."""
    before, after = words[at - 1] if at else ".", words[at + 1] if at + 1 < len(words) else "."
    named = after.isalpha() and after not in _OF_A_THING | _JOINS | {"numbers", "of", "in", "for"}
    return words[at] in _RINGS and named and before in _JOINS | set(".!?;:\n")


def _described(description: str) -> bool:
    words, denied = [each.lower() for each in _ANY.findall(description)], False
    for at, word in enumerate(words):
        if word in _NOT:
            denied = True
        elif _rings(words, at):
            return True
        elif word in _SAYS or (word in _WAS and at and words[at - 1] in _BY_SOMEBODY):
            nothing = words[at + 1 : at + 2] == ["nichts"]
            if not (denied or nothing) and not (word in _SAYS and _is_a_thing(words, at, looked=False)):
                return True
        elif word not in _PASSED_OVER:
            denied = False  # "does not exist, creates it": only the changes right after the "not" are denied
    return False


def _only_says_how(word: str) -> bool:
    return word.endswith("ly") or word == "then"


def _before(words: Sequence[str], at: int) -> str:
    """The word before that one, without what only says how: "is then permanently deleted"."""
    while at and _only_says_how(words[at - 1]):
        at -= 1
    return words[at - 1] if at else ""


def _joined(words: Sequence[str], at: int) -> bool:
    """Whether the word there goes on with what was said before it: "and send", ", then send"."""
    while at and _only_says_how(words[at - 1]):
        at -= 1
        if words[at] == "then":
            return True
    return bool(at) and words[at - 1] in _JOINS


def _will_be(words: Sequence[str], at: int) -> bool:
    """Whether the word there ends a German sentence that says what happens: "Die Mail wird sofort gesendet"."""
    begins = max((each for each in range(at) if words[each] in _ENDS), default=-1)
    return bool(_WILL_BE & set(words[begins + 1 : at]))


def _does_it(words: Sequence[str], at: int) -> bool:
    """Whether a look's description says there that the tool itself changes something."""
    word, before, after = words[at], _before(words, at), words[at + 1] if at + 1 < len(words) else ""
    if word in _GERMAN:
        return after not in _BEEN
    if (verb := _DOES.get(word)) is not None:
        # "and posts it", "Posts messages to a channel", but not "Posts of a user" or "orders that are open"
        if verb in _THINGS and after == "that" and words[at + 2 : at + 3] and words[at + 2] in _THAT_IS:
            return False
        begins = verb in _PLAIN and before in _BY_THE_TOOL and after.isalpha() and after not in _AFTER_THINGS
        return verb not in _THINGS or after in _TO_A_THING or begins
    if word in _PLAIN:
        to_a_thing = after in _TO_A_THING
        return to_a_thing if word in _THINGS or _joined(words, at) else before in _BY_THE_TOOL
    if word in _GONE and _will_be(words, at):
        return True
    return before in _NOW and (word in _IS_DONE or any(word in _done(each) for each in _PLAIN))


def _plainly(description: str) -> bool:
    words, denied = [each.lower() for each in _ANY.findall(description)], False
    for at, word in enumerate(words):
        if word in _NOT:
            denied = True
        elif _does_it(words, at):
            if not denied and words[at + 1 : at + 2] != ["nichts"]:
                return True
        elif word not in _PASSED_OVER and word not in _SAYS and not _only_says_how(word):
            denied = False  # "does not modify, delete or send": every change of the list is denied
    return False


def _looks(name: str) -> bool:
    """Whether the name says that the tool only looks."""
    return bool(_LOOKS & {each.lower() for each in _ANY.findall(_CASE.sub(" ", name))})


def act_of(name: str) -> Act:
    """What sort of thing a tool that changes something does, from the verb in its name; `change` when hz can't tell."""
    words = [each.lower() for each in _ANY.findall(_CASE.sub(" ", name))]
    if (first := _begins(words)) is not None:
        return first
    named: Iterator[Act] = (act for word in words for act, verbs in _ACTS.items() if _SAYS.get(word) in verbs)
    act: Act | None = next(named, None)
    return act or "change"


def says_it_changes(name: str, description: str) -> bool:
    """Whether the tool's name or its description says that it changes something."""
    return _named(name) or (_plainly(description) if _looks(name) else _described(description))


__all__ = ["act_of", "says_it_changes"]
