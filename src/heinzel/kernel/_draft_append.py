"""Default-deny ports for owner-published release drafts; none of these values grants authority (ADR 0127).

Historical import path of `heinzel.spec._draft_append`, sharing its globals, classes and patch points.
"""

import sys

from heinzel.spec import _draft_append

ReleaseFeedIdentity = _draft_append.ReleaseFeedIdentity
ReleaseFeedBaseline = _draft_append.ReleaseFeedBaseline
ReleaseRecord = _draft_append.ReleaseRecord
ReleasePage = _draft_append.ReleasePage
ReleaseFeedLease = _draft_append.ReleaseFeedLease
ReleaseFeedService = _draft_append.ReleaseFeedService
DraftAppendTarget = _draft_append.DraftAppendTarget
DraftAppendAttempt = _draft_append.DraftAppendAttempt
DraftAppendReview = _draft_append.DraftAppendReview
DraftAppendReceipt = _draft_append.DraftAppendReceipt
DraftSectionSnapshot = _draft_append.DraftSectionSnapshot
DraftAppendLease = _draft_append.DraftAppendLease
DraftAppendService = _draft_append.DraftAppendService
OwnerNoticeTarget = _draft_append.OwnerNoticeTarget
OwnerNoticeChannel = _draft_append.OwnerNoticeChannel
ReviewedLinkChannel = _draft_append.ReviewedLinkChannel

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the moved module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _draft_append
