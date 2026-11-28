"""Scoped approval records and checks for journal-backed effects (ADR 0068).

Historical import path of `heinzel.services.core._approval`, sharing its globals, classes and patch points.
"""

import sys

from heinzel.services.core import _approval

ApprovalIntent = _approval.ApprovalIntent
ApprovalRecord = _approval.ApprovalRecord
ApprovalEvidence = _approval.ApprovalEvidence
ApprovalIssuer = _approval.ApprovalIssuer
ApprovalConfirmation = _approval.ApprovalConfirmation
arguments_hash = _approval.arguments_hash
approval_proof_hash = _approval.approval_proof_hash
verify_approval = _approval.verify_approval
ApprovalJournalRepository = _approval.ApprovalJournalRepository
ApprovalConsumption = _approval.ApprovalConsumption
consume_approval = _approval.consume_approval

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the service module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _approval
