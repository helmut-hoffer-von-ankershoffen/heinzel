# Heinzelmännchen for macOS, iPhone and iPad

The Apple apps use a SwiftUI shell and WebKit to display the Heinzel workspace that every other head shows. On a Mac this is the desktop app; Linux has the [Electron one](../desktop/README.md). The Mac attaches to its local `hz` service. iPhone and iPad connect to an existing Heinzel host.

Open `Heinzel.xcodeproj` in Xcode, select the **Heinzel** scheme and run on **My Mac**, an iPhone simulator, or an iPad simulator. macOS 15 and iOS/iPadOS 18 are the deployment targets.
The build also requires Node.js with `stripTypeScriptTypes` support (Node.js 22.13 or newer) to generate the widget artwork from the shared web source.

- On macOS, install the matching `hz` CLI first. Leaving **This Mac**, selecting a remote workspace, and quitting the Swift app all leave the local workspace running. Returning to **This Mac** reuses its verified session while it is healthy. Sharing is controlled independently.
  When testing a Debug build against a checkout, set `HZ_SPIKE_CLI` to the absolute path of that checkout's `hz` executable after running `make web-build`.
- On iPhone and iPad, the app opens the workspace used last by itself, or the one a tapped notification belongs to. One that does not answer says so in its place and goes on trying. The list of workspaces shows by itself only when there is none to open: nothing known yet, several and none used, or the last one was signed out or removed, and then it says so. With more than one workspace it is one tap away, at the top of the page. Choose **Add Workspace** to paste a private sign-in URL. A known workspace that needs a fresh sign-in opens the same private-link field. See [private web sharing](../docs/PRIVATE_WEB_SHARING.md).
- Run `apple/scripts/package-macos` to build a local arm64 archive. Its version is Heinzel's version in `pyproject.toml`; a `VERSION` argument must equal it. The managed install and update commands require the official version-matched, attested release assets.

`hz app install` and every update install this app on a Mac, also in place of the Electron app of an earlier version ([ADR 0147](../docs/adr/0147-use-a-swift-shell-for-apple-workspaces.md)).

Before downgrading to an `hz` version from before Swift desktop support, run `hz app uninstall` with the current CLI.
Older CLI versions cannot read the Swift install receipt; do not edit or delete it to force a downgrade.

The start screen and Connection sheet show the same workspace list with the server version last reported by each workspace. A new workspace shows **Version unknown**. It is one list with each machine once. On the Mac, this Mac comes first under its computer name, marked **This Mac**, and the same machine is not listed again under its private address; the other workspaces follow by name. A workspace synced through iCloud Keychain shows a small iCloud mark after its name. Each row has one health mark on the left (not a button) and one status in words, the same words VoiceOver reads: **Connected**, **Reconnecting…**, **Paused** or **Waiting for network** for the workspace you are in (tinted and selected); **Checking…**, **Online**, **Online · Sign in**, **Not reachable**, **Service unavailable**, **Access denied**, **Check address**, **Certificate problem**, **No network** or **Connecting…** for the others; **Not running** or **Running** for this Mac. The checkmark appears only when the workspace is verifiably connected. A workspace whose sign-in, access, address or certificate failed is no longer the one you are in. Select a row to try it now, also when it is not reachable; **Check address** asks for a new link. Heinzel checks the destination before switching, so a failed switch leaves the current workspace and draft open. On iPhone, open the navigation drawer and choose **Workspaces** beside **Settings** in the profile menu. Beside a row there is at most one action: the sign-out button for the connected workspace (it returns to the picker and keeps its entry), pause or play while it reconnects, and the minus button to remove any other workspace. Long-press or right-click a reconnecting or paused row to disconnect or remove it. Removing an iCloud workspace removes it from all your devices; it returns if that Mac still shares its sign-in. The four indicators show Internet reachability, notification permission, system audio availability and iCloud Keychain access. Open the app version and info button to turn the same surface over. Information shows the app build, location, operating system and device checks. When connected, it also shows the backend version, reported process uptime and observed IP addresses when available. Back restores the directory. Reduce Motion makes this change immediate.

**Out of reach.** When the open workspace cannot be reached, its page stays with what it showed last and with what is being written in it. A line under it says **Offline**, since when, and **reconnecting…**; tap it for Workspace Connection. The page goes on by itself when the workspace answers. Only a workspace that refuses this device, or another one at that address, gives way to the list.

**Computer readings across workspaces.** With the System Resources plugin, the footer pane and the Today card **Computer resources** swipe through every listed workspace: iCloud ones and ones you added. This Mac shows first. Swipe, use the dots or arrows, or press Left and Right. The app reads another workspace only while its slide shows, with the sign-in it already holds, and gives up after a few seconds: **Not reachable right now**, **Open this workspace once to sign in** or **No readings** (an older Heinzel, or no plugin). Only this Mac's own page and pages of iCloud workspaces get the list; a workspace you added by link sees only itself. With one workspace there is nothing to swipe: the pane and card look as before. iCloud is not needed; without it, this Mac lists itself and the workspaces you added. A browser and the Electron app show the current computer alone.

On a Mac signed for the same Apple Developer team as the iPhone app, **Sync Sign-in with iCloud** is on by default in the local workspace’s Connection pane. The Mac publishes its current sign-in through iCloud Keychain when private Tailscale sharing is ready. Select the workspace on your other devices to use its synced sign-in. If an already selected workspace is waiting for sign-in, Heinzel tries once when its iCloud credential arrives. This requires the same Apple Account and iCloud Keychain on those devices.

The Mac keeps the synced sign-in while private sharing is temporarily not ready. It removes and revokes it only when you switch iCloud sync off or switch private sharing off; a changed sharing address replaces it. While a sign-in is synced from this Mac, the app registers itself to open at login, and switching sync off removes the login item that sync added. If you turn that item off in System Settings, the app does not turn it on again.

