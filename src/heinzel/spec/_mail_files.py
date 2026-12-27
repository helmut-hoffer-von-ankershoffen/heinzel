"""What a mailbox may offer for the files that came with a mail (ADR 0214), beside the published `Mail` contract.

Optional, as `read_several` is: a mailbox that has neither call goes on as before, and a Heinzel says that this mailbox
can't hand over attachments yet, never that there are none.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import Protocol

from pydantic import Field

from heinzel.spec._model import BaseModel


class MailFile(BaseModel):
    """One file attached to a mail, as a list shows it: nothing of what is in it."""

    id: str = Field(
        description="Which one it is within its mail, the same each time it is asked for: the number of its part, not "
        "a key that a vendor makes anew for every answer."
    )
    name: str = Field(description="The name its sender gave it, decoded; empty if it has none.")
    bytes: int | None = Field(default=None, ge=0, description="How large it is once decoded, if the mailbox says so.")


class MailFiles(Protocol):
    """The two optional reads of a mailbox for attachments."""

    def attachments(self, messages: list[str], seconds: float) -> dict[str, list[MailFile]]:
        """The files that came with these messages, by `MailMessage.id`. Mode: read.

        A message without any has an empty list. One that can't be read is left out, and so is what has not begun
        within `seconds`: hz sees from the ids which are missing. Pictures that only decorate the text, such as a logo
        with a content id the text shows, are left out too. No content is fetched for it.
        """
        ...

    def attachment(self, message: str, attachment: str, limit: int) -> bytes:
        """The content of the file `attachment` (a `MailFile.id`) of the message `message`, decoded. Mode: read.

        More than `limit` bytes are never fetched whole: the adapter raises a `HeinzelError` that says so. It opens,
        checks and renames nothing; what is in a file is the business of whoever asked for it.
        """
        ...


__all__ = ["MailFile", "MailFiles"]
