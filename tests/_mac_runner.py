"""The routing of trusted macOS jobs to the owner's VM runners, shared by the workflow tests.

The owner's Macs run one ephemeral VM per job, so a job runs on whichever host is free. CI jobs need the label
heinzel-mac-ci, which every host registers; release jobs need heinzel-mac, which only a host allowed to run them
registers (owner rule 12-11: the Mac mini, the Mac mini Pro and the MacBook Air). Host labels such as mini-pro are for
diagnostics only. A macOS CI job runs on self-hosted + heinzel-mac-ci for every trusted event: a push (writers only), a
schedule or workflow_run (this repository's own code on main), a same-repository pull request, or a dispatch by the
owner or by this repository's own workflows. Owner rule 2026-12-11: no hosted macOS for trusted runs, not even as a
fallback; a job waits for a VM. Only the repository variable SELF_HOSTED_MAC=off (the owner's manual switch; unset means
on) sends them to the hosted `macos-latest`. Fork pull requests and dispatches by others cannot use the owner's runners
and stay hosted.
"""

TRUSTED = (
    "vars.SELF_HOSTED_MAC != 'off' && (github.event_name == 'push' || github.event_name == 'schedule' || "
    "github.event_name == 'workflow_run' || (github.event_name == 'pull_request' && "
    "github.event.pull_request.head.repo.full_name == github.repository) || (github.event_name == 'workflow_dispatch' "
    "&& (github.triggering_actor == github.repository_owner || github.triggering_actor == 'github-actions[bot]'))) && "
    'fromJSON(\'["self-hosted","heinzel-mac-ci"]\')'
)
HOSTED_OR_SELF_HOSTED = f"${{{{ {TRUSTED} || 'macos-latest' }}}}"


def selected(os: str) -> str:
    """The runs-on of a job whose OS comes from `os` (matrix.os or inputs.os)."""
    return f"${{{{ {os} == 'macos-latest' && {TRUSTED} || {os} }}}}"


# Jobs holding signing or publishing secrets (owner rule 2026-12-10): the same VMs, but only for this repository, a push
# or a dispatch by the owner or this repository's workflows, and only on main or a release tag. Never a pull request
# of any kind (pull_request_target included); the environments (macos-developer-id, app-store-connect) keep their
# protections. The ephemeral VM is destroyed after the job, with the temporary signing keychain inside it.
RELEASE = (
    "vars.SELF_HOSTED_MAC != 'off' && github.repository == 'helmut-hoffer-von-ankershoffen/heinzel' && "
    "(github.event_name == 'push' || (github.event_name == 'workflow_dispatch' && (github.triggering_actor == "
    "github.repository_owner || github.triggering_actor == 'github-actions[bot]'))) && "
    "(github.ref == 'refs/heads/main' || startsWith(github.ref, 'refs/tags/v')) && "
    'fromJSON(\'["self-hosted","heinzel-mac"]\')'
)
RELEASE_HOSTED_OR_SELF_HOSTED = f"${{{{ {RELEASE} || 'macos-latest' }}}}"
