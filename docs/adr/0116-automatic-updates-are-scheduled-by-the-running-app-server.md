---
amended-by: 0117, 0137
status: proposed
date: 2026-11-02
implementation: built
decision-makers: maintainer
related: 0006, 0031, 0047, 0083, 0085, 0114
implemented-by: 452
---

# 0116: Automatic updates are scheduled by the running app server

## Context and Problem Statement

Updating today needs a person: the CLI notice (ADR 0031) and the footer's update pane (ADR 0085) say a release
exists, and someone clicks Update. The owner asked for updates that happen by themselves, on by default, with a short
warning and a way to put them off, and never while someone develops hz. Who decides when to update, where does that state live, and what happens when nobody is
watching or something is running?

## Decision Drivers

- On by default, also for existing installations after they upgrade; stable releases only.
- Never while hz is being developed or tested: an update would replace code under work or race a test.
- Two windows, a reload and no window at all must all see the same plan.
- Never cut off a chat turn or a running helper job.
- A failed update must leave the old version installed and running, say so once, and not retry in a loop.

## Considered Options

- **The `hz ui` server owns the schedule and applies with the existing installer and restart** (chosen)
- **The browser owns the schedule**: each window would keep its own countdown, a reload would lose it, and nothing
  would update with no window open.
- **The launchd daemon tick applies updates**: it can't restart the app server in place on the same port, and it
  ticks only every few minutes, too coarse for a 30-second countdown.

## Decision Outcome

Chosen option: **the `hz ui` server owns the schedule**, because it already serves every window, can restart itself in
place (ADR 0047, 0083) and runs whether or not a window is open.

- The kernel setting `auto_update` ("Automatic updates", default **on**, user-level only) turns it off and on. Two
  switches edit it, both live (no restart): one in the footer's Updates pane and the setting's row in Settings →
  Updates, found there by search as well; each says in one line what it does, and a change in one shows in the other.
  `hz system config set hz.auto_update false` and `HZ_AUTO_UPDATE=false` work too. It runs only on the stable channel,
  on a restartable `hz ui`, on an installation the web update supports, and never while `update_check` is off: then
  nothing is asked at all, and both switches are disabled and say that update checks are off.
- **Development is judged by facts, not a setting.** The server never checks, schedules or applies, and shows no
  popup, when any of these holds at start: the `heinzel` package is imported from outside `site-packages` (a source
  tree) or its distribution is an editable install; the environment's folder sits in a checkout (a `.git` or
  `pyproject.toml` next to the `.venv`); `HZ_DEV`, `HZ_TEST`, `CI`, `PYTEST_CURRENT_TEST`, `PYTEST_XDIST_WORKER`,
  `TEST_WORKER_INDEX` or `PLAYWRIGHT_TEST_BASE_URL` is set; make (`MAKELEVEL`) or an npm script such as the Vite dev
  server (`npm_lifecycle_event`) started it; or the state folder isn't the user's default. Both switches are then
  disabled and say "Updates are managed by your source checkout." (or, for the other facts, that hz runs for
  development or tests). An installed wheel or uv tool install with the default state folder keeps the default on.
  `HEINZEL_AUTO_UPDATE_TEST=1` counts none of the facts; only the end-to-end test of the real flow sets it.
- The server asks for a newer stable hz release (GitHub) and newer releases of installed plugins (PyPI) every 30
  minutes, with up to 5 minutes of random jitter (the first check 1 to 5 minutes after start). hz and the plugins are
  asked apart: a GitHub or PyPI error about one keeps the other's news. GitHub is asked about hz's tag only for an
  installation from a release tag, at announce time and again right before installing; the privacy page lists every
  request.
- **Only old enough, stable, unyanked releases are announced.** A release's age is the last upload of any of its
  files to PyPI (a file added to an older release later makes it that new). hz counts once its release on PyPI is
  `auto_update_min_age_hours` old (default 6), a plugin once `auto_update_plugin_min_age_hours` old (default 24), so
  a broken or hijacked release can be withdrawn first; a release missing from PyPI or of unknown age counts as too
  new. The newest release that is old enough installs, and the next one when that is: a newer one that still waits
  never holds an older one back, or whatever releases several times a day would never arrive (amended 22 Dec). On the stable channel
  automatic updates restart hz at most every 12 hours, hz and plugins together (ADR 0137, amended 22 Dec). Pre-releases, GitHub drafts and
  yanked releases never count. The commit that hz's tag names is recorded when hz is announced. `hz system update` on the stable channel never moves onto a
  pre-release either, not even from one (this amends ADR 0006).