On iPhone, touch and hold the connected row in Workspaces for **Share Workspace Link** and **Connection Help**. On Mac, use the Share icon in Workspace Connection. Builds with `HEINZEL_HTTPS_LINKS=YES` share a `https://heinzel.team/open/#server=…` Universal Link. Other builds share a `heinzel://connect?server=…` link. A new device signs in separately using the host's session link.

In the local Mac app, turn on private sharing and choose **Copy app link** in the sharing pane. Recipients can open the custom-scheme link in the installed app and paste their private sign-in link.

The Swift shell uses the same title-bar layout and Browser panel as Electron. The Browser panel uses a separate WebKit session. The browser uses an authenticated loopback HTTPS proxy with public-only DNS resolution and no direct fallback. The guest enables WebKit Lockdown Mode to disable peer connections. Mac, iPhone simulator, and iPad simulator probes confirmed that public HTTPS works through the proxy, loopback HTTP and WebRTC STUN are blocked, and closing the proxy stops public navigation. Lockdown Mode may limit some websites. See [ADR 0140](../docs/adr/0140-isolate-sidebar-browser-content-in-the-desktop.md).

Add **Your Heinzels**, **Write to a Heinzel**, **One Heinzel**, **Who Needs You**, **Heinzel Picker** or **Workspace** from the **Heinzelmännchen** entry in the widget gallery. The cards put who waits for you first and say for what: what hz asks you, else the question the Heinzel asked, else what it does, else what was said last. A tap on a Heinzel opens its chat; a small card opens the chat of the one it shows. Hold **One Heinzel** and choose **Edit Widget** to pin a Heinzel; until then it shows the one that needs you most. A state older than five minutes carries its time ("as of 08:12"), and after 24 hours the card is empty. On the iPhone and iPad Lock Screen, add **Who Needs You** (how many wait and who, never a word of a chat), **Write to a Heinzel**, **Workspace** or **Connection Help**. `uv run python tests/apple_widget_gallery.py OUT` draws every card in every size and state without a simulator. In Shortcuts, use **Open Workspace**, **Open Connection Help**, or **Ask Heinzel**, including with the Action Button on supported iPhones. **Ask Heinzel** opens Write to a Heinzel: enter your message and tap **Send**.

**From my Heinzels** shows what a Heinzel made for you: a number, a chart, a list, a countdown, days, a picture. Add it once to the Home Screen, the Lock Screen or the Mac’s desktop and pick a card, or **Let my Heinzels choose**; from then on a Heinzel can make and change what stands there without a new app.

- hz sends data only: a finished tree of parts (`apple/Shared/HeinzelCard.swift`). The app checks all of it again, draws it and runs nothing. An unknown part shows its own words or the note “Update the app to see all of this”.
- A face has at most 100 parts in 5 levels, no list or grid inside another, and only small things inside a button or link. With that every random card in the tests stays far below the memory a widget gets.
- The last good card stays when hz cannot be reached, with its age. A card that was taken away says so. On iPhone and iPad the widget renews the credential it reads with by itself (`WidgetRenewal.swift`, hz’s `widget-renew`): for three days at a time, and never past the 14th day after the app was last opened. From three days before that it says “Open Heinzel to keep this up to date”. Each time the app is opened, its page gives a new credential, which ends the one before.
- Private parts are left out on the Lock Screen, on a resting screen, in StandBy and in a car, and end a day after hz was last heard. With them go the face’s own colours, which could tell what the part does not. Beside a locked iPhone, the Today view follows the person’s own setting (**Settings → Face ID & Passcode → Allow Access When Locked**).
- A button only changes the card’s own small memory in hz. On iPhone and iPad the app signs the press with the device’s action key ([ADR 0181](../docs/adr/0181-a-paired-devices-action-key-signs-background-actions.md)); a Mac’s widget has no network, so it asks the running app, which also fetches its cards. A press that did not arrive shows **Not counted** and is never sent later by itself.
- A tap on an address hands the app a mark, not the address; the app opens only what the card it keeps really has.

Draw every sample card without a simulator (one sheet each, light, dark, tinted and Lock Screen): build `apple/tests/HeinzelCardDrawing.swift` with the model and view files as `tests/integration/apple_heinzel_card_test.py` does, then run `cards sheet apple/tests/fixtures/heinzel-cards OUT`.

**Places you name** ([ADR 0264](../docs/adr/0264-a-task-runs-on-a-schedule-or-on-a-trigger-that-hz-checks-without-ai.md)): a Heinzel can wake when you come home, leave work or cross any other distance around a place you named. The app keeps the exact middle of each place on this device alone and tells hz only on which side of a line you are, when you crossed it, and where you are to about a kilometre.

- hz names places and lines by ids. An iPhone or iPad has the system watch the 20 nearest lines of all its workspaces (`PlaceWatch.swift`); a Mac measures about every five minutes, on battery about every fifteen, and takes a crossing only from two looks that agree.
- After you named the first place the app asks once for **Always**. Without it, crossings are noticed only while the app is open, and one found on opening is marked as late.
- Crossings wait on the device, up to 200, until hz has them. A place you forget goes with its lines at once and with its middle after a day, for Undo; signing out of a workspace removes all of it.
- A place can also come to a workspace with a Heinzel that moves there ([ADR 0267](../docs/adr/0267-the-places-its-triggers-use-move-with-a-heinzel.md)). It has no `asked`, so the app takes hz's point as its middle and measures none until you say there that you are at that place.
- To try it in a simulator without hz: run `python3 apple/tests/places_stand_in.py 8931`, launch a Debug build with `-HeinzelDemoPlaces http://127.0.0.1:8931`, set the simulator to Lisbon (`xcrun simctl location DEVICE set 38.72231,-9.13934`), then `curl -X POST http://127.0.0.1:8931/here/lisbon`. Move it to Porto and read `http://127.0.0.1:8931/`. A simulator shows neither the battery it costs nor how late a real phone notices a line.

