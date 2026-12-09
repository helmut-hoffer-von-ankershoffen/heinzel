"""The routing of trusted macOS jobs to the owner's VM runners, shared by the workflow tests.

The owner's Macs run one ephemeral VM per job under the shared label heinzel-mac (plus a host label such as
mini-pro, for diagnostics only), so a job runs on whichever host is free. A macOS job runs on self-hosted +
heinzel-mac only when the repository variable SELF_HOSTED_MAC is `on` and the event is trusted: a push (writers
only), a same-repository pull request, or a dispatch by the owner or by this repository's own workflows. Fork pull
requests, schedules and everything else keep the hosted `macos-latest`.
"""

TRUSTED = (
    "vars.SELF_HOSTED_MAC == 'on' && (github.event_name == 'push' || (github.event_name == 'pull_request' && "
    "github.event.pull_request.head.repo.full_name == github.repository) || (github.event_name == 'workflow_dispatch' "
    "&& (github.triggering_actor == github.repository_owner || github.triggering_actor == 'github-actions[bot]'))) && "
    'fromJSON(\'["self-hosted","heinzel-mac"]\')'
)
HOSTED_OR_SELF_HOSTED = f"${{{{ {TRUSTED} || 'macos-latest' }}}}"


def selected(os: str) -> str:
    """The runs-on of a job whose OS comes from `os` (matrix.os or inputs.os)."""
    return f"${{{{ {os} == 'macos-latest' && {TRUSTED} || {os} }}}}"
