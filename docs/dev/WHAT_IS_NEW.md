# What is new, in plain sentences

"What's new" in hz and the pane behind the version in the status bar show the changelog: your version first, then the
ones before it, for a test version all of its own number. Each has at most eight sentences, which say what a person can
do now and what works again, and under them its changes, each with its pull request. The sentences come from the pull
requests. No model writes them, and nobody rewords them later. The file itself, with every commit, is one press away in
"What's new", under "Everything, for programmers".

## The rule

The text of a pull request called `feat`, `fix` or `perf` has a line of its own:

```text
What is new: On a phone every page now has the full width.
```

- **One sentence for the person who uses hz**: what they can do now, or no longer have to put up with. Not how it was
  done, and without our words for parts of the program.
- 12 to 160 characters, with a full stop. No code, paths, links, numbers of pull requests or words from inside hz, such
  as `daemon`, `kernel`, CI or tests.
- `What is new: nothing` when nobody would notice, as for a change to the release tools.
- A pull request with several changes has one such line for each a person notices, also when it integrates branches
  that never had a pull request (`Integrates fix(web): ...`). One that combines pull requests (`Combines #N`) needs
  none, because theirs count.

`scripts/pr.sh` checks the line before it pushes. The run "What is new" on the pull request says in a notice that it is
missing or wrong, and stays green; it runs again whenever the title or text is edited. By hand:
`BODY="$(cat text.md)" uv run python scripts/changelog_news.py --check "feat(web): ..."`.

For a pull request that is merged already, `scripts/what_is_new.toml` holds its sentences by its number. They count
instead of the line in its text or its title; `[]` says nothing about it, as for a change behind a flag.

## Where the sentences go

1. The release cut collects them (`scripts/changelog_news.py`, called by `scripts/changelog_combines.py`) and writes
   `### What is new` into the new version's section of `CHANGELOG.md`. Only what the version before did not have counts.
   Under it stand the lists of the versions before it, each under `#### X.Y.ZrcN`: test versions have no section of
   their own in the file. A line `Changes: 9547a1c, 20a98d5` under each names the commits it brought, for the section's
   own groups repeat everything since the last final version.
2. The installed hz reads them from the changelog it came with (`hz system changelog news`), without the network, and
   finds the changes of each version by those commits. The app and the command show the same.

A change without a sentence stands with the changes only. When no change of a version has one, the titles of its
features and fixes stand in, except for those whose text says `nothing`. "Small repairs, nothing you need to know." is
said only of a version without a change of any kind.

Releases from before this rule have no such list. For them hz uses the introduction a maintainer wrote, else the titles
of `feat`, `fix` and `perf`: only for a part of hz that people use, and only without words from inside hz.

The words and limits are in `src/heinzel/modules/system/_plain_words.py`, which the cut and the installed hz share.
