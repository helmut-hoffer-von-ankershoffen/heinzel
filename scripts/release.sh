#!/usr/bin/env bash
# Prepare a release as a pull request: derive the next semantic version from conventional commits (or force a bump),
# update the version everywhere bump-my-version knows about, regenerate CHANGELOG.md (keeping the hand-written
# introductions of earlier releases), and commit "chore(release): vX.Y.Z" on a new branch `release/vX.Y.Z`.
#
# Usage: INTRO="prose" bash scripts/release.sh [auto|patch|minor|major|X.Y.Z|X.Y.ZrcN] [--open-pr]
#   X.Y.Z, X.Y.ZrcN  the exact version; a release candidate (rcN, N from 1) is always given exactly, and while the
#              current version is a release candidate only an exact version is taken (`patch` would skip its final).
#   INTRO      required: the new release's introduction, written under its heading in CHANGELOG.md and the release notes;
#              edit it in the release pull request like the rest.
#   --open-pr  pushes the branch and opens the release pull request with gh. Merging it tags and publishes the
#              release (workflow "Release tag"). Prints the tag on the last line.
set -euo pipefail

bump="${1:-auto}"
open_pr="${2:-}"
die() { echo "error: $*" >&2; exit 1; }

[[ "${INTRO:-}" =~ [^[:space:]] ]] || die 'INTRO is required: summarize what changed for users, e.g. make release INTRO="Clearer settings and improved search."'
work="$(mktemp -d)"
reading="" # the process group of a git that reads from the remote right now
stop_reading() {
  [[ -z "$reading" ]] || kill "-$1" -- "-$reading" 2>/dev/null || true
}
bash_said() { # what bash itself said of a try, but for one harmless line; the trap shows it when that ended the script
  # The bash of macOS says "child setpgid: Operation not permitted" about once in 1,000 starts of a job, when it has put
  # the child into its group already.
  [[ ! -s "$work/shell" ]] || grep -v 'child setpgid (' "$work/shell" >&2 || true
  : >"$work/shell"
}
trap 'stop_reading TERM; bash_said; rm -rf "$work"' EXIT

# How git and ssh say a clear no, which stops no release: there is no such remote, or no access to it, so nothing could be
# published there either. "Permission denied" alone is none: git says it of a file in this clone too.
no='does not appear to be a git repository|repository (.* )?not found|permission denied \(|authentication failed for'
no+='|could not read (username|password) for|host key verification failed'

# Whether the read that ended with $1 was answered: the tags came, or a clear no. Exit 1 without an error is a tag that
# differs here: --quiet hides its line, and all others came.
answered() {
  (($1 == 0)) || grep -qiE "$no" "$work/said" || { (($1 == 1)) && ! grep -qE '^(error|fatal):' "$work/said"; }
}

# Run a git command that only reads from the remote, three times at most until it is answered. Everything that is no known
# answer is asked again: a broken connection, a lock that a stopped git left. An answer takes seconds, so only the last try
# gets long; macOS has no `timeout`. A try is a process group of its own, so that its ssh ends with it, and it is asked to
# end before it is killed, so that git removes its lock files. With no answer at all this script ends with 75 (wait, as
# release_cut.py), which is right only while nothing has been changed.
read_remote() {
  local limit end status said=""
  [[ ! -t 2 ]] || echo "asking the remote for its tags; Ctrl-C ends it, and nothing has been changed yet" >&2
  for limit in 40 40 300; do
    [[ -z "$said" ]] || sleep 2
    status=0
    if [[ -t 2 ]]; then # a person: ssh may ask for a passphrase, which only the foreground can, and takes no limit
      LC_ALL=C git "$@" 2>"$work/said" || status=$?
    else
      set -m
      # Now and then bash says "child setpgid: Operation not permitted" when it and the new process both make the group.
      # The group is there; only that line goes nowhere, for git's own words go into the file.
      { LC_ALL=C git "$@" 2>"$work/said" & } 2>/dev/null
      reading=$!
      set +m
      end=$((SECONDS + limit))
      while kill -0 "$reading" 2>/dev/null && ((SECONDS < end)); do sleep 0.2; done
      if kill -0 "$reading" 2>/dev/null; then
        said="timed out after $limit s"
        {
          stop_reading TERM
          end=$((SECONDS + 5))
          while kill -0 -- "-$reading" && ((SECONDS < end)); do sleep 0.2; done
          stop_reading KILL
          wait "$reading" || true
        } 2>/dev/null # bash reports there which job was terminated
        bash_said
        reading=""
        continue
      fi
      wait "$reading" 2>/dev/null || status=$?
      bash_said
      reading=""
    fi
    if answered "$status"; then return "$status"; fi
    said="$(awk 'NF && tolower($0) !~ /^(warning|\*\*)/ { print; exit }' "$work/said")"
    [[ -n "$said" ]] || said="exit $status"
  done
  # `sm release` reads this line up to "asked 3 times: " and then ends with 75 as well: change both together.
  echo "error: git $1 failed, asked 3 times: $said; nothing was changed, run the same command later" >&2
  exit 75
}