**Live Activities** on iPhone and iPad ([ADR 0182](../docs/adr/0182-live-activities-show-the-next-meeting-and-a-heinzel-at-work-sealed.md))
include the meeting countdown and a card for work. Turn the work card off in **Workspaces → Live Activities for work**.
It needs a signed-in workspace with widgets enabled and Live Activities allowed by the system.

Send a message while the workspace is open. Once the app verifies the receipt, **Message received** can appear
straight away, even in a brand-new chat. **Working** means the workspace confirmed a running turn.
Other work needs two checks at least 20 seconds apart, normally 45 seconds apart. The clock starts at the first
confirmed work. Several working Heinzels share a card. It shows no names, portraits or messages. Tap to open
the selected chat in its own workspace, even before the next widget refresh. The app removes the card when
it learns work has stopped.
When the selected chat needs you, **Waiting for you** stays ahead of other ongoing work. Choose **Open chat** to see
what it needs. Waiting can stay for up to 15 minutes while the workspace keeps confirming that status.

On leaving the app, the clock gives way to the time of the last check. The app asks again then and when iOS
delivers a background push from that workspace. After 90 seconds without confirmation the card says
**Update needed** and offers **Open workspaces**. It may stay that way until the app wakes and removes it. No new card starts while the app
is suspended. Locking before receipt is verified can therefore leave you without a card. Updates while locked
depend on iOS giving the app time to run. The relay cannot yet start or update a Live Activity.

For Debug examples, launch with `-HeinzelDemoActivity meeting` or `work`. Add `-HeinzelDemoPhase now`, `generic`,
`done`, `waiting` or `end` for another state, and `-HeinzelDemoStartIn 60` to schedule the start on iOS 26 or newer.

On Mac, the Heinzel in the menu bar has a large window and a short menu.

**Quick Chat** opens from any app with ⌥ Space while Heinzel is running. Change the shortcut or turn it off in
**Settings → Quick Chat shortcut**. Choose **Record Shortcut…**, then press a key with Command, Option or Control.
Escape cancels. A reserved or unavailable combination leaves the previous shortcut active. **Restore ⌥Space**
returns to the default. The window names the workspace. Click the recipient to see up to five recent chats on that workspace.
Type or use your Mac's Dictation shortcut in the focused field. Return sends, Shift-Return adds a line and
Escape closes the window. Opening Quick Chat again focuses the field.

When the selected chat accepts pictures, choose an area or one window. Review the preview and destination,
or remove the picture before sending. Capture alone sends nothing. Changing recipient removes the preview.
Send uploads the picture to the selected workspace before posting the message. Once the upload is confirmed,
a saved retry uses the same file and message identifiers. It keeps no screenshot in the local retry file.

**Click the icon** for the window: 1000 pt wide with three columns on a normal screen. At the left, **Chat with** names the Heinzel your message goes to (its portrait, name and state; click to choose another, or click a row of the list below), then the message field (Return sends, Shift-Return adds a line, Escape closes), **Needs you** and the Heinzels. A check-in schedule a Heinzel proposes, and a countdown message waiting for your approval, show under **Needs you** with Approve and Not now; a question a Heinzel asks stays in its chat. In the middle, the meeting now or next and the one after it (room and place first, a big Join, who accepted, "Open in Google Calendar"), and your day or week. At the right, one section for each plugin widget that offers one (the world clock, the weather). The middle and right columns are one page of the workspace in one web view, so they need the workspace on Heinzel 0.9.73 or later (an older one shows its calendar pane). Under 1040 pt of screen width, or with no plugin section on, the window has two columns (760 pt); under 800 pt it has one (440 pt). It is one solid surface in the Mac's light or dark appearance. While the countdown window is put away, a row under the header shows its time and **Show countdown window**.

| Key | Does |
| --- | --- |
| ⌘O, or a click on the Heinzel at the top left | Open Heinzel (the main window) |
| ⌘G | Open the shown day or week in Google Calendar |
| ⌘, | Settings |
| Return, Shift-Return, Escape | Send, new line, close |

**Right-click the icon** (also Control-click or a two-finger tap) for the menu: Open Heinzel with the state of the workspace, the workspaces, Add or remove workspaces…, Settings… and Quit Heinzel. If a right click does nothing on some macOS version, Settings is also in the window's header.

**Settings** (one window; ⌘, or the menu or the Dock menu) holds the icon in the menu bar, the time beside the icon, the order and switches of the window's sections (drag a row, or use Move Up and Move Down), the global shortcut that opens the window (⌥Space by default; you can change it or turn it off), starting Heinzel at login, and **Open Workspace Settings…** for the workspace's own settings. It works while the workspace is offline. The window fits above the Dock (at most 760 pt tall) and its content scrolls; its footer shows the app's version and, for this Mac's workspace while connected, the workspace's version. While the menu bar item is on, closing the window keeps Heinzel running without a Dock icon.

**Getting a hidden icon back.** Hiding the icon asks first; Heinzel then shows in the Dock. Right-click Heinzel in the Dock and choose **Show Icon in Menu Bar**, or open Settings (⌘,) and switch it on, or choose Heinzelmännchen > **Show Icon in Menu Bar**. Starting Heinzel from Finder with the icon hidden opens Settings once with the switch marked. From Terminal:

```sh
defaults write team.heinzel.apple showMenuBarStatusItem -bool true
```

If the running app does not pick that up at once, open Heinzel again.

**The window's calendar and widgets column** is never left blank. If the page says it is ready but draws nothing, does not answer, or its web process ends, Heinzel loads it again once. After that the column shows the reason, with **Try again** and **Open Heinzel**. Every step is in the system log: the phases, the address without its token, load errors and HTTP status, process ends, and the column's size next to the page's content height. To send them:

