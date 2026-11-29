"""Pure planning for calendar reminders; no provider access or background work occurs here.

Historical import path of `heinzel.services.core._calendar_reminders`, sharing its globals, classes and patch points.
"""

import sys

from heinzel.services.core import _calendar_reminders

Agenda = _calendar_reminders.Agenda
LEAD = _calendar_reminders.LEAD
MAX_POLL = _calendar_reminders.MAX_POLL
logger = _calendar_reminders.logger
Reminder = _calendar_reminders.Reminder
plan = _calendar_reminders.plan
agenda_plan = _calendar_reminders.agenda_plan
reconcile = _calendar_reminders.reconcile
withdraw_pending = _calendar_reminders.withdraw_pending
cycle = _calendar_reminders.cycle

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the moved module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _calendar_reminders
