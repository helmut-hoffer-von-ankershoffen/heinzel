"""Repository URLs hz may clone or push to, and the one way modules run `git` and `gh` on them.

Historical import path of `heinzel.services.core._git`, sharing its globals, classes and patch points.
"""

import sys

from heinzel.services.core import _git

TIMEOUT = _git.TIMEOUT
MAX_URL = _git.MAX_URL
QUIET = _git.QUIET
GIT_HARDENING = _git.GIT_HARDENING
DROPPED = _git.DROPPED
ALLOWED = _git.ALLOWED
ALLOWED_PREFIXES = _git.ALLOWED_PREFIXES
GRACE = _git.GRACE
MAX_STDERR = _git.MAX_STDERR
git_command = _git.git_command
check_repository_url = _git.check_repository_url
CommandFailed = _git.CommandFailed
RunGitCommand = _git.RunGitCommand
GitRunner = _git.GitRunner

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the service module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _git