```sh
log show --last 2h --style compact --predicate 'subsystem == "team.heinzel.apple" AND category == "menubar-page"'
```

On Mac, the app starts and signs in to its local workspace automatically. When the local workspace is not running, is older than the app, or the installer still holds it, the app starts or restarts it itself (`hz ui attach`, then `hz ui restart` for a stale or unresponsive one), shows each attempt and the wait before the next on the start screen, and after 8 attempts names the exact cause. It never needs `hz app install --restart`. When hz here is updated, the app follows by itself while nobody sees or uses it, also with another computer in its window ([ADR 0116](../docs/adr/0116-automatic-updates-are-scheduled-by-the-running-app-server.md)), and comes back to that computer. To open a remote workspace, choose **Heinzelmännchen → Workspaces…** or open the profile menu and select **Workspaces…** below Settings, then select the workspace. The activity widgets show the local workspace while the app is running. Shared widget data requires an app and extension signed by the same Apple Developer team. For a signed local package, run `HEINZEL_MAC_SIGNING_TEAM=TEAM_ID apple/scripts/package-macos VERSION`. The teamless package supports the workspace and help launchers.

For an iCloud-enabled Mac development package, also set `HEINZEL_ICLOUD_SIGN_IN=YES`, `HEINZEL_MAC_PROFILE` to the installed app profile specifier, and `HEINZEL_MAC_WIDGET_PROFILE` to the separate installed widget profile specifier. The build uses an Apple Development signing identity and requires profiles for the target Mac and corresponding bundle identifiers. Before promoting the package, the script checks both extracted products against
their signing team, profile, certificate, bundle identifier and required entitlements.

### Heinzel Dev: build, install and launch in one command

`make mac-dev` builds the Mac app in Debug, installs it as `~/Applications/Heinzel Dev.app` beside the released app, quits the previous dev instance and launches the new one. It runs no tests. The derived data is kept per checkout under `~/Library/Caches/heinzel-mac-dev`, so the next build compiles only what changed.

```sh
make mac-dev                                  # this checkout, showing this Mac's installed hz
make mac-dev WORKTREE=../another-checkout     # build another checkout; nothing is written into it
make mac-dev BACKEND=dev                      # the checkout's own `hz ui serve`, in its own HOME, on port 8757
make mac-dev WEB=vite                         # pages from the checkout's Vite dev server: web changes hot-reload
apple/scripts/mac-dev status                  # what is installed and running
apple/scripts/mac-dev stop                    # quit the dev app and end the dev hz and Vite it started
```

Heinzel Dev has its own bundle identifier, `team.heinzel.apple.dev`, so its settings, web data and privacy grants are separate from the released app's, and a blue Heinzel in the menu bar. It is signed with this Mac's Apple Development certificate when the keychain has one, and ad hoc otherwise; the last line of the output says which. It has no widgets, Share or notification extension, no push, no iCloud sign-in and no `heinzel://` links, and its global shortcut starts switched off. It shares the sound albums and prompt drafts in `~/Library/Application Support` with the released app. macOS asks once whether Heinzel Dev may find devices on the local network; the local workspace works either way.

The dev app never runs the installed `hz`. It runs a stand-in inside its bundle that answers only `ui attach`: with the default `BACKEND=live` the stand-in reads `hz ui status` and `hz ui open --no-browser`, so it never installs, starts, restarts or updates the installed service; with `BACKEND=dev` it names the checkout's own server, which needs `uv sync` and `make web-build` in that checkout. When the backend is not ready the start screen says so instead of starting it.

### Managed Mac release signing

The release administrator configures the GitHub environment `macos-developer-id` with required reviewers and deployment restricted to the protected `main` branch. The normal Release tag workflow calls Publish from `main`. Only the protected-main Release tag workflow can enter signing. GitHub evaluates environment restrictions against the caller’s ref. [Deployment rules](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments) · [Reusable workflow context](https://docs.github.com/en/actions/reference/workflows-and-actions/reusing-workflow-configurations)

Keep the Developer ID Application P12, its password and the Apple notary P8 exclusively in that environment as `HEINZEL_MAC_CERTIFICATE_B64`, `HEINZEL_MAC_CERTIFICATE_PASSWORD` and `HEINZEL_MAC_NOTARY_KEY_B64`. Set environment variables `HEINZEL_MAC_SIGNING_TEAM`, `HEINZEL_MAC_NOTARY_KEY_ID` and `HEINZEL_MAC_NOTARY_ISSUER`. Core forwards the three named secrets to the protected job. [Environment secrets in reusable workflows](https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows)

iCloud sign-in in the released app needs two Developer ID provisioning profiles, one for `team.heinzel.apple` and one for `team.heinzel.apple.widgets`, created for the Developer ID Application certificate. Store them base64-encoded as `HEINZEL_MAC_APP_PROFILE_B64` and `HEINZEL_MAC_WIDGET_PROFILE_B64` in the same environment. With both, the signer installs them, builds with `HEINZEL_ICLOUD_SIGN_IN=YES` and checks the extracted app against them. Without them, iCloud sign-in stays off, the job warns, and the app's Connection Help says the build is not signed for iCloud Keychain.

For a release managed by the chain, its immutable pre-merge receipt supplies the candidate run ID. For a release without that receipt, the release administrator records its independently approved first-attempt CI run ID in the repository variable `HEINZEL_MAC_CANDIDATE_RUN` before release. The unprivileged admission verifies the unique merged release PR, matching candidate and squash trees and parents, the complete original CI run and tested checkout, and completion before merge. Reused archives must come from that approved run and match their GitHub ZIP digests. Rebuilds still require the candidate receipt. Before approving the environment, match the candidate to the tag and the successful promotion or fallback builds. Retain the signer job summary with the notary submission ID, archive SHA-256 and extracted host/widget checks. After publication, compare the attested archive hash and exercise the installed widget against the same app, including saved Watch with networking disconnected.

In notification settings, choose **Notify me on this device**. Heinzel confirms the workspace and asks for system permission. Notifications come from the connected workspace while the app is open. Tapping an alert opens the notice when its workspace is connected. On iPhone and iPad, keep Heinzel active to receive new notices.

### Push notifications (preview, ADR 0176)

Builds with `HEINZEL_PUSH=YES` offer **Push to this device** in Settings > Notifications while the workspace has the
preview feature `push_notices`. The app makes this device's key pair once (Keychain group `team.heinzel.push`, never
synced), gets an APNs token and the page registers both over its paired connection. Pushes are end-to-end encrypted;
the `HeinzelNotificationService` extension opens them on iPhone and iPad, and the Mac app opens them itself while it
runs. Reply, Approve and Reject require unlock and open the app: Reply sends its text into that chat, Approve and
Reject open the review. Only TestFlight and App Store builds receive pushes: the APNs key is Production-only.

