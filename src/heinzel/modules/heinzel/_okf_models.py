"""What hz says about a bundle of the Open Knowledge Format once it has looked through it (ADR 0218).

Records only, no effects. A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import Final, Literal

from pydantic import Field

from heinzel.spec._model import BaseModel

MOST_FOUND: Final = 200
"""So many findings are named; the others are counted."""


class BundleFinding(BaseModel):
    """One thing to mend, or to know."""

    file: str = Field(description="The file, from the root of the bundle on.")
    kind: Literal["wrong", "look"] = Field(
        description="`wrong`: the format does not allow it. `look`: readers pass over it, but it says less than meant."
    )
    says: str = Field(description="What it is, in a sentence.")


class BundleType(BaseModel):
    """A type, and how many concepts have it."""

    type: str = Field(description="The `type` in the head of a concept.")
    concepts: int = Field(ge=0, description="How many have it.")


class BundleCheck(BaseModel):
    """What hz found in a bundle of the Open Knowledge Format."""

    folder: str = Field(description="The root of the bundle on this computer.")
    conformant: bool = Field(description="Whether it is as the format wants it; what is only to look at counts not.")
    version: str = Field(description="The version of the format it names; empty if it names none.")
    title: str = Field(description="Its title; empty if it has none.")
    description: str = Field(description="What it is about, in its own words.")
    license: str = Field(description="The license it names.")
    concepts: int = Field(ge=0, description="How many units of knowledge it holds.")
    types: list[BundleType] = Field(description="Their types, the most used first.")
    others: int = Field(ge=0, description="Markdown files that are no concept, such as a README.")
    assets: int = Field(ge=0, description="Files that are no Markdown.")
    by_people: int = Field(ge=0, description="Concepts a person confirmed as they are now.")
    by_machines: int = Field(ge=0, description="Concepts only a program confirmed as they are now.")
    stale: int = Field(ge=0, description="Concepts whose day to look at them again has come, or can't be read.")
    computations: int = Field(ge=0, description="Attested computations. hz runs none, so none of them is checked.")
    findings: list[BundleFinding] = Field(description="What is wrong first, then what to look at.")
    more: int = Field(ge=0, description="How many findings are not named here.")
    not_read: int = Field(ge=0, description="Markdown files that were not read: in iCloud only, or too many.")


__all__ = ["MOST_FOUND", "BundleCheck", "BundleFinding", "BundleType"]
