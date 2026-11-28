"""What an input may carry into a draft: names without addresses, every string cleaned (ADR 0024, ADR 0028)."""

from typing import cast

from pydantic import BaseModel

from heinzel import Participant, clean_text


def without_emails(value: object) -> object:
    """`value` with every `Participant`'s email dropped: a render needs names, not addresses (ADR 0024, ADR 0028).

    Until people selectors need the join key, the packet, the prompt and the record hold display names only.
    """
    if isinstance(value, Participant):
        return Participant(name=value.name)
    if isinstance(value, BaseModel):
        fields = {name: without_emails(getattr(value, name)) for name in type(value).model_fields}
        # Validated again, not copied: a model's own guards (MailContent keeps only headers without addresses) then
        # hold for whatever the adapter built, `model_construct` or later mutation included.
        return type(value).model_validate(fields)
    if isinstance(value, list):
        return [without_emails(item) for item in cast("list[object]", value)]
    if isinstance(value, dict):
        return {key: without_emails(item) for key, item in cast("dict[object, object]", value).items()}
    return value


def minimised(data: object) -> object:
    """`data` (JSON-shaped) with every string cleaned, in one place, whatever the adapter did (ADR 0028)."""
    if isinstance(data, str):
        return clean_text(data)
    if isinstance(data, list):
        return [minimised(item) for item in cast("list[object]", data)]
    if isinstance(data, dict):
        return {key: minimised(item) for key, item in cast("dict[str, object]", data).items()}
    return data
