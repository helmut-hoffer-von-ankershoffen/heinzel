"""A made-up talk of months in one chat, written as fast as a journal takes it: 5,000 messages in some seconds.

It has what a real one has: days without a word, bursts, long evenings, answers of one line and of a page. The last word
is some minutes old. Nobody in it is real.
"""

import random
from collections.abc import Iterator
from datetime import datetime, timedelta

from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import MessageRequest, SessionMessage
from heinzel.modules.heinzel._turn_activity import interactive_turn_id

TOPICS = [
    ("The kitchen shelf", ["Which board is best for the kitchen shelf?", "How long are the screws?", "And larch?"]),
    ("Plum cake", ["Find the plum cake with crumbs.", "For twelve people, please.", "Can Nele have it without nuts?"]),
    (
        "Trip to the lake",
        ["When does the train to the lake leave?", "Is there a boat after five?", "Book nothing yet."],
    ),
    ("The bicycle", ["The bicycle squeaks when I brake.", "Which oil?", "It is quiet now."]),
    ("A letter to the school", ["Write to the school about Thursday.", "Friendlier, please.", "Yes, like that."]),
    ("The garden", ["When do I cut back the birch?", "And the roses?", "Remind me in March."]),
]
ANSWERS = [
    "Yes, that works.",
    "Larch lasts longer outside, but birch is easier to cut. For a shelf indoors I would take birch, 18 mm thick.",
    (
        "Three things matter here:\n\n- the wall it hangs on\n- how much it carries\n- whether Ada can reach it\n\n"
        "Tell me the wall and I say which screws you need. For a brick wall it is 6 mm plugs and 60 mm screws."
    ),
    "I looked at both. The first is cheaper, the second is there on Tuesday. " * 4,
]
MARKER = "The blue teapot has a crack, can it be mended?"
"""Said once, on the Tuesday before the last seven days."""
QUIET = timedelta(hours=1)


def moments(count: int, now: datetime, seed: int = 7) -> Iterator[tuple[datetime, int]]:
    """When each of `count` questions was asked, the oldest first, and the topic it belongs to."""
    luck = random.Random(seed)  # noqa: S311 - a made-up talk, no secret
    at, topic, left = now - timedelta(minutes=4), 0, 6
    turns: list[tuple[datetime, int]] = []
    for _ in range(count):
        turns.append((at, topic))
        left -= 1
        if left:
            at -= timedelta(seconds=luck.randint(50, 240))
            continue
        topic, left = luck.randrange(len(TOPICS)), luck.choice([2, 3, 5, 8, 13, 24, 60])
        at -= timedelta(minutes=luck.choice([35, 50, 90, 180, 400, 900, 1500, 3000]))
    return reversed(turns)


def last_tuesday(now: datetime) -> datetime:
    """Noon of the Tuesday that is at least a week ago."""
    back = (now.weekday() - 1) % 7 + 7
    return (now - timedelta(days=back)).replace(hour=12, minute=0, second=0, microsecond=0)


def questions(count: int, now: datetime) -> list[tuple[datetime, str]]:
    """What the person asked and when, the oldest first; an hour of quiet stands before `MARKER`, whatever the clock."""
    noon = last_tuesday(now)
    said = [(at, TOPICS[topic][1][number % 3]) for number, (at, topic) in enumerate(moments(count - 1, now))]
    # Else it stood in the middle of a section at some hours of the day, and no heading would show it.
    return sorted([*((at - QUIET if at <= noon else at, words) for at, words in said), (noon, MARKER)])


def long_talk(crud: SessionCrud, session: str, messages: int = 5_000, *, now: datetime | None = None) -> None:
    """Say `messages` messages in `session`, half of them the person's."""
    turns = questions(messages // 2, now or datetime.now().astimezone())
    with crud.repository.control_writer(session) as writer:
        usual = writer.store.clock
        try:
            for number, (at, words) in enumerate(turns):
                writer.store.clock = lambda at=at: at
                request = MessageRequest(request_id=f"long-{number}", text=words)
                crud.accept_within(session, request, writer) if number == 0 else _asked(writer, request)
                writer.store.clock = lambda at=at: at + timedelta(seconds=9)
                _answered(writer, number, ANSWERS[number % len(ANSWERS)], at)
        finally:
            writer.store.clock = usual


def _asked(writer, request: MessageRequest) -> None:
    # Without the look through all that was said before, which would make a long talk slow to write.
    body = immutable_body(writer, "inbox", request.model_dump(mode="json"), control=True)
    data = {"message_id": request.request_id, "request_hash": "made-up", "origin": "web-session"}
    writer.append(
        "message.accepted", key=f"message-{request.request_id}", data={**data, **body.model_dump(mode="json")}
    )


def _answered(writer, number: int, text: str, at: datetime) -> None:
    turn = interactive_turn_id(f"long-{number}")
    said = SessionMessage(id=f"answer-{number}", seq=1, turn_id=turn, role="assistant", text=text, at=at)
    body = immutable_body(writer, "reply", said.model_dump(mode="json"), control=True)
    writer.append("message.replied", key=turn, turn=turn, data={"message_id": said.id, **body.model_dump(mode="json")})