- **hz installs itself only once its release is accepted.** The release train judges every published release with
  an acceptance run and uploads the verdict as the release asset `acceptance.json` (`project`, `version`,
  `accepted`). A newer hz old enough to install but without that asset, or with one that does not say accepted for
  exactly this version, is held: the Updates pane says so (`core_held`) and `web.auto_update.acceptance` logs the
  check with its outcome. A verdict that can't be read counts as a failed check. Plugins still move. `hz system
  update` never asks, so a person can always install the release by hand.
- When something is newer and nothing is busy (no request that changes state is in flight, no daemon job holds the
  tick lock, no other installation change has its gate there), it opens a 30-second countdown. A request is in flight until its response body has been sent or
  dropped, so a streamed chat turn holds it off while it streams, and a streamed operation holds it in its own thread
  while it runs on after the browser left. `GET /api/auto-update` tells every window the plan and the seconds
  left; `POST /api/auto-update/postpone` moves the apply time 1 hour later, as often as wanted. Work that starts
  during the countdown cancels it until things are idle again.
- At the apply time the tag hz installs from is resolved again; if it names another commit than at announce time,
  nothing is installed. Then the private operation `system.apply-announced` (no CLI, MCP or REST head offers it)
  installs **exactly the announced versions** and nothing else:
  - It copies the uv tool folder (hz, every plugin, their dependencies and the receipt, not the continuity record)
    under the state folder, which must be on the same disk; the copy counts only once it is complete and renamed
    into place. Without a copy nothing is installed. Whether there is room for it is asked before anything is copied,
    half a copy is deleted, and the person reads in one sentence what is needed and what is free (amended 23 Dec).
  - It runs `uv tool install` with the receipt's own requirements and, as transient constraints, every distribution
    in the tool folder at its installed version (dependencies too), except `heinzel==X` and each announced
    `plugin==Y`. uv installs exactly these or fails before it changes anything. Only the announced packages are asked
    again and reinstalled (`--refresh-package`, `--reinstall-package`, never `--refresh` or `--reinstall`); a dependency the new versions need that isn't installed yet
    resolves only among uploads older than the plugins' minimum age (`--exclude-newer`, and hz's own age for hz).
    The constraints, and the resolver options uv records for this run in the receipt's `[tool.options]`
    (`exclude-newer`, `exclude-newer-package`), are taken out of the receipt again afterwards, exactly as added; the
    rest of the receipt stays as it was. An integration test runs this against real uv, offline, in temporary tool
    folders.
  - hz from a release tag is installed from the commit the tag named when it was announced, never the tag, and the
    receipt names the tag again afterwards, so later updates go on following release tags. Without a recorded
    commit (also for a plugins-only update, the installed commit), the update is made by hand.
  - **Plugins from git, a folder or a URL are never updated, refreshed or reinstalled automatically** (except
    those pinned to a tagged GitHub commit, ADR 0137), but they don't hold the rest: hz and the plugins from PyPI
    update around them. Each goes into uv exactly as installed: one
    from git at its installed commit (the receipt follows its branch or tag again afterwards), held at its version,
    never named for refresh or reinstall, so what is installed satisfies it and nothing is built. Afterwards its
    version, the hashes of all its files (`RECORD`) and its source (`direct_url.json`) must be exactly as before, or
    everything is put back. If a new hz doesn't fit the range such a plugin declares for `heinzel`, nothing is
    installed and one line says to update the plugin first. The Updates pane lists each of them with its own Update action (see the amendment at the end).
  - It verifies by reading the new environment's metadata, never by running it: exactly these versions, and hz from
    git at the recorded commit.
  - It starts the newly installed hz as a trial: `hz ui --port 0` with its own token, on a throwaway copy of the
    configuration and empty state, data, cache and log folders, with update checks off, deleted afterwards, so the
    live folders are never touched. Where the configuration shares its folder with state and data (macOS by default),
    only `*.toml`, `skills` and `workflows` are copied. It waits for `/api/lifecycle` to answer with the new version
    while the trial makes progress (its processor time grows): at most 10 minutes, and 2 minutes without any.
  - Only then is the change recorded (continuity, ADR 0108), the daemon handed over, and the server restarts in
    place. If the restart itself fails, the new version stays installed, the old one keeps running, and every window
    says to restart hz ui to finish. Windows reconnect without signing in and reload once the version changed, but
    not while a composer has unsent text or a turn runs: the window says "Reload to finish the update" and reloads
    by itself once they are idle.
- The server that applies the update never asks the service manager to restart itself, also when its own control
  channel does not answer: that would end its session, and every open window would be refused from then on. If a
  session is lost some other way, the native Mac app attaches again and hands the open page the new one, also in the
  background. A page that also holds a device key goes on with that one instead. The questions about updates move it
  there like any other refused read, for a hidden page asks nothing else, and the app's own check once a minute does
  the same: it is content only with the key that the page uses.
- **The desktop app follows.** An open page of the local app counts 30 seconds down and then asks the server to run
  `hz app install --restart`. It waits for `app_idle` (no chat answer, no install); a daemon job does not hold it off,
  because the app's restart leaves the daemon and the server running. It never starts over typing, unsent or unsaved
  text, an open dialog or terminal, sound, or a page in use in the built-in browser. Only this Mac's own workspace may
  ask the app about that last one, only while nothing else holds the restart, and no answer counts as in use. macOS
  lets a hidden page run for a few seconds every few minutes: a countdown under way survives that sleep, but it ends in
  a restart only on an answer asked for after the page woke.
  A page nobody could see for 30 seconds counts none down: that time was the countdown, and each wake is about 5 minutes
  apart. It restarts the app at once when nothing held it all that time; after work ends, 30 seconds count from there.
  From 10 minutes before a meeting starts or ends until its countdown is over or answered the restart waits, for the
  countdown and its Join button belong to the app. "On my way" is no such answer: that countdown goes on. hz decides
  this from the countdown it serves, not the page, and never later than 15 minutes after the start or end.
  When the window is in view as the page wakes, or someone moves the pointer, presses a key or focuses it, the full 30
  seconds with Cancel show again; behind a locked screen or in a hidden window it goes on. A refused restart is offered again after 10
  minutes, a cancelled one not before the next version.
- **An app that stays behind says why** (amended 23 Dec). On the Pro an answer was lost while hz restarted; the page
  waited for it without an end and never asked again, so the app stayed on its old version behind a locked screen. A
  read of the update facts now ends after 8 seconds by the clock and is made once more at once, and all a page needs for
  the restart fits into one wake. Only the app restarts itself, through its page or on its own: it knows what is open,
  and an unsent message or a text in a field does not outlast the app. hz itself never does. Every question says what
  holds the app; the log gives each reason when it first appears and then once a day. After three days, counted while the Mac is awake and hz runs, a message says it, with a button that
  updates the app: until the app has followed, or someone has read it once for this version of the app. A try that
  failed leaves the message there, with the reason.
- **The app asks by itself where no page of this Mac can** (amended 24 Dec: until then an app whose window showed
  another computer stayed old). While its window shows another computer's workspace, or none, the native Mac app asks
  this Mac's hz, with the session it attached with: every 5 minutes, and at once when its last window goes out of view,
  but never twice within 2 minutes, never while the Mac sleeps, and never so that hz is started for it. hz answers
  in one field, `may_restart`: automatic updates run here, the new app is downloaded, nobody cancelled its restart, and
  no work and no meeting of this Mac holds it. An hz without that field leaves everything as it was.
  - The app then restarts only if nobody sees any of its windows and nothing in it is in use, twice, 30 seconds apart.
    There is no countdown, for nobody would see it; whoever comes back within those seconds keeps the app. In use
    means: a sheet or dialog, a microphone or camera, music from the app's own player, a countdown that is up or a
    meeting of the shown workspace that starts or ends within 10 minutes, an answer to an invitation on its way, a
    download, a prompt not sent yet, a text from another app that waits for its composer, typing, or a page in use in
    the built-in browser: it plays, holds a text somebody wrote, or has the focus in a frame.
  - hz prepares the new app for a while before it asks the old one to quit. If somebody came back meanwhile, the app
    refuses that quit while a window is seen, or while what they left there is in use or not known yet; hz stops
    there: it waits for no quit any more, opens nothing, says once that the app is in use, and tries again later, as
    after every failed try. The app knows this one quit by its sender, the installer's
    osascript, and refuses it once, after its own request only. Cmd-Q, the Dock's Quit, a logout and a shutdown always
    end the app.
  - What the app can't find out counts as in use, with these exceptions, which count as not in use: a countdown that is
    switched off or whose calendar can't be read is no meeting; a microphone whose state macOS does not tell is no
    call; a page in the built-in browser that refuses the question holds no text, and a text inside a frame without the
    focus, or inside a component that hides its fields, stays unseen.
  - What is in use on the other computer's page only that page knows. The app asks it one question and gets one word
    back, in the same moment. The page is told nothing, gets no part of the app's bridge, and can only hold the restart
    off, never cause one. A page that does not answer (an older hz there, signed out, hanging) holds it off too, and so
    does one that could not sign in again by itself: the window must come back to it.
  - The app keeps the address of that workspace, never a key, for its next start within an hour, opens behind whatever
    is in front, and goes back there. A window that was closed stays closed.
- **The app is quit last.** The new app is downloaded and verified first, wherever the open one is. No countdown
  starts before it is here, or while it can't be had; the page says why. Then it is asked
  to quit, its processes must really have ended (for a moment they are closed by name but still in use), the bundle is
  swapped and the new app opens. Only an app hz has no record of and one with an interrupted install are quit before the
  installer runs, after the same download. An app this account may not replace is never quit, and `hz system doctor`
  says who must update it. The server counts each automatic attempt before it starts. One that asked the app to quit, or
  died without a word, lets the next start after 1 hour, then after 6 hours, then once a day (amended 22 Dec: it was
  none for that release, also when a busy Mac only needed longer for the app to quit). One that left
  the app alone, as a failed download, is repeated every 6 hours without an end. The reason is in the updater's log, in
  `hz system update` and in `hz system doctor`, until the app follows.
- **Rollback.** If uv fails, the metadata or the commit differ, or the trial start fails, nothing restarts. The tool
  folder itself is never replaced: first everything the update left moves aside, then each entry of the copy moves
  back into it, each an atomic rename. hz, every plugin and the receipt are byte for byte as they were, so the
  installation's continuity fingerprint (which binds the folder and the content in it) is the recorded one again,
  the standard app starts, and the daemon mutation completes with a handover to the same code, none left pending.
  One plain message says what happened. An update whose trial proved it broken (it ended by itself, or answered as
  another version) is never tried again, nor its hz with other plugins; a newer one is, and until then the plugins that
  fit the running hz go on updating without it (amended 22 Dec). **Slow is not broken** (amended 22 Dec): one that still runs at
  the end, makes no progress, was stopped by something else or lacked room, memory or time is tried again after an hour, from the
  second time in a row on once the computer is less busy (at most 12 hours later), and from the third on once a day,
  which the message says. How it ended, its exit code, seconds, processor time and the load are in the log, the
  state file and `hz system doctor`, with the type of its error and the calls inside hz (`module:line`); nothing the
  trial wrote is kept, for an error's words can hold anything. An error of the trial itself is no verdict: everything is
  put back, always. A trial whose updater is gone ends by itself and takes its folders along. A refusal by hz 0.9.99rc33 or
  older, which had 90 seconds and kept no reason, is forgotten once. Other failures try again no sooner than 6 hours
  later. An update that couldn't be downloaded (no server answered, and uv
  had not touched the tool folder) is tried again after 5 minutes, doubling with each one in a row up to 6 hours.
  A lock that another change of the installation holds is no failure: the update waits up to 20 seconds for it, then
  tries again after 5 minutes (amended 25 Dec).
  A remembered time that lies further ahead than it can counts as never (the last update, the next try, the last look,
  the app's daily try): the clock that wrote it was ahead, and nothing may wait for that (amended 22 Dec).
  Before anything is changed, uv is asked past its cache whether it finds every announced release (`uv pip compile`,
  which reads no environment), from a folder of its own: the index is the one of the person's or the computer's uv
  settings, as for the install, never that of a project hz was started in. PyPI keeps the page uv reads for up to 10 minutes, so a release can be announced before
  it can be installed: then nothing is changed, that is no failure, and it is tried after 5, 10 and 20 minutes, then
  every hour (amended 22 Dec).
  Meeting another installation change (its gate, or the update lock
  held past its wait) is not a failure: nothing was changed, no message is shown, and the update tries again 5
  minutes later. Only a change that has held the tool for 2 hours is reported as a failure, so a stale gate is named. **A copy left on disk goes back unless the
  installed hz is proven:** if the process died after taking it, during the install, or half way through putting it
  back, the background service, the next `hz ui` start (`system.recover-announced`, only while no other server holds
  the apply lock) or the next apply looks at the installed hz first. If a crash leaves hz unable to start at all,
  `uv tool install --reinstall heinzel` repairs it, so there may be another hz by then than the update left. One that
  starts and is proven (ADR 0108) stays, whichever version it is, and the copy goes (amended 23 Dec: the copy went
  back over it, without a word). Over one that can't be proven the copy goes back. While nobody can be asked, such as
  offline, an hz that is neither the copy's version nor the update's waits for the answer, for a day at most. If the
  update died while hz was out of the tool, nobody is left to look: then the standard installer takes the copy away
  together with the dead update's marker, once the new hz is verified. A background service that finished such a change and
  now has another hz in its place than it started from ends as soon as that one starts, so it runs what its jobs run.
- **An update by hand has the same way back** (amended 23 Dec). It takes the same copy, in the same place, before uv
  runs; before, uv that gave up half way left no hz at all. When uv fails after it changed something, for whatever
  reason, the old version is put back and uv tries again from there, after 1 and 5 seconds. If that fails too, or
  what it installed is not what was asked for or doesn't start, the old version goes back for good, the change is
  closed and the message says so: the services run on, and nothing is left to repair. A failure that changed nothing
  (versions that don't go together, no network) is reported as before and not repeated. With the state folder on
  another disk than hz there is no copy to put back by a rename: an update by hand then runs as it did before there
  was one, and says so; an automatic one changes nothing and gives that reason.
- **The next job does not wait for the compiler** (amended 23 Dec). uv installs sources only, and the daemon, its jobs
  and the web server each compiled them again at background priority: two minutes without a job on a busy Mac. So
  every change through uv, by hand or automatic, forward or back, compiles right afterwards what was compiled before
  it, and the modules that are new: beside the sources, and in the cache folder of the supervised web server where it
  keeps its own. Four processes do it before the comparison and the trial start, isolated and without
  site-packages, so nothing of the tool runs. Their list is a file, whole before they start, and they take only
  sources of the tool and end with hz: through a pipe it could be cut off by a kill, at a folder outside the tool.
  It is a head start and no condition: after 30 seconds, or on any
  failure, the update goes on and Python compiles the rest. uv's own `--compile-bytecode` would compile everything
  and leave an option in the receipt. A put-back from the copy needs none of it, for the copy has the compiled files.
- The plan (what is pending, the apply time, postponements, the last failure and its message, a refused update)
  lives in the server and is saved under the state folder, so it survives a restart.
- **A quiet app is quiet** (amended 23 Dec). Every window asked for the plan every two seconds, the Mac app for the
  update facts as well: 300 requests in five minutes, seen or not, most of what an idle page asked. Now hz says on the open
  notice stream (ADR 0041) when something of it changed, looking once a second, and the windows ask at once then. They
  ask every two seconds only while an update, a countdown or a restart is under way or a person asked for one in the last two
  minutes, otherwise every 30 seconds in view and every 60 hidden, and at once when the window comes into view or wakes. A
  window that did not hear hz say so on its stream asks every two seconds as before. One whose stream falls silent, as
  behind a proxy or on a lost network, does so too: hz gives a sign of life every 5 to 7 seconds, a window looks
  once a second whether the last is over 20 seconds old, and then asks at once. So no countdown passes unseen.
- **Two servers on one state folder.** Every change to the plan reads the state file, changes it and writes it back
  under an exclusive `flock` (`auto-update.lock`), so one server's postpone and another's dismissal both stay; no
  last writer wins. Applying takes a second lock (`auto-update-apply.lock`) held until the process is replaced; a
  server that can't take it leaves the update to the other and looks again an hour later.

### Consequences

- Good: one owner of the plan; the browser only shows it.
- Good: the installer's own guards (lifecycle scope, transient constraints, metadata checks, continuity) do the work;
  the automatic path only adds exact versions, the copy and the trial start.
- Bad: nothing updates while `hz ui` is not running; the launchd daemon alone does not update.
- Good: on by default, yet a developer's checkout, a test run or CI never updates itself.
- Bad: a version that passes the trial start but fails later in the restart itself (the trial ran the same command)
  has no automatic way back; the old server has already handed over. The trial makes this unlikely.
- Bad: the copy of the environment costs disk space and a few seconds per update.
- Bad: PyPI's file hashes are not passed to uv as `--require-hashes`: a uv tool install resolves dependencies anew
  and uv takes required hashes only for every requirement of a fully pinned set. uv still checks the hashes the
  index serves for each file it downloads; the minimum age and the exact versions are the defence here.
- Bad: a git-tag installation still runs the build backend of the commit it installs, the one recorded at announce
  time.
- Bad: a plugin from a folder whose source changed since it was installed can make uv rebuild it; the file check
  then puts everything back, and that update is made by hand.
- Bad: an update whose new version needs a newer dependency than the installed one can't apply automatically; it
  fails before installing, says so, and is made by hand.
- Bad: a second server on the same state folder that didn't apply keeps running the old version until it restarts.
- Bad: while another computer's workspace stays in view all day, or the hz there is older, the Mac app stays old. The log
  says why, and after three days so does a message.

### Confirmation

Unit tests of the scheduler fail when a countdown opens while busy, a postpone does not move the apply time by an
hour, a failure other than a download retries sooner than 6 hours, a failed trial start restarts, a slow one is
refused, a put-back replaces the tool folder or
leaves the continuity record unmatched or a handover pending, an interrupted put-back isn't finished, uv is asked for
anything but exact versions for every installed distribution, `--refresh` or a missing `--exclude-newer` is passed,
a plugin from git, a folder or a URL is refreshed, reinstalled or changed by an update or a put-back, or holds the
rest, a new hz outside such a plugin's declared range installs anything, a tag rather than its recorded commit is installed, a copy left
by a killed process isn't put back over an hz that can't be proven, or goes back over one that is, a partial copy is, an installed hz runs before it is verified, a moved tag
installs anything, a release's age isn't its last upload to PyPI,
the trial start writes to a live folder, the default is off, update checks off still checks, a release younger than
its minimum age, a pre-release or one of unknown age is announced, other versions than announced or a moved tag are
kept, two servers lose each other's changes or both apply, any one development fact leaves updates on, or a faked
installed run counts as development. An integration test fails when a streamed turn stops counting as work before
its stream or its operation has ended. Swift probes
on a clock of the test fail when the app asks its hz more often than every 2 minutes or while the Mac sleeps, attaches to
an hz that does not run, sends its key to another computer, restarts seen, in use, or on a page's silence, or closes on
the installer's quit in front of somebody who came back, or refuses anybody else's. Vitest
covers both switches, live save and the disabled state with its line. An end-to-end test with a fake newer release,
run with `HEINZEL_AUTO_UPDATE_TEST=1`, checks in a real browser that both switches show each other's change, then the
countdown, postpone, trial start and apply.

**Amendment: a person can update a plugin from a local checkout or folder.**

Leaving these plugins alone is for *automatic* updates only. `hz system plugin refresh DISTRIBUTION` (CLI, MCP over
stdio, and the Updates pane's per-plugin Update button on the web head; never the unauthenticated REST head, like
`add` and `remove`) updates one on a person's request. It never runs from the schedule, and `hz system update` still
leaves them as they are.

- **A git checkout on this machine** (a plugin added from a local repository): the checkout is fetched and
  fast-forwarded only when its tracked files are clean, HEAD is on a branch, and that branch tracks a remote branch.
  Otherwise nothing changes and the answer gives the reason and the fix (uncommitted changes, detached HEAD, no
  remote branch, a diverged branch, a failed fetch, a missing checkout). Then the plugin is installed again from the
  new HEAD commit through the same path as `hz system plugin add` (uv, the daemon mutation scope and its
  verification). If HEAD is the commit already installed, nothing is installed.
- **A folder**: installed again as it is through the path of `hz system plugin develop`. An editable install, a
  missing folder or one without `pyproject.toml` is refused with the reason.
- **Other sources** (a repository on the network, a link, the index) are refused with the command that moves them.
- `--preview` (the web head's first request) changes nothing and says whether the update would run; the Updates pane
  shows the reason and the fix instead of a button when it would not. A failed install leaves the previous one in
  place, as for `add`.

## More Information

Implementing pull requests:

| Pull request | What it builds |
| --- | --- |
| #452 | setting (on by default), switches, development facts, scheduler, minimum age, exact versions, trial start, environment copy and rollback, locks, endpoints, popup, tests |
