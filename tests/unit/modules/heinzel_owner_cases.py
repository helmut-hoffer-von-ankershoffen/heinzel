"""The cases for tasks on a trigger: what a person writes, in both languages, and the rule it stands for (ADR 0264).

`heinzel_owner_cases_test.py` plays each of them from that sentence to the run. The same sentences are what a real AI is
asked when somebody tries whether the words of the tool are good enough.
"""

from dataclasses import dataclass
from typing import Any, Final

type When = dict[str, Any]


def near(name: str, *, within: int | None = None, there: bool = True) -> When:
    """At a place or not; `within`: only so many minutes after that began."""
    return {"of": "near", "at": name, "is": there} | ({"within": within} if within else {})


def _weather(at: str, *kinds: str) -> When:
    return {"of": "weather", "at": at, "is": list(kinds) if len(kinds) > 1 else kinds[0]}


def _frost(at: str) -> When:
    return {"of": "degrees", "at": at, "less": 0, "back": 2}


def _judged(text: When, ask: str, *words: str, **more: Any) -> When:
    compare = {name: more.pop(name) for name in ("is", "more", "back") if name in more}
    return {"of": {"judge": {"text": text, "ask": ask, "words": list(words)} | more}, **compare}


WEEKDAY: Final[When] = {"of": "weekday", "is": "weekday"}
RED: Final[When] = {"of": {"tool": "ci_state", "way": ["builds", 0, "state"]}, "is": "failed"}
RENDERS: Final[When] = {"of": {"program": "ffmpeg", "take": "runs"}, "is": True}
ON_BATTERY: Final[When] = {"of": "on_battery", "is": True}
SPENT: Final[When] = {"file": "spending.csv", "way": "amount", "take": "sum", "where": {"date": "$month"}}
_EATING: Final[When] = {**SPENT, "where": {"date": "$month", "category": "eating out"}}
_BILLS: Final[When] = {"file": "bills.yaml", "way": "bills", "take": "count", "where": {"state": "open"}}
_LOG: Final[When] = {"tool": "ci_state", "way": ["builds", 0, "log"]}


@dataclass(frozen=True, slots=True)
class Case:
    """One wish, and the rule that a Heinzel makes of it."""

    en: str
    de: str
    when: When
    wake: str = "true"


