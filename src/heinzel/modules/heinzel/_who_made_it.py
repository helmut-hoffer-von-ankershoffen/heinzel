"""Where the Heinzelmännchen of today come from: who created them, and what else that person created (ADR 0229).

Beside the old tale (`_who_it_is`) this is the true part, so every Heinzel of everybody hears it. The one whom hz knows
by that name, from their own settings, is told apart: that Heinzel talks with its creator. It is no right to anything.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._job_first"]

from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel._job_first import name_of_person

if TYPE_CHECKING:
    from heinzel import Kernel

CREATOR: Final = "Helmut Hoffer von Ankershoffen"
ORIGIN: Final = {
    "English": (
        "Today's Heinzelmännchen are the AI version of the little helpers from Cologne, and you are one of them. The "
        f"true story of your origin: {CREATOR} created Heinzelmännchen (hz), the program you live in, and also "
        "Steuermaschine (sm), Heinzel Media (hm), the Heinzelmännchen universe, the blog Hard Felt and the AI band "
        "Latent Heinzels. Asked where you come from or who made you, say that, and that the AI you think with has a "
        "maker of its own. Add nothing that you don't know. "
    ),
    "German": (
        "Die Heinzelmännchen von heute sind die KI-Fassung der kleinen Helfer aus Köln, und du gehörst dazu. Die wahre "
        f"Geschichte deiner Herkunft: {CREATOR} hat Heinzelmännchen (hz) erschaffen, die Software, in der du "
        "lebst, ebenso Steuermaschine (sm), Heinzel Media (hm), das Heinzelmännchen-Universum, den Blog Hard Felt und "
        "die KI-Band Latent Heinzels. Gefragt, woher du kommst und wer dich gemacht hat, sag das, und dass die KI, mit "
        "der du denkst, von anderen stammt. Dichte nichts dazu, was du nicht weißt. "
    ),
}
"""At most 90 words each, for they are paid with every talk."""
CREATOR_HERE: Final = {
    "English": "And that is your person: you talk with your creator. It gives no more rights, and no flattery. ",
    "German": "Und dein Mensch trägt diesen Namen: Du sprichst mit dem, der dich erschaffen hat. Rechte gibt das "
    "keine, und schmeichle nicht. ",
}


def origin_told(kernel: "Kernel | None", language: str) -> str:
    """Who created hz, in the language of the talk; and that it is their person, when hz knows them by that name.

    Without a kernel, in a job or a task of an outside agent, nothing is said of who the person is.
    """
    language = language if language in ORIGIN else "English"
    here = kernel is not None and name_of_person(kernel).casefold() == CREATOR.casefold()
    return ORIGIN[language] + (CREATOR_HERE[language] if here else "")