The app embeds the extension on iOS and is signed with `Shared/PushActivity.entitlements` (`aps-environment`, the
push keychain group) and the `remote-notification` background mode, which clears notices seen elsewhere. The
iCloud-capable Mac app adds `com.apple.developer.aps-environment` and the push group in `App/MacCloudSignIn.entitlements`;
the Mac verifiers require both. Nothing is pushed until the workspace switches on `push_notices` and the relay is live.
Create the App IDs, the Push capability and the App Store profiles with `scripts/apple_push_profiles.py`, then refresh
the Developer ID profiles with `scripts/apple_devid_profiles.py`.

### One AI key on several Macs

`App/SharedKeys.swift` hands an AI's key to the person's other Macs through iCloud Keychain (ADR 0212). It needs the
iCloud-capable Mac app: `App/MacCloudSignIn.entitlements` adds the Keychain group `team.heinzel.ai-key`, the Mac verifiers
require it, and no extension, iPhone app or Heinzel Dev has it. `tests/SharedKeysTests.swift` runs it on made-up Macs;
real ones need a signed build on each and a made-up key.

### Share extension provisioning (Send to Heinzel)

`scripts/apple_push_profiles.py OUT --only team.heinzel.apple.share` registers the App ID, switches App Groups on and
makes its App Store profile; `scripts/apple_devid_profiles.py OUT --only team.heinzel.apple.share` makes its Developer
ID profile. Assigning `group.team.heinzel.apple.activity` to the App ID is manual (developer account). The secrets are
`HEINZEL_IOS_SHARE_PROFILE_B64` and `HEINZEL_MAC_SHARE_PROFILE_B64`.

The target `HeinzelShare` (`apple/Share`) takes one link or text; files, PDFs and images are refused. Debug builds
embed it. Signed Release builds leave it out while `apple/distribution/ShareExtension.xcconfig` says
`HEINZEL_SHARE_IN_RELEASE = NO`: it is then neither signed nor embedded, and the verifiers don't ask for it. To ship it:

1. Assign the app group to the App ID in the developer account.
2. Regenerate both share profiles with the two scripts above and store the two secrets.
3. Pass `HEINZEL_MAC_SHARE_PROFILE_B64` to the Mac signer: `release-tag.yml`, `publish.yml` and the named list in
   `tests/unit/macos_signer_admission_test.py` (the packaging scripts already take it; iOS passes its secret already).
4. Set `HEINZEL_SHARE_IN_RELEASE = YES` in that file.

With YES the verifiers require the extension (`Share/Info.plist`, `Share/Share.entitlements`, embedded without a
platform filter; on Mac `Share/MacShareCloud.entitlements`, sandboxed with network client access). The Mac Services
entry is in `App/Info.plist` regardless of the switch; it refuses while the workspace's hz has `share_to_heinzel` off.

### Meeting countdown

On for everybody. **Meeting countdown** in Settings, You, under the same heading as its other choices, switches it off
(`[hz] attention_countdown`); hz reads it afresh, so no restart is needed. A calendar must be connected, else nothing
shows. While an app reads the countdown, hz gives no calendar reminder beside it; with only a browser open, or 2.5
minutes after the last app stopped asking, the reminders come as set.

- **Mac:** the window and the menu bar time need the local or selected workspace open in the app. The app asks hz,
  without a credential, whether the countdown is on (404 off, 401 on). Only then the paired page issues the widget
  read credential, which the app keeps in memory.
- **iPhone:** the countdown is read with the widgets' credential (a signed build and an https workspace), on
  foreground, on each poll, on leaving the app and on a background push. Without a relay it can lag until the app
  runs. With iCloud sign-in the app automatically enrolls each installation separately on the Mac. The extension
  receives only a short-lived widget credential. Renewing or removing one device's widgets leaves other devices
  alone. The shared sign-in still works for the countdown on older Macs. Signing out,
  removing the workspace, or an answer of hz that this phone is no longer paired (401 or 403) ends the countdown at
  once: the Lock Screen card, planned and shown reminders, the widgets' data and the kept copy. No answer, or a 503,
  changes nothing. Pushes end too: the device forgets its push key for the workspace, so it can open none any more, and
  hz is told to forget its address, later if there is no network now. Signing in again brings them back.
