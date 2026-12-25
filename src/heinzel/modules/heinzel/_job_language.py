"""In which language a job is written, so that its run is told by name in which one to report (ADR 0194).

Told only “the language of the job”, the AI wrote German for about every third English job in Europe/Berlin once a run
had used a few tools. A few small words tell the two languages apart that hz's words are tried in; for any other, or a
job of two words, the run is told to follow the sentence itself.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from typing import Final

_SMALL: Final = {
    "English": re.compile(
        r"\b(?:the|and|is|are|of|to|for|with|what|which|when|whether|if|not|my|me|it|this|that|from|every|each|on|at|"
        r"do|does|tell|say|show|look|has|have|there|today)\b"
    ),
    "German": re.compile(
        r"\b(?:der|die|das|den|dem|und|ist|sind|zu|zum|zur|für|mit|wann|wenn|ob|nicht|mein|meine|mir|mich|es|aus|von|"
        r"jeden|jede|auf|ein|eine|einen|im|sag|sage|zeig|schau|gibt|heute)\b"
    ),
}
_QUOTED: Final = 200


def language_line(task: str) -> str:
    """The line that ends what a run hears: in which language to report, with the task's beginning as the example."""
    small = {name: len(words.findall(task.lower())) for name, words in _SMALL.items()}
    first, second = sorted(small, key=lambda name: small[name], reverse=True)
    language = "the language of this sentence"
    if small[first] > small[second]:
        language = f"{first}, {language}"
    return (
        f"Write every word of your report in {language}, whatever language the data, the names and the time zone "
        f"suggest: “{' '.join(task.split())[:_QUOTED]}”"
    )
