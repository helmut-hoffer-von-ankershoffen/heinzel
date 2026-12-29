"""What a new job runs on, as the Heinzel judges it: a model, its version, an effort, and why (ADR 0256).

Whoever makes a job knows best what it needs, so the tools that make one ask for all four. hz checks them against what
the AI really has and never fills one in: a job nobody thought about would run on whatever hz takes. The person's own
words win, and the dearest models still take their word and a press.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._chat_access",
    "heinzel.modules.heinzel._crew_schemas",
    "heinzel.modules.heinzel._job_model",
    "heinzel.modules.heinzel._job_named",
    "heinzel.modules.heinzel._levels",
    "heinzel.modules.heinzel._model_names",
    "heinzel.modules.heinzel._model_versions",
    "heinzel.modules.heinzel._talk_model",
    "heinzel.modules.heinzel._talk_operations",
    "heinzel.modules.heinzel._user_chat",
]

from typing import TYPE_CHECKING, Final, get_args

from heinzel import HeinzelError
from heinzel.kernel import Effort, ModelOffer
from heinzel.modules.heinzel._chat_access import CLAUDE_CODE
from heinzel.modules.heinzel._crew_schemas import JUDGED
from heinzel.modules.heinzel._job_model import MAX_REASON, JobModel, in_words, words_in
from heinzel.modules.heinzel._job_named import mentions, names_effort, names_model
from heinzel.modules.heinzel._levels import declared_levels
from heinzel.modules.heinzel._model_names import short, title_of
from heinzel.modules.heinzel._model_versions import (
    FAMILIES,
    another,
    answers,
    by_version,
    claude_job_offers,
    gone,
    version_of,
)
from heinzel.modules.heinzel._talk_model import why_not
from heinzel.modules.heinzel._talk_operations import way_of
from heinzel.modules.heinzel._user_chat import UserChatService

if TYPE_CHECKING:
    from pathlib import Path

    from pydantic import JsonValue

    from heinzel import Kernel
    from heinzel.modules.heinzel._crew_wish import Wish

_ORDER: Final = ("model", "version", "effort", "why_model")
NEWEST: Final = "newest"
"""The version of a family that has not answered here yet: Claude Code takes the newest one then."""
NONE: Final = "none"
"""What to say where a model tells no version, or takes no effort."""
_SHOWN: Final = 10
_HOW: Final = (
    "Judge by what the work needs, not by how it sounds. The smallest and cheapest (low effort) for fetching, "
    "counting, reminding, passing on: it does these reliably, so never take more to be safe. The middle one (medium "
    "effort) for judging, comparing, writing, long reading. The strongest (high effort) only where a mistake is dear, "
    "like money, health, contracts. It runs again and again, so what is too big costs every time. A model or effort "
    "your person named wins"
)


def name_of(offer: "ModelOffer") -> str:
    """What the model is called without its version: “Sonnet”; the whole name where hz can't tell them apart."""
    family = version_of(offer.id).family
    return family.title() if family in FAMILIES else short(offer.label)


def number_of(offer: "ModelOffer") -> str:
    """Its version, as the tools say it."""
    version = version_of(offer.id)
    if version.number:
        return ".".join(map(str, version.number))
    return NEWEST if version.family in FAMILIES else NONE