- **Buttons** are signed with the device's action key (ADR 0181). While the countdown is on, a paired page asks
  the app for the key alone (bridge action `key`) and registers it with its paired device token: no push build,
  `push_notices`, notification permission, APNs token or **Push to this device** is needed, and nothing goes to the
  push relay. The key carries only the countdown scope (`attention`, and `share.send` while sharing is on), never a
  notice scope. The page adds that it may tell of the places the person named (`places`), which hz gives while **Places
  you name** is on and one is named, also with the countdown off. It ends with the paired device, after 30 days unused, or when nothing it may do is left switched on. It
  needs the build's push keychain group; a build without it shows the countdown but cannot answer it. The Mac window
  works out before any click whether it can answer. While the page has not registered the key yet it says
  "Getting ready to answer…"; if the key is still missing after a few seconds, or hz refuses it (401 or 403), one
  line and a **Reload workspace** button replace the buttons. A build without the push keychain group says so and
  has no button. Choices that only affect this Mac work at once without a key and stay in effect for that countdown: the sound icon (it appears only where
  this Mac sounds, before a meeting, or where a key lets hz silence the iPhone; without a key the line says
  "Muted on this Mac only."), Meeting ended, Hide for now and Hide for this meeting. hz is told too where a key
  exists. Choices that need hz (running late, can't attend, stay longer, send) stay blocked until it can answer.
- **Wording:** the window's first line leaves out what the second line names ("5 minutes left here." above
  "Next: Test 2 · 14:30"); the notification, push and the small done pill keep the full sentence. The small line
  under the buttons goes after 8 seconds or when the countdown changes. In a meeting with a next one, the first
  late minute moves the window to the middle of the screen and rings once on this Mac (not when muted, quiet,
  skipped, done, in a call or with the Mac locked); the iPhone keeps its tap.
- **Mac window, size and place:** the Heinzel grows with the minutes. Quiet, going and the done pill show the bust (22
  pt). 5 minutes before: the full body, small (56 pt, grown window). 2 minutes: bigger (96 pt, at the top, hand
  raised). From 1 minute before, in the middle of the screen in free and meet-follow modes (180 pt, the body above the
  timer and text, wiggling and hopping unless Reduce Motion is on; worried from the time on). A meeting with nothing
  after it stays at the top with a 120 pt body and no worried face.
- **Whose Heinzel:** the person's own personal Heinzel as styled in Settings. The drawing is the web app's
  (`HeinzelArtwork.js`, made into the app by the build, drawn with JavaScriptCore and the system's SVG reader and kept
  as bitmaps). Name and look come from hz's widget snapshot (version 2) with the credential the countdown already
  holds: the Heinzel named like the countdown's speaker, else the first one created. Read once per countdown and every
  5 minutes. Without a look, an old hz or a failed read: the default look and hz's speaker name; without the script:
  the small drawn head. A hat or shirt left on "theme default" is drawn in the default colours.
- **Which buttons:** hz decides them (`services/core/_attention_choices.py`): which acts, their order, the one filled
  button and what is behind **…**, served as `choices` with the countdown and with the meeting cards. The Mac window, the
  menu bar page, the web cards, the Live Activity and the notifications only draw them, with the same words
  (`AttentionWords`, `calendar.act.*`). An act or word this app does not know is left out; for an hz without `choices` the
  row comes from its `can`. In order: Join (a quiet struck-through camera when there is no link), On my way, Running late,
  Stay longer; behind **…** Meeting ended, Decline, Mute, Hide. Filled is On my way before a meeting in a room or at
  an address, Join before a call, Meeting ended with nothing after.
- **On my way:** one click, no question, nothing is sent. The running meeting counts as ended; no sound, push, red or
  worried face follows on any device. It shows place and start, says once that it has started, and closes on Join, I'm
  there or 5 minutes after the start. Tell them I'm coming (behind **…**) shows a message first; Not going yet brings the
  countdown back. An address opens Apple Maps' directions and shows the time by car, from MapKit and only with location
  access already given to Heinzel (it never asks).
- **By my answer:** accepted or my own as above. Maybe: at the top, never the middle, one soft step at the start.
  Not answered: small at the top, silent; Accept, Maybe and Decline first, Join and On my way behind **…** also accept and
  say so. Declined: nowhere, also not through a copy in another calendar.
- **A gap** of up to 15 minutes to the next meeting: the clock runs to the end, then to the next start; nothing says late
  before that start. The iPhone schedules the start's own steps ahead (`….next`), and a push of the same step stays silent.
- **Two at the same time:** the accepted one leads; the other is one quiet line below with its own Join.
- Running late, Decline, Tell them and Stay longer before a next meeting first show a draft; only Send or Decline
  under its exact text approves it. For a meeting of your own, Running late goes to its guests. hz offers them only while
  the connected mail (message) or calendar (decline, accept) serves writes. "Sent" and "declined" are taken from hz's
  answer alone; if it failed, the draft stays.

- **Pushed steps** are a preview of their own and off by default: with `push_notices`, `[system.notify] push` and this iPhone's **Push to this device** also on,
  the computer whose hz holds the calendar pushes the same steps (background service, never early, nothing for muted,
  skipped, quiet or finished countdowns, at most 20 an hour). The scheduled notification and the push claim each step in
  the shared Keychain; the extension shows a step already claimed, or one more than 90 seconds late, without sound, so
  it rings once. Such a silent entry stays in Notification Center beside the scheduled one.

Its probes are `tests/AttentionStateTests.swift` and `tests/CountdownPanelTests.swift`, run with the flag check by
`tests/integration/apple_attention_test.py`.

The same kind of window shows what a Heinzel was asked to alert to ([ADR 0245](../docs/adr/0245-a-heinzel-brings-an-alert-up-only-at-its-persons-word.md),
`App/AlertPanel.swift`, Mac only), with the probe `tests/AlertPanelTests.swift` in the same test file.

