"""Each iCloud installation has its own widget and renewal window under one live shared sign-in."""

import hashlib
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from pydantic import AwareDatetime, BaseModel, model_validator

from heinzel.kernel import HeinzelError
from heinzel.modules.system.client._widget_records import WidgetCredential, WidgetFence
from heinzel.services.core._paired_devices import UNUSED_FOR

if TYPE_CHECKING:
    from collections.abc import Iterator
    from datetime import datetime

    from heinzel.modules.system.client._devices import Device

MAX_INSTALLATIONS = 16
SHARED_SIGN_IN = "iCloud sign-in"


class WidgetSlot(BaseModel):
    """The widget's state, inline on ordinary pairings and separate per shared installation."""

    last_used: AwareDatetime
    widget: WidgetCredential | None = None
    widget_fence: WidgetFence | None = None

    @model_validator(mode="after")
    def validate_fence(self) -> "WidgetSlot":
        """Reject inconsistent persisted fencing state instead of resetting it.

        Raises:
            ValueError: The stored credential and fence disagree.
        """
        fence = self.widget_fence
        if fence is None:
            return self
        if fence.receipt is None:
            if self.widget is not None or fence.revision != fence.initial_revision:
                msg = "Widget fence has an untracked credential"
                raise ValueError(msg)
            return self
        receipt = fence.receipt
        valid = receipt.revision == fence.revision
        if receipt.operation == "issue":
            valid = valid and self.widget is not None and receipt.commitment == self.widget.sha256
            valid = valid and self.widget is not None and receipt.expires == self.widget.expires
            valid = valid and self.widget is not None and self.widget.owner == fence.owner
            valid = valid and self.widget is not None and self.widget.workspace == fence.workspace
        else:
            valid = valid and self.widget is None and receipt.commitment is None and receipt.expires is None
        if not valid:
            msg = "Inconsistent widget fence"
            raise ValueError(msg)
        return self


@dataclass(frozen=True, slots=True)
class WidgetBinding:
    """One widget in the locked device store. Only the parent can sign in."""

    parent: "Device"
    slot: WidgetSlot
    key: str | None = None

    def replace(self, devices: list["Device"], slot: WidgetSlot) -> "WidgetBinding":
        """Replace only this slot in the locked snapshot that supplied the parent."""
        if self.key is None:
            updated = self.parent.model_copy(update={"widget": slot.widget, "widget_fence": slot.widget_fence})
        else:
            slots = {**self.parent.cloud_widgets, self.key: slot}
            updated = self.parent.model_copy(update={"cloud_widgets": slots})
        devices[devices.index(self.parent)] = updated
        return WidgetBinding(updated, slot, self.key)


def bindings(devices: list["Device"]) -> "Iterator[WidgetBinding]":
    """Look up credentials without trusting a client-supplied selector.

    Yields:
        The primary widget and any shared installations on each pairing.
    """
    for device in devices:
        yield WidgetBinding(device, device)
        for key, slot in device.cloud_widgets.items():
            yield WidgetBinding(device, slot, key)


def select_widget(
    parent: "Device | None", installation: str | None, now: "datetime", *, create: bool = False
) -> WidgetBinding | None:
    """Select an installation only after authentication. Retire only long-unused slots when space is needed.

    Raises:
        HeinzelError: All slots are in use. The sign-in is still valid.
    """
    if parent is None or (installation is not None and parent.name != SHARED_SIGN_IN):
        return None
    if installation is None:
        return WidgetBinding(parent, parent)
    if not re.fullmatch(r"[a-f0-9]{32}", installation):
        return None
    key = hashlib.sha256(installation.encode()).hexdigest()
    slots = parent.cloud_widgets
    if key in slots or not create:
        return WidgetBinding(parent, slots[key], key) if key in slots else None
    if len(slots) >= MAX_INSTALLATIONS:
        stale = [k for k, slot in slots.items() if now - slot.last_used > UNUSED_FOR]
        if not stale:
            msg = "All widget installations are in use"
            raise HeinzelError(msg)
        # The store reads a private snapshot for each locked operation.
        for old in stale:
            del slots[old]
    return WidgetBinding(parent, WidgetSlot(last_used=now), key)