class Judged:
    """The model of the new jobs of one turn."""

    def __init__(self, kernel: "Kernel | None", message: str) -> None:
        """`message`: what the person has just written themselves."""
        self._kernel, self._message = kernel, message
        self._asked = set[str]()
        self._ways = dict[str | None, tuple[str | None, list[ModelOffer]]]()

    def _way(self, of: str | None) -> "tuple[str | None, list[ModelOffer]]":
        """The way to the AI and its models: of the Heinzel `of`, or of one that is made now."""
        if of not in self._ways:
            self._ways[of] = self._asks_the_way(of)
        return self._ways[of]

    def _asks_the_way(self, of: str | None) -> "tuple[str | None, list[ModelOffer]]":
        if self._kernel is None or not self._kernel.provides(UserChatService):
            return None, []
        chat = self._kernel.resolve(UserChatService)
        try:
            access, _, offers = way_of(chat, of)
        except HeinzelError:  # its page says why no job can run now
            return None, []
        if access == CLAUDE_CODE and by_version():
            offers = claude_job_offers(chat.names_kept, access)
        away = gone(chat.names_kept, access)
        return access, [each for each in offers if not why_not(each) and each.id not in away]

    def fields(self, of: str | None) -> "dict[str, JsonValue]":
        """The four fields of a tool that makes a job; none where its AI names no models."""
        offers = self._way(of)[1]
        if not offers:
            return {}
        efforts: list[JsonValue] = [*get_args(Effort), NONE]
        return {
            "model": {"type": "string", "description": f"What does it, each time: {_there(offers)}. {_HOW}."},
            "version": {"type": "string", "description": "Its version, as it stands there."},
            "effort": {"type": "string", "enum": efforts, "description": "How hard it thinks each time."},
            "why_model": {
                "type": "string",
                "maxLength": MAX_REASON,
                "description": "Why this one, in a few words your person reads: “it only fetches the weather”.",
            },
        }

    def words(self, chosen: JobModel | None) -> str:
        """`judged_words` of a choice on this AI."""
        chat = self._kernel.resolve(UserChatService) if self._kernel is not None else None
        return judged_words(chosen, chat.names_kept if chat is not None else None)

    def take(self, said: "dict[str, JsonValue]", of: str | None, *, alone: bool = True) -> JobModel | None:
        """Take the four out of what the model said; None where its AI names no models.

        `alone`: only one job is made, so what the person said of a model is about this one.

        Raises:
            HeinzelError: If one is missing or not available, or the person's own words say another; the text is for
                the model.
        """
        access, offers = self._way(of)
        given = {name: str(said.pop(name) or "").strip() for name in _ORDER if name in said}
        if not offers:
            return None
        if missing := [name for name in _ORDER if not given.get(name)]:
            msg = f"Say what it runs on: {', '.join(missing)} is missing. There are: {_there(offers)}. {_HOW}"
            raise HeinzelError(msg)
        offer = _found(offers, given["model"], given["version"])
        chosen = JobModel(
            model=offer.id,
            effort=_effort(offer, given["effort"]),
            access=access,
            title=short(offer.label),
            tier=offer.level,
            why=" ".join(given["why_model"].split())[:MAX_REASON],
        )
        if alone:
            self._their_word(offers, offer, chosen)
        if (dear := by_hand_only(access, offers, chosen)) and not self._spoke_of(offers, offer, chosen):
            msg = (
                f"Only your person chooses {dear}: take no more than high, and none of the dearest models. Say so if "
                "it matters to them"
            )
            raise HeinzelError(msg)
        return chosen

    def of_a_wish(self, wish: "Wish", said: "dict[str, JsonValue]", session: str) -> "tuple[JobModel | None, bool]":
        """What the new job of a wish runs on, taken out of what was `said`, and whether that waits for a press.

        One that is there has a tool of its own for that.

        Raises:
            HeinzelError: If it is missing or not to be had, or this is no new job.
        """
        if wish.job_is == "new":
            on = self.take(said, session)
            return on, self.is_dear(on, session)
        if named := set(JUDGED) & set(said):
            msg = f"{', '.join(sorted(named))} are for a new job; what a job that is there runs on is job_model"
            raise HeinzelError(msg)
        return None, False

    def is_dear(self, chosen: JobModel | None, of: str | None) -> bool:
        """Whether this waits for a press, also where the person has named it."""
        return chosen is not None and bool(by_hand_only(*self._way(of), chosen))

    def _their_word(self, offers: "list[ModelOffer]", offer: "ModelOffer", chosen: JobModel) -> None:
        """Hold the choice against what the person wrote; the same call again in this turn is meant.

        Raises:
            HeinzelError: If they named another model or effort.
        """
        named = [each for each in offers if names_model(self._message, words_in(each, offers))]
        words = frozenset[str]().union(*(words_in(each, offers) for each in named))
        efforts = [each for each in get_args(Effort) if names_effort(self._message, each, words)]
        other = f"{', '.join(short(each.label) for each in named)}" if named and offer not in named else ""
        if not other and efforts and chosen.effort not in efforts and offer.efforts:
            other = f"the effort {efforts[0]}"
        if other and (about := f"{chosen.model} {chosen.effort}") not in self._asked:
            self._asked.add(about)
            msg = (
                f"Your person named {other}, and that wins: call this again with it. Only if they meant something else "
                "by it, make the same call again"
            )
            raise HeinzelError(msg)

    def _spoke_of(self, offers: "list[ModelOffer]", offer: "ModelOffer", chosen: JobModel) -> bool:
        marked = not by_hand_only(chosen.access, offers, JobModel(model=chosen.model))
        model = marked or any(mentions(self._message, each) for each in words_in(offer, offers))
        return model and (chosen.effort not in {"xhigh", "max"} or mentions(self._message, chosen.effort))