On the Mac, system audio uses a private Core Audio tap and macOS audio recording permission, for the workspace on this Mac and for those reached over the network, on your other computers. The app asks in its own window once for each workspace, by name and address; a yes to one is none to another, and only a workspace with a yes is restored at the next start. **Connection Help** takes a yes back, as does signing out of the workspace, removing it, or its refusal of a sign-in. The capture ends when the window closes, you switch workspaces or the page loads anew. For a page reached over the network it also ends when the window is minimised, the app hidden or the screen locked, and starts again only by a press; another Space and full screen do not end it. The page of the hz on this Mac reads samples (`heinzelDesktop.nativeAudio`). A page over https, also this Mac's own private address, gets no samples but `heinzelDesktop.systemLevels`: ten small numbers, the loudness and the bass about 15 times a second in 32 steps and the balance of eight octaves once a second in 16 steps, under 200 bits a second ([ADR 0147](../docs/adr/0147-use-a-swift-shell-for-apple-workspaces.md)). An hz from before this has no such page and says that system audio works only in the desktop app. `apple/tests/SystemAudioConsentTests.swift` checks the yes, the ends and the numbers without opening a tap. On iOS/iPadOS 27 or later, it uses the system ScreenCaptureKit picker where available. iOS Simulator builds omit system audio because their SDK does not expose ScreenCaptureKit. The microphone uses WebKit’s permission prompt in the workspace. The camera, for **Take a photo** in a chat, uses the same prompt on the Mac; on iPhone and iPad the page's file field opens the system's own camera and photo library. An app whose plist has `NSCameraUsageDescription` says `heinzelDesktop.camera: true`; the signed Mac app needs `com.apple.security.device.camera` too, and the release checks require both. An older app without them offers no camera, and on iPhone and iPad it opens Files, not the photo library, whose menu has the camera too: taking a photo would end it. No page gets camera and microphone at once, nor does a page inside the workspace or in the app's browser. A file field opens the Mac's file panel. The page reads `heinzelDesktop.addFiles` to know an app that can do this. A chat's Screenshot (`heinzelDesktop.screenshot`, [ADR 0233](../docs/adr/0233-a-screenshot-goes-into-the-message-by-one-press.md)) starts the Mac's `screencapture` and needs Screen & System Audio Recording for an area; a window from the system's picker needs no permission, nor does Apple's picker of screenshots on iPhone and iPad.

