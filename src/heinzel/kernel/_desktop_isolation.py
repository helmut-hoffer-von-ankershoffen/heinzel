"""Facade: `desktop_isolated` lives in `heinzel.services.core._desktop_isolation`; heads take it from here.

A head file must not take it from `_desktop_app`: a published 0.9.54 to 0.9.57 process holds that older module in
memory after `hz system update`, and it lacks the name.
"""

from heinzel.services.core._desktop_isolation import desktop_isolated

__all__ = ["desktop_isolated"]
