"""Admission of the Claude Code CLI for subscription chat: identity, the option contract and the closed result.

Historical import path of `heinzel.services.core._claude_code`, sharing its globals, classes and patch points. A
published process that imports this path fresh after a wheel swap keeps the errors it holds (see the moved module).
"""

import sys

from heinzel.services.core import _claude_code

VERSION = _claude_code.VERSION
MAX_HELP = _claude_code.MAX_HELP
subscription_environment = _claude_code.subscription_environment
executable_digest = _claude_code.executable_digest
COMMAND_FLAGS = _claude_code.COMMAND_FLAGS
MODEL_FLAG = _claude_code.MODEL_FLAG
CONTRACT_OPTIONS = _claude_code.CONTRACT_OPTIONS
LEVEL_MODELS = _claude_code.LEVEL_MODELS
EFFORT_FLAG = _claude_code.EFFORT_FLAG
MODELS = _claude_code.MODELS
command_flags = _claude_code.command_flags
Denial = _claude_code.Denial
SubscriptionDeniedError = _claude_code.SubscriptionDeniedError
supported_version = _claude_code.supported_version
valid_version = _claude_code.valid_version
prove_contract = _claude_code.prove_contract
contract_proven = _claude_code.contract_proven
remember_contract = _claude_code.remember_contract
structured_result = _claude_code.structured_result
require_no_model_override = _claude_code.require_no_model_override
require_subscription_login = _claude_code.require_subscription_login
subscription_signed_out = _claude_code.subscription_signed_out
check_access = _claude_code.check_access

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the moved module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _claude_code