def by_hand_only(access: str | None, offers: "list[ModelOffer]", chosen: JobModel) -> str:
    """What of this choice no Heinzel makes by itself, in words; empty when it may."""
    marked = frozenset(FAMILIES[:-1])
    if access != CLAUDE_CODE:
        marked = frozenset(version_of(each).family for each in declared_levels(offers).values())
    if chosen.model is not None and marked and version_of(chosen.model).family not in marked:
        return chosen.title or chosen.model
    return "an effort above high" if chosen.effort in {"xhigh", "max"} else ""


def judged_words(chosen: JobModel | None, folder: "Path | None" = None) -> str:
    """What the model hears of its choice; its person reads that from hz, on the card or in the chat.

    `folder`: where hz keeps which model answered; then it names that one, as hz's own line does.
    """
    if chosen is None:
        return ""
    name, got = chosen.model or "", answers(folder, chosen.access).get(chosen.model or "")
    if got is not None and another(name, got):
        title = f"{short(title_of(got))} (it answers for {chosen.title or title_of(name)})"
        chosen = chosen.model_copy(update={"model": got, "title": title})
    return f"It runs on {in_words(chosen)}: {chosen.why.rstrip('.')}. A word from your person changes that."


def _there(offers: "list[ModelOffer]") -> str:
    """The models with their versions and efforts; those marked for a level first where there are many."""
    first = sorted(offers, key=lambda each: each.level is None)[:_SHOWN]
    said = [
        f"{name_of(each)}, version {number_of(each)}, effort {'/'.join(_efforts(each)) or NONE}"
        f"{f' ({each.description.rstrip(".")})' if each.description else ''}"
        for each in first
    ]
    return "; ".join([*said, *(["and more, by their names"] if len(offers) > len(first) else [])])


def _efforts(offer: "ModelOffer") -> list[Effort]:
    return list(offer.efforts) if offer.thinking is not None else []


def _found(offers: "list[ModelOffer]", model: str, version: str) -> "ModelOffer":
    """The model that is meant.

    Raises:
        HeinzelError: If there is none, or not in this version.
    """
    word, number = model.casefold().removeprefix("claude ").strip(), version.casefold().removeprefix("v").strip()
    fits = [
        each
        for each in offers
        if word in {name_of(each).casefold(), short(each.label).casefold(), each.id.casefold()}
        or word in {alias.casefold() for alias in each.aliases}
    ]
    if (offer := next((each for each in fits if number_of(each) == number), None)) is not None:
        return offer
    what = f"{model[:60]} is there, but not in version {version[:20]}" if fits else f"There is no model {model[:60]}"
    msg = f"{what}. There are: {_there(fits or offers)}"
    raise HeinzelError(msg)


def _effort(offer: "ModelOffer", effort: str) -> Effort | None:
    """The effort that is meant; None for a model that takes none.

    Raises:
        HeinzelError: If this model doesn't take it.
    """
    takes, word = _efforts(offer), effort.casefold()
    if word in takes:
        return word
    if not takes and word == NONE:
        return None
    msg = f"{short(offer.label)} doesn't think at “{effort[:20]}”. It takes: {', '.join(takes) or NONE}"
    raise HeinzelError(msg)


__all__ = ["JUDGED", "NEWEST", "NONE", "Judged", "by_hand_only", "name_of", "number_of"]
