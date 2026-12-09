"""The routing of trusted macOS jobs to the owner's Mini Pro VM runner, shared by the workflow tests.

A macOS job runs on the labels self-hosted + mini-pro only when the repository variable MINI_PRO_RUNNER is `on` and
the event is trusted: a push (writers only), a same-repository pull request, or a dispatch by the owner or by this
repository's own workflows. Fork pull requests, schedules and everything else keep the hosted `macos-latest`.
"""

TRUSTED = (
    "vars.MINI_PRO_RUNNER == 'on' && (github.event_name == 'push' || (github.event_name == 'pull_request' && "
    "github.event.pull_request.head.repo.full_name == github.repository) || (github.event_name == 'workflow_dispatch' "
    "&& (github.triggering_actor == github.repository_owner || github.triggering_actor == 'github-actions[bot]'))) && "
    'fromJSON(\'["self-hosted","mini-pro"]\')'
)
HOSTED_OR_MINI_PRO = f"${{{{ {TRUSTED} || 'macos-latest' }}}}"


def selected(os: str) -> str:
    """The runs-on of a job whose OS comes from `os` (matrix.os or inputs.os)."""
    return f"${{{{ {os} == 'macos-latest' && {TRUSTED} || {os} }}}}"
