"""Which Heinzel desktop app sits in Applications: the native app or the Electron app, told by its bundle id.

Historical import path of `heinzel.services.core._desktop_app`, sharing its globals, classes and patch points.
"""

import sys

from heinzel.services.core import _desktop_app

DesktopVariant = _desktop_app.DesktopVariant
BUNDLE_NAME = _desktop_app.BUNDLE_NAME
NATIVE_ID = _desktop_app.NATIVE_ID
ELECTRON_ID = _desktop_app.ELECTRON_ID
VARIANTS = _desktop_app.VARIANTS
EXECUTABLES = _desktop_app.EXECUTABLES
LABELS = _desktop_app.LABELS
SYSTEM_APPLICATIONS = _desktop_app.SYSTEM_APPLICATIONS
DesktopApp = _desktop_app.DesktopApp
label = _desktop_app.label
read_bundle = _desktop_app.read_bundle
installed_desktop_app = _desktop_app.installed_desktop_app
SWITCH_TO_NATIVE = _desktop_app.SWITCH_TO_NATIVE
app_hint = _desktop_app.app_hint
desktop_app_here = _desktop_app.desktop_app_here

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the moved module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _desktop_app
