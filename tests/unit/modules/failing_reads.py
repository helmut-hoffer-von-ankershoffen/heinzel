"""Shared by the tests of failed reads: reads of one path that fail, and a notice to put in a store."""

from datetime import datetime

from heinzel import Notice, NoticeKind


def _note(index: int, now: datetime) -> Notice:
    return Notice(
        id=f"i{index}", key=f"k{index}", kind=NoticeKind.HEINZEL, title="t", body="", route="/", command="hz",
        at=now, due=now, popup=True,
    )  # fmt: skip