CASES: Final[dict[int, Case]] = {
    0: Case(
        "Track when I leave and arrive at home and work in commute.md, and work out my commute",
        "Schreib in commute.md mit, wann ich zuhause und bei der Arbeit losgehe und ankomme, und rechne meinen Weg aus",
        {"any": [near("home"), near("work")]},
        "both",
    ),
    1: Case(
        "When I leave home and it rains, remind me of the umbrella",
        "Wenn ich von zuhause losgehe und es regnet, erinnere mich an den Schirm",
        {"all": [near("home", within=15, there=False), _weather("home", "rain")]},
    ),
    2: Case(
        "When my todo.md has more than 10 open items, propose three to drop",
        "Wenn in meiner todo.md mehr als 10 Punkte offen sind, schlag mir drei zum Streichen vor",
        {"of": {"file": "todo.md", "take": "open"}, "more": 10, "back": 7},
    ),
    3: Case(
        "Tell me when my spending this month goes over 500 euros, it is in spending.csv",
        "Sag mir, wenn ich diesen Monat mehr als 500 Euro ausgegeben habe, es steht in spending.csv",
        {"of": SPENT, "more": 500},
    ),
    4: Case(
        "When the status in project.yaml becomes blocked, draft a message to the team",
        "Wenn der Status in project.yaml auf blocked wechselt, entwirf eine Nachricht an das Team",
        {"of": {"file": "project.yaml", "way": "status"}, "is": "blocked"},
    ),
    5: Case(
        "Tell me when the build turns red, and when it is green again",
        "Sag mir, wenn der Build rot wird und wenn er wieder grün ist",
        RED,
        "both",
    ),
    6: Case(
        "Tell me when the video is finished rendering, ffmpeg does it",
        "Sag mir, wenn das Video fertig gerendert ist, das macht ffmpeg",
        RENDERS,
        "false",
    ),
    7: Case(
        "If my Mac is busy on battery, look what is eating it",
        "Wenn mein Mac im Akkubetrieb viel zu tun hat, schau nach, was ihn so beschäftigt",
        {"all": [ON_BATTERY, {"of": "mac_busy", "is": True}]},
    ),
    8: Case(
        "When I come home on a weekday after dark, give me tomorrow's plan",
        "Wenn ich werktags nach Einbruch der Dunkelheit nach Hause komme, gib mir den Plan für morgen",
        {"all": [near("home", within=15), {"not": {"of": "light", "at": "home", "is": True}}, WEEKDAY]},
    ),
    9: Case(
        "Warn me when it is freezing at home or at work",
        "Warne mich, wenn es zuhause oder bei der Arbeit friert",
        {"any": [_frost("home"), _frost("work")]},
    ),
    10: Case(
        "When I leave home or work and it rains or snows, remind me of the umbrella",
        "Wenn ich von zuhause oder von der Arbeit losgehe und es regnet oder schneit, erinnere mich an den Schirm",
        {
            "all": [
                {"any": [near(place, within=15, there=False) for place in ("home", "work")]},
                _weather("here", "rain", "snow"),
            ]
        },
    ),
    11: Case(
        "When the build is red or more than 5 pull requests wait, and I am at work on a weekday, tell me",
        "Wenn der Build rot ist oder mehr als 5 Pull Requests warten und ich werktags bei der Arbeit bin, sag es mir",
        {
            "all": [
                {"any": [RED, {"of": {"tool": "ci_state", "way": "waiting", "take": "count"}, "more": 5}]},
                near("work"),
                WEEKDAY,
            ]
        },
    ),
    12: Case(
        "When the video is finished or has failed, and my Mac is not on battery, start the upload draft. ffmpeg "
        "renders it, and a failure stands as state in status.json",
        "Wenn das Video fertig oder gescheitert ist und mein Mac nicht am Akku hängt, fang den Entwurf für den Upload "
        "an. ffmpeg rendert, und ein Fehler steht als state in status.json",
        {
            "all": [
                {"any": [{"not": RENDERS}, {"of": {"file": "status.json", "way": "state"}, "is": "failed"}]},
                {"not": ON_BATTERY},
            ]
        },
    ),
    13: Case(
        "Warn me when I spend over 500 euros this month, or over 100 on eating out while more than 10 bills in "
        "bills.yaml are open. My spending is in spending.csv",
        "Warne mich, wenn ich diesen Monat über 500 Euro ausgebe, oder aber wenn ich über 100 fürs Essengehen ausgebe "
        "und dabei in bills.yaml mehr als 10 Rechnungen offen sind. Meine Ausgaben stehen in spending.csv",
        {"any": [{"of": SPENT, "more": 500}, {"all": [{"of": _EATING, "more": 100}, {"of": _BILLS, "more": 10}]}]},
    ),
    14: Case(
        "If I'm not home by 8 in the evening on a weekday, and nothing in calendar.md says I'm out, ask me whether to "
        "move tomorrow's early things",
        "Wenn ich werktags um 8 Uhr abends nicht zuhause bin und in calendar.md nichts davon steht, dass ich weg bin, "
        "frag mich, ob wir die frühen Termine von morgen verschieben",
        {
            "all": [
                {"not": near("home")},
                {
                    "not": {
                        "any": [
                            {"of": {"file": "calendar.md", "heading": "Out"}, "is": True},
                            {"of": {"file": "calendar.md", "take": "open", "under": "Tonight"}, "more": 0},
                        ]
                    }
                },
                {"of": "clock", "more": "20:00"},
                WEEKDAY,
            ]
        },
    ),
    15: Case(
        "When a customer writes something angry into feedback.csv, wake up and draft an apology",
        "Wenn ein Kunde etwas Wütendes in feedback.csv schreibt, wach auf und entwirf eine Entschuldigung",
        _judged(
            {"file": "feedback.csv", "way": "text"},
            "How does the customer feel?",
            "angry",
            "neutral",
            "happy",
            **{"is": "angry"},
        ),
    ),
    16: Case(
        "If something urgent lands in inbox.md and I'm not at work, or it is the weekend, tell me, else leave it",
        "Wenn etwas Dringendes in inbox.md landet und ich nicht bei der Arbeit bin oder Wochenende ist, sag es mir, "
        "sonst lass es",
        {
            "all": [
                _judged({"file": "inbox.md"}, "Is it urgent?", "urgent", "can wait", "unsure", **{"is": "urgent"}),
                {"any": [{"not": near("work")}, {"of": "weekday", "is": "weekend"}]},
            ]
        },
    ),
    17: Case(
        "When the build is red and the log sounds like our fault and not like the network, look into it",
        "Wenn der Build rot ist und das Protokoll nach unserem Fehler klingt und nicht nach dem Netz, geh dem nach",
        {
            "all": [
                RED,
                {
                    "not": _judged(
                        _LOG, "Whose fault is it?", "our code", "network", "unsure", each="now", **{"is": "network"}
                    )
                },
            ]
        },
    ),
    18: Case(
        "Watch the reviews of my app in reviews.csv: only if two or more bad ones come within a day",
        "Behalte die Bewertungen meiner App in reviews.csv im Blick: nur wenn an einem Tag zwei oder mehr schlechte "
        "kommen",
        _judged(
            {"file": "reviews.csv", "way": "text"},
            "Is this review good or bad?",
            "good",
            "bad",
            count="bad",
            hours=24,
            more=1,
            back=1,
        ),
    ),
    19: Case(
        "This is the garden. When it hasn't rained there and it gets over 28 degrees, remind me to water",
        "Das hier ist der Garten. Wenn es dort nicht regnet und über 28 Grad warm wird, erinnere mich ans Gießen",
        {
            "all": [
                {"of": "degrees", "at": "Garden", "more": 28, "back": 25},
                {"not": _weather("Garden", "rain")},
            ]
        },
    ),
    20: Case(
        "My parents live in Porto. When a storm comes there or it's below minus 5, tell me to call them",
        "Meine Eltern wohnen in Porto. Wenn dort ein Sturm kommt oder es unter minus 5 Grad hat, sag mir, dass ich sie "
        "anrufen soll",
        {"any": [_weather("parents", "storm"), {"of": "degrees", "at": "parents", "less": -5, "back": -3}]},
    ),
    21: Case(
        "When I'm at the gym, or have been away from home for a while after 6 pm, hold back everything that isn't "
        "urgent, and tell me it when I'm back",
        "Wenn ich im Fitnessstudio bin oder nach 18 Uhr eine Weile von zuhause weg, halte alles zurück, was nicht "
        "dringend ist, und sag es mir, wenn ich wieder da bin",
        {"any": [near("Gym"), {"all": [{"not": near("home")}, {"of": "clock", "more": "18:00"}]}]},
        "both",
    ),
}
"""By the number they have in the order for this."""

__all__ = ["CASES", "Case", "near"]
