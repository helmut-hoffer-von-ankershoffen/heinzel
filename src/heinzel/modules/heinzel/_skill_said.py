"""What hz itself says above an answer that did something with a skill (ADR 0237).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Mapping
from typing import Final

LINES: Final[Mapping[str, Mapping[str, str]]] = {
    "": {
        "new": "New skill: {skill}. Every Heinzel can use it.",
        "own-new": "New skill, made from what you said: {skill}. Every Heinzel can use it.",
        "change": "Skill changed: {skill}.",
        "own-change": "Skill changed after what you said: {skill}.",
        "undone": "Taken back: {skill} is as it was before.",
        "retire": "Skill retired: {skill}. It can come back for 30 days.",
        "renamed": "Skill renamed: {skill}.",
        "off": "Switched off here: {skill}. The other Heinzels still have it.",
        "on": "Switched on here again: {skill}.",
        "not-this": "No skill will be made of this.",
        "never": "From now on new skills here only when you ask.",
        "again": "Skills may come about here by themselves again.",
    },
    "German": {
        "new": "Neuer Skill: {skill}. Alle Heinzel können ihn nutzen.",
        "own-new": "Neuer Skill aus dem, was du gesagt hast: {skill}. Alle Heinzel können ihn nutzen.",
        "change": "Skill geändert: {skill}.",
        "own-change": "Skill nach deinen Worten geändert: {skill}.",
        "undone": "Zurückgenommen: {skill} ist wieder wie vorher.",
        "retire": "Skill in den Papierkorb gelegt: {skill}. 30 Tage lang kann er zurückkommen.",
        "renamed": "Skill umbenannt: {skill}.",
        "off": "Hier ausgeschaltet: {skill}. Die anderen Heinzel haben ihn weiter.",
        "on": "Hier wieder eingeschaltet: {skill}.",
        "not-this": "Daraus wird kein Skill.",
        "never": "Ab jetzt hier nur noch Skills, wenn du darum bittest.",
        "again": "Hier dürfen Skills wieder von selbst entstehen.",
    },
}
"""hz's own words above an answer that did something with a skill, by the language of the talk."""


__all__ = ["LINES"]