**Workspace audio**, which the Electron app offers, is not available here. In a macOS 27.0.1 playback probe,
a standard WebKit workspace view and a separate nonpersistent Browser view in Lockdown Mode used the same Core Audio
output process. Each view played a different test tone. Core Audio reported the same process with either view playing
alone and with both playing, whichever started first. A process tap would include both views.
See [Apple’s Core Audio tap documentation](https://developer.apple.com/documentation/coreaudio/capturing-system-audio-with-core-audio-taps).

On iPhone and iPad, the iOS system picker controls what is shared; it does not grant unconditional access to every app.
The device user chooses what to share. Test on a physical device by starting another app's audio, choosing the
intended content in the picker, checking that the visualizer reacts, and then stopping sharing. Apple's
[iOS capture sample](https://developer.apple.com/documentation/screencapturekit/capturing-screen-content-on-ios)
requires the `screen-capture` background mode to continue a full-display stream when its app is backgrounded; this
app declares that mode only for its iOS app target, alongside `audio` for background playback.
The native stream can continue while the app is backgrounded;
the visualizer draws when visible. Background survival and signal recovery still require physical-device
acceptance. Microphone capture still requires its existing permission. Before uploading an archive,
verify the resolved app plist contains exactly `UIBackgroundModes = [screen-capture, audio, remote-notification]` (the last
for clearing pushes seen elsewhere, ADR 0176) and the widget declares no
background modes; preserve enrollment, signed groups and the exact build/source checks.
Both Mac and iOS app/widget source plists map `HeinzelSourceRevision` to `$(HEINZEL_SOURCE_REVISION)`
so paired artifacts can be checked against the same source commit.

For a signed iPhone or iPad build, enable Associated Domains for the app ID and
build with `HEINZEL_IOS_ENTITLEMENTS=App/UniversalLinks.entitlements HEINZEL_HTTPS_LINKS=YES`.
Set the `APPLE_APPLICATION_IDENTIFIER_PREFIX` repository variable to the prefix
from the app's signed `application-identifier` entitlement. The Docs workflow
then generates `/.well-known/apple-app-site-association` alongside `/open/`.
Mac packages currently use custom-scheme links. The site association prefix alone
does not grant the Mac app the signed Associated Domains entitlement, so Mac
packaging refuses `HEINZEL_HTTPS_LINKS=YES` until that signing path is supported.
To stage the same files locally, run `make docs-site` and then
`APPLE_APPLICATION_IDENTIFIER_PREFIX=APPLICATION_IDENTIFIER_PREFIX make docs-stage-apple-association`.

Before publishing an HTTPS-enabled Mac package, check that the live association
URL responds directly with HTTP 200 and `Content-Type: application/json`. Verify
the expected app ID and `/open/` path, then tap a shared link in Messages on a
fresh signed installation. The
fallback page reads the workspace address from the URL fragment, which keeps it
out of the page request.

In **Edit Widget**, choose a recipient for **Write to a Heinzel**. The Home Screen card shows their question,
activity or next scheduled wake. **Read** opens the conversation. **Write** or **Reply** opens the composer addressed
to that same Heinzel. Type your message and press **Send**. With no saved selection, the card shows the last Heinzel
you wrote to, and the medium size offers shortcuts to write to other Heinzels. The Lock Screen shows a writing shortcut.
If the selected workspace changes or the Heinzel disappears, open **Workspaces** or edit the widget to choose again.
Sending uses the signed-in workspace and the existing durable chat API, and waits for its page to be ready. Once the message is in the Heinzel's inbox the app goes to its chat.
Unconfirmed sends keep a private copy on this device and retry with the same request ID,
so a lost acknowledgement does not duplicate the prompt. **Discard** removes that retry copy but does not cancel
work the host may already have accepted. Prompt text is never saved in shared widget storage or widget links.

### TestFlight upload

Every Heinzel release ships the iOS app at the same version: Heinzel 0.9.54 is iOS 0.9.54. The release tooling
archives the release tag with `MARKETING_VERSION` set to the version in `pyproject.toml`,
`HEINZEL_SOURCE_REVISION` set to the tagged commit, and `CURRENT_PROJECT_VERSION` set to one above the highest build
App Store Connect holds for the app. Because `ExportOptions-testflight.plist` sets
`manageAppVersionAndBuildNumber` to false, the uploaded build keeps the numbers of the verified archive.

A release candidate X.Y.ZrcN goes to the internal TestFlight group only, as marketing version X.Y.Z (Apple takes
three integers only) with the next build number; the later final X.Y.Z gets a higher build of the same marketing
version. `HEINZEL_RELEASE_VERSION` carries the full version into the iOS Info.plist key `HeinzelReleaseVersion`, so
the app shows and reports `X.Y.ZrcN` (About and the client header); a local build without it shows the marketing version.

To build by hand, build the signed iOS archive with the intended build number and set
`HEINZEL_SOURCE_REVISION` to the full source commit. The app and widget extension
must both contain those exact values. Use an App Store export options plist
with `destination` set to `upload` and `manageAppVersionAndBuildNumber` set to
Boolean false.

Run the checked uploader from the repository root:
```sh
python3 apple/scripts/widget_configuration.py upload ARCHIVE EXPORT_OPTIONS EXPORT_PATH \
  --build BUILD --revision SOURCE_COMMIT
```

The command verifies app-only background capture modes and the archive's signatures, enrollment configuration, signed
groups, build numbers, and source revisions before it invokes Xcode's upload.
Xcode may re-sign during export. Use its
`archive ARCHIVE --build BUILD --revision SOURCE_COMMIT` mode for verification
without uploading. Device and App Store acceptance are separate checks.

## Installing on a Mac: `hz app install`

`hz app install` downloads the app from the official release, checks its sha256 against the release
manifest and its build provenance, and installs `Heinzelmaennchen.app` into `/Applications`, where Finder,
Launchpad and Spotlight expect apps. It uses `/Applications` when this user can write there without a password
(administrator accounts can); it never runs `sudo` or asks for one. Otherwise it installs into `~/Applications`
and says why; once the account is an administrator, `hz app install` moves it.
`hz app install` moves an earlier `~/Applications` install into `/Applications` in one rename while the app is
closed, so there is only ever one copy. Automatic updates keep the app where it is, `hz app uninstall` removes it
from whichever folder holds it, and both commands print the real path. Heinzel Notifier stays in `~/Applications`:
it is a per-user helper that Heinzel launches itself, not an app people open. The published app is signed with this
project's Apple Developer ID and notarized by Apple. `hz app install` and automatic updates install nothing else, and
keep the present app when a download fails that check; it needs no network. A local build carries only an ad-hoc code
seal (`codesign --sign -`, no identity), because Apple silicon refuses to run arm64 code without a valid signature.

An Electron app is replaced by this app at the next install or update, in the same folder, whether Heinzel installed it or
you did. Heinzel keeps the replaced app until this one ran, however many versions come in between, and then moves it to
the Trash; it deletes none. When Heinzel opens this app for the first time and it does not start, Heinzel puts the old
app back, and tries that version again only when you ask for it. An old app that was changed since, or is from before
Heinzel signed its apps, can't go back: it goes to the Trash, and Heinzel says so. Nobody watches a start from Finder or
the Dock: if this app does not start there, run `hz app open`, which tries it once more and brings the old app back.

The app needs macOS 15. On an older macOS the present app stays as it is, Heinzel says so once, and Heinzel in the browser
goes on being updated.

What macOS does with it (macOS 15 to 27 on Apple silicon):

- Valid seal, not quarantined: a double-click opens it. This is the default after `hz app install`, since Heinzel
  downloaded and verified the bytes itself and macOS never quarantined them.
- Published app, quarantined (`hz app install --keep-quarantine`, or a copy downloaded with a browser): macOS asks once.
- Local build, quarantined: macOS says it cannot verify the app. Choose Done, open System Settings, Privacy & Security, and click Open Anyway next to
  Heinzelmaennchen. Right-click, Open no longer skips this step on current macOS.
- Broken seal and quarantined: macOS says the app "is damaged and can't be opened" and offers only Move to Trash.
  Releases up to 0.9.26 shipped without a bundle seal and the installer quarantined them, which produced this.

`hz app doctor` reports the signature, quarantine and Gatekeeper's `spctl --assess` verdict in plain words without
launching anything (a local build is always "rejected" there; that is expected). `hz app doctor --fix`, with the
app closed, never seals a changed app: it says what is wrong and installs the published app of the same version again,
with the same check as every install. Without a network it changes nothing and says so. It also removes the quarantine
mark, but only one that Heinzel itself added.

## TestFlight without an Apple ID session

`apple/scripts/testflight` talks to App Store Connect with an API key (ASC_KEY_ID, ASC_ISSUER_ID and
ASC_KEY_PATH from `~/.appstoreconnect/heinzel-mini.env`, override with `ASC_ENV_FILE`; the key is never printed).

- `testflight upload X.xcarchive` runs `xcodebuild -exportArchive` with `distribution/ExportOptions-testflight.plist`
  (`destination=upload`) and the `-authenticationKey*` flags, so no Xcode sign-in is needed.
- `testflight status [BUILD]` lists processing state and group membership of "Heinzel Internal Auto".
- That internal group has automatic distribution ON (set once in the web UI; Apple refuses it over the API,
  `hasAccessToAllBuilds` cannot be updated), so every processed build reaches the testers by itself.
- `testflight assign [BUILD]` is therefore optional: it adds a processed build the group does not hold yet.
- `testflight beta BUILD` prints the build's internal beta state (`IN_BETA_TESTING` once testers can install it).
- `testflight notes BUILD FILE` sets the build's "What to Test" text (en-US) from FILE; the release tooling uses the
  GitHub release notes of the tag.
- Export compliance needs no step: both Info.plists declare `ITSAppUsesNonExemptEncryption` false.
- `testflight setup` only reports the group's `hasAccessToAllBuilds` state.