version_re='^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(rc[1-9][0-9]*)?$'
[[ "$bump" =~ ^(auto|patch|minor|major)$ || "$bump" =~ $version_re ]] ||
  die "bump must be auto, patch, minor, major or an exact version X.Y.Z or X.Y.ZrcN, not '$bump'"
[[ -z "$(git status --porcelain)" ]] || die "working tree is not clean"
[[ "$(git rev-parse --abbrev-ref HEAD)" == "main" ]] || die "releases are prepared from main"

read_remote fetch --tags --quiet origin || true # a clear no does not stop it: no remote, or a tag that differs here

current="$(uv run --frozen --no-sync --no-build bump-my-version show current_version)"
if [[ "$current" == *rc* && ! "$bump" =~ $version_re ]]; then
  die "the current version $current is a release candidate: give the exact next version (X.Y.Z or X.Y.ZrcN)"
fi
if [[ "$bump" =~ $version_re ]]; then
  # An exact version only moves up: above the current version and, as the next version, above every released final.
  # A number a failed candidate used up may be skipped; its tag is on a release branch, not on main.
  released="$(git tag --merged HEAD --list 'v[0-9]*')"
  used="$(git tag --list 'v[0-9]*')"
  next="$(uv run --frozen --no-sync --no-build python scripts/release_version.py exact "$current" "$bump" "$released" "$used")" ||
    die "the exact version $bump is refused"
elif [[ "$bump" == "auto" ]]; then
  next="$(uv run --frozen --no-sync --no-build git-cliff --offline --bumped-version)"
  released="$(git tag --merged HEAD --list 'v[0-9]*')"
  next="$(uv run --frozen --no-sync --no-build python scripts/release_version.py "$current" "${next#v}" "$released")"
else
  next="$(uv run --frozen --no-sync --no-build bump-my-version show --increment "$bump" new_version)"
fi
next="${next#v}"
tag="v$next"

[[ "$next" =~ $version_re ]] || die "could not determine the next version (got '$next')"
if [[ "$next" == "$current" ]] && git rev-parse -q --verify "refs/tags/v$current" >/dev/null; then
  die "no releasable commits since v$current"
fi
git rev-parse -q --verify "refs/tags/$tag" >/dev/null && die "tag $tag already exists"

# This script is shared with plugin repositories. Only the Core distribution needs the app's release contract.
project="$(uv version --color never)"
foreground_patch="$work/foreground-ui.patch"
if [[ "${project%% *}" == "heinzel" ]]; then
  # A stale AI price table is renewed only when the provider's own pages confirm every shipped value, and ships with
  # the release; anything else blocks the cut. An installed release keeps pricing and says "Prices as of DATE".
  uv run --frozen --no-sync --no-build python -I scripts/price_freshness.py ||
    uv run --frozen --no-sync --no-build python -I scripts/price_freshness.py --refresh >&2 ||
    die "the AI price table is stale and the provider's pages do not confirm it"
  uv run --frozen --no-sync --no-build python -I scripts/prepare_release_ui.py "$next" > "$foreground_patch"
fi

echo "Preparing $tag (was $current)" >&2
git switch --quiet --create "release/$tag"
if [[ -s "$foreground_patch" ]]; then
  git apply --index "$foreground_patch"
fi
if [[ "${project%% *}" == "heinzel" ]]; then
  uv run --frozen --no-sync --no-build python -I scripts/acceptance/run_acceptance.py --check-foreground-ui "$next" >&2
fi
if [[ "$next" != "$current" ]]; then
  uv run --frozen --no-sync --no-build bump-my-version bump --new-version "$next" --no-commit --no-tag --allow-dirty >&2
  # New plugins (copier.yml) name the last final release, never a candidate; the next final bumps the line.
  if [[ "$next" == *rc* && -f copier.yml ]]; then git checkout --quiet -- copier.yml; fi
fi
uv lock --quiet
# Regenerate what derives from the version (the plugin template's pyproject, generated docs); the release PR's
# lint fails otherwise.
make --no-print-directory fix >&2
# Keep published sections verbatim: rebuilding them from git history can drop entries after history is rewritten.
if [[ -f CHANGELOG.md ]]; then cp CHANGELOG.md "$work/previous.md"; fi
uv run --frozen --no-sync --no-build git-cliff --offline --tag "$tag" --output CHANGELOG.md
uv run --frozen --no-sync --no-build python scripts/changelog_intros.py "$work/previous.md" CHANGELOG.md --version "$next" \
  --intro "${INTRO:-}"
# A combine becomes its members, one entry each under its own type (nested combines too, titles via gh); the intro
# their titles. It fails rather than leave a "combine of" line in the notes.
uv run --frozen --no-sync --no-build python scripts/changelog_combines.py CHANGELOG.md --version "$next"
git add --update
git commit --quiet --message "chore(release): $tag"

if [[ "$open_pr" == "--open-pr" ]]; then
  git ls-remote --exit-code --heads origin "release/$tag" >/dev/null && die "release/$tag already exists on origin"
  git push --quiet --set-upstream origin "release/$tag"
  uv run --frozen --no-sync --no-build python scripts/release_notes.py "$tag" > "$work/notes.md"
  gh pr create --base main --head "release/$tag" --title "chore(release): $tag" --body-file "$work/notes.md" >&2
fi
echo "$tag"
