"""Sign-in lets: a connector runs its vendor's own sign-in for the person and says what it was granted (ADR 0136).

Historical import path of `heinzel.spec._sign_in`, sharing its globals, classes and patch points.
"""

import sys

from heinzel.spec import _sign_in

GrantState = _sign_in.GrantState
FlowState = _sign_in.FlowState
FLOW_ENDED = _sign_in.FLOW_ENDED
Tool = _sign_in.Tool
FinishOn = _sign_in.FinishOn
SIGN_IN_TEXT = _sign_in.SIGN_IN_TEXT
URL_TEXT = _sign_in.URL_TEXT
Grant = _sign_in.Grant
GrantStatus = _sign_in.GrantStatus
SignInSecret = _sign_in.SignInSecret
SignInStatus = _sign_in.SignInStatus
SignInProgress = _sign_in.SignInProgress
SignInOutcome = _sign_in.SignInOutcome
SignInProvider = _sign_in.SignInProvider
SignInAccount = _sign_in.SignInAccount
SeveralAccounts = _sign_in.SeveralAccounts
SignInField = _sign_in.SignInField
SignInForm = _sign_in.SignInForm
SignInLet = _sign_in.SignInLet
grants_of = _sign_in.grants_of

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the moved module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _sign_in
