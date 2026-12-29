"""Look whether a folder is a bundle of the Open Knowledge Format, in the app's API and at a terminal (ADR 0218).

Only the person whose hz it is asks this way, for any folder below their home that hz opens at all. A Heinzel asks with
its own tool (`_okf_tools`), which knows only what it was given. A file of its own, which no published hz has loaded
(ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._okf_check",
    "heinzel.modules.heinzel._okf_models",
    "heinzel.modules.heinzel._okf_read",
    "heinzel.modules.heinzel._shared_space",
    "heinzel.modules.heinzel._thing_folder",
]

from typing import Annotated, Final

from pydantic import Field

from heinzel import CurrentUser, HeinzelError, Kernel, Module
from heinzel.modules.heinzel._job_operations import owner_only
from heinzel.modules.heinzel._okf_check import checked
from heinzel.modules.heinzel._okf_models import BundleCheck
from heinzel.modules.heinzel._okf_read import of_a_place
from heinzel.modules.heinzel._shared_space import FILES, NOTES, shared_folder
from heinzel.modules.heinzel._thing_folder import GivenFolder, SharedFolder, same_name, to_give

HEADS: Final = frozenset({"cli", "web", "api-private"})


def _opened(kernel: Kernel, said: str) -> tuple[GivenFolder, str]:
    """The folder to look into, and the way in it to the bundle.

    Raises:
        HeinzelError: If there is none, or hz does not open it.
    """
    first, _, rest = said.strip().partition("/")
    for name in (NOTES, FILES):
        if same_name(first, name):
            place = shared_folder(kernel.settings) / name
            if not place.is_dir():
                msg = f"There is no folder “{name}” yet"
                raise HeinzelError(msg)
            return SharedFolder(place), rest
    if not said.strip().startswith(("/", "~")):
        msg = f"Name the folder with its whole path, or say {NOTES}, {FILES} or a folder in it"
        raise HeinzelError(msg)
    return GivenFolder(to_give(said.strip()).path), ""


def register_bundle_operations(module: Module) -> None:
    """Declare how a person checks a bundle."""

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def bundle_check(
        current: CurrentUser,
        kernel: Kernel,
        folder: Annotated[
            str,
            Field(
                min_length=1, max_length=1000, description="Its whole path; or `Notes`, or `Files/…` for one in there."
            ),
        ],
    ) -> BundleCheck:
        """Check whether a folder follows the Open Knowledge Format, and name what to mend.

        It only reads: nothing in the folder changes.

        Raises:
            HeinzelError: If the folder is not there, can't be read, or has no Markdown file.
        """
        owner_only(current)
        bundle = of_a_place(*_opened(kernel, folder))
        if not bundle.pages:
            msg = f"There is no Markdown file in “{folder}”, so it is no bundle"
            raise HeinzelError(msg)
        return checked(bundle)


__all__ = ["register_bundle_operations"]
