# Widget model checks

From the repository root on macOS with Xcode, compile and run the isolated widget model probe:

```sh
sm gate run -- env DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer xcrun swiftc -parse-as-library -swift-version 6 apple/Shared/NativeRoute.swift apple/Shared/ActivityCatalog.swift apple/Shared/ActivityWidgetData.swift apple/tests/WidgetStatusTests.swift -o apple/.build/widget-model-tests
sm gate run -- apple/.build/widget-model-tests
```

Create `apple/.build` first if it does not exist. The probe never accesses shared widget defaults.
Build the iOS Simulator and arm64 macOS schemes separately to check each platform's widget extension.

Visual acceptance still requires installed widgets: small and medium launchers, small and medium pinned status,
medium and large roster, and iOS circular, inline and rectangular accessories. Check light, dark, tinted and
privacy-redacted states, the largest supported text sizes, long names, fresh and expired snapshots, and each
chat/picker/workspace link. A synthetic SwiftUI render is useful layout evidence but cannot prove widget links,
VoiceOver, iOS Dynamic Type or the system's tinted rendering.

The standalone fixture endpoints are immutable, fictional configuration constants. Their values are protocol
test inputs, including the intentionally rejected cleartext origin and cross-origin redirect; they do not select
a production workspace. Keep them stable across the Swift and Python contract fixtures.

The two WebKit fixture navigation boundaries are explicit. `WidgetWebViewRotationTests` never loads content and
cancels all navigation; its only observations are view replacement and nonpersistent data-store reuse.
`WidgetWebKitEnrollmentTests` allows only its supplied HTTPS loopback port, without URL credentials, and checks
both navigation actions and final response origins. Its existing certificate fingerprint and trust checks remain
required. The compiled enrollment fixture's `--check-navigation-policy` mode tests the URL predicate without
creating a WebView, launching an application or contacting a server. It does not establish WebKit callback,
certificate, signed-app or real enrollment acceptance; those still require the separate signed fixture.

The circular Lock Screen Heinzel artwork and inline workspace name intentionally retain identity outside the app.
Home-screen launcher labels explain the destination; snapshot widgets prioritize status and always disclose age.

## Synthetic local-first album

On macOS 15+ with Xcode command-line tools, Python 3 and local `ffmpeg` (libx264/AAC),
from the repository root, use a new, nonexistent scratch directory:

```sh
python3 apple/tests/run_soundscape_album.py --scratch "${TMPDIR:-/tmp}/soundscape-proof-$(uuidgen)"
```

This command generates two tiny playable, silent videos and PNG posters per album, compiles the current
injected library/player with the CLI assertions, and runs muted probes. The first album is
`dreaming-of-electric-snow`, the second `stay-close-until-we-see-the-light`, both with fictional
`Example Track` titles.
All generated media, source copies and SHA-256 pins, compile/probe logs and isolated
HOME/cache directories stay in scratch. Each invocation uses a unique defaults suite;
the shared-container lookup is shimmed to nil and widget publishing stays in memory.
The HTTP host binds only to loopback, supports byte ranges and delays the second
track to exercise partial download controls.

Coverage includes initial streaming Play and widget-style pause, durable cancellation,
pre-manifest pause/cancel restoration, rapid download pause/resume, cold ready restoration,
local decode, transport/repeat, Watch and persisted selection. The `albums` probes start from a device that
used the first album before there were two (its files and a saved state without an album id): it stays as it was,
the second album plays and saves beside it, Next and Previous stay inside each, a fresh process restores the picked
one, a catalogue without the second says so, and each album keeps its own limit. Cold playback runs in a
fresh process after the listener shuts down, using an ephemeral URLSession with no cache.
`PASS` is written only after every probe exits successfully; failures retain their logs.
This is a synthetic API proof, not installed app, widget extension or visual acceptance.

### Repeat at playback boundaries

Run the native two-track fixture on a test Mac with Xcode and ffmpeg. Supply a new scratch directory for each run. The report records the selected track, player position and observed end event for Off, Album and Track, first while streaming from loopback and then in fresh processes playing saved files with network access denied. Before each boundary the following track must already be queued in the player, so it advances without app code at the end of a track (a suspended iPhone app runs none); after it, that queued item must be the one playing.

```sh
sm gate run -- python3 apple/tests/run_soundscape_repeat.py --execute --scratch "$repeat_run"
sm gate run -- python3 apple/tests/run_soundscape_repeat.py --iphoneos-build-only --scratch "$iphone_build"
```

The second command compiles the probe for arm64 iPhoneOS. Exercise the same transitions with the signed iPhone app and both widget sizes for device acceptance.

## Now Playing artwork off the main actor

MediaPlayer requests Now Playing artwork on its own queue. Build the probe for the iOS Simulator with the app's
`HEINZEL_APP_INTENTS` condition and run it in a booted simulator; a main-actor artwork handler traps (signal 5):

```sh
printf 'import Foundation\nenum ActivityWidgetData { static let musicChatKind = ""; static func sharedCatalogURL() -> URL? { nil } }\n' > apple/.build/GroupURL.swift
xcrun -sdk iphonesimulator swiftc -parse-as-library -swift-version 6 -D HEINZEL_APP_INTENTS -target arm64-apple-ios18.0-simulator apple/Shared/AlbumLibrary.swift apple/Shared/SoundscapeRepeat.swift apple/Shared/SoundscapePlayback.swift apple/tests/NowPlayingArtworkTests.swift apple/.build/GroupURL.swift -o apple/.build/now-playing-artwork-tests
xcrun simctl spawn booted apple/.build/now-playing-artwork-tests
```

## Now Playing and remote commands

iOS shows Heinzel in Now Playing and the Dynamic Island for the native album and for a YouTube soundscape that the
workspace page reports. The probe plays one generated, silent saved track from a scratch library, then checks the
system Now Playing facts, the remote commands for each source, the hand-over between them and the transport facts
that drive the page's player and footer speaker. Build it like the artwork probe and run it in a booted simulator:

```sh
xcrun -sdk iphonesimulator swiftc -parse-as-library -swift-version 6 -D HEINZEL_APP_INTENTS -target arm64-apple-ios18.0-simulator apple/Shared/AlbumLibrary.swift apple/Shared/SoundscapeRepeat.swift apple/Shared/SoundscapePlayback.swift apple/tests/NowPlayingWiringTests.swift apple/.build/GroupURL.swift -o apple/.build/now-playing-wiring-tests
xcrun simctl spawn booted apple/.build/now-playing-wiring-tests
```

The Dynamic Island, the Lock Screen player and audible output still need a signed build on a physical iPhone.

## Start directory pull to refresh

The iOS start directory must refresh when pulled anywhere on the page, also while its rows fit or are empty.
Build the probe for the iOS Simulator and run it in a booted simulator:

```sh
xcrun -sdk iphonesimulator swiftc -parse-as-library -swift-version 6 -target arm64-apple-ios18.0-simulator apple/App/WorkspaceInformationSurface.swift apple/tests/WorkspaceStartRefreshTests.swift -o apple/.build/workspace-start-refresh-tests
xcrun simctl spawn booted apple/.build/workspace-start-refresh-tests
```

## The phone's own screens at the largest text size

Nothing that is about to be sent may be cut, and the list of workspaces has to be there. CI measures single views with
Mac Catalyst (`tests/integration/apple_phone_look_test.py`); the whole screens need a booted simulator:

```sh
xcrun -sdk iphonesimulator swiftc -parse-as-library -swift-version 6 -target arm64-apple-ios18.0-simulator apple/App/AttentionSheet.swift apple/App/PageSurroundings.swift apple/App/WorkspaceDirectoryRow.swift apple/App/WorkspaceInformationSurface.swift apple/tests/PhoneLookTests.swift -o apple/.build/phone-look-tests
xcrun simctl spawn booted apple/.build/phone-look-tests
```

## A sheet, the page and the keyboard

`apple/tests/SheetKeyboard` is a small app with UI tests for two faults that are not ours: on an iPad, SwiftUI opens sheets
with room for a keyboard that is gone; on an iPhone turned while typing, WebKit moves the page out of sight. Its own README
says how to run it and holds the reports for Apple.

## Menu bar quick entry

From the repository root, compile and run the quick entry probe with a new, nonexistent scratch directory:

```sh
xcrun swiftc -parse-as-library -swift-version 6 apple/App/NativePrompt.swift apple/App/MenuBarQuickEntryModel.swift apple/tests/MenuBarQuickEntryTests.swift -o apple/.build/menubar-quick-entry-tests
apple/.build/menubar-quick-entry-tests "${TMPDIR:-/tmp}/menubar-proof-$(uuidgen)"
```

It checks the default target, per-workspace recents, the Sent, replied and failed states of the send path through
an injected transport, Return and Shift-Return, and the Dock presence rule. It never contacts a host or launches
the app; the window's layout, VoiceOver and the calendar view still need a signed build.

## Native chat answer

The app, not the workspace page, waits for a sent prompt's reply, so reloading the page or closing the panel never
cuts it off. Probe the request shape and outcomes with an injected transport (no network):

```sh
xcrun swiftc -parse-as-library -swift-version 6 apple/App/NativePrompt.swift apple/App/NativeChatAnswer.swift apple/tests/NativeChatAnswerTests.swift -o apple/.build/native-chat-answer-tests
apple/.build/native-chat-answer-tests
```

`tests/integration/apple_prompt_dispatch_test.py` checks the host side: a client that disconnects mid-turn still
gets its reply recorded once.

## Menu bar window harness

Asserts the palette's contrast (4.5:1 for every text pairing, both schemes, including the filled button), that the
cards are opaque and that the page's messages are parsed strictly (a path starts with one slash, a link is https, an
act is one the countdown knows). It renders the window (header, Chat column, "Needs you", the roster, static stand-ins
for the page's columns) in the three layouts and the offline and loading states, and Settings with and without the
hidden-icon banner, in an unordered offscreen AppKit window (a plain binary, no app bundle, nothing shown on screen),
writes light and dark image snapshots of each state, and drives real key events: Shift-Return adds a line, Return
sends to the default Heinzel, Escape closes. Use a new, nonexistent output directory:

```sh
xcrun swiftc -parse-as-library -swift-version 6 apple/App/NativePrompt.swift apple/App/MenuBarQuickEntryModel.swift apple/App/MenuBarFeatures.swift apple/App/MenuBarPanelFrame.swift apple/App/MenuBarPageHealth.swift apple/App/MenuBarPanel.swift apple/App/MenuBarContextMenu.swift apple/App/MenuBarSettings.swift apple/App/MenuPreferences.swift apple/tests/MenuBarPageReopen.swift apple/tests/MenuBarPanelHarness.swift -o apple/.build/menubar-panel-harness
apple/.build/menubar-panel-harness "${TMPDIR:-/tmp}/menubar-snapshots-$(uuidgen)"
```

`tests/integration/apple_menu_bar_panel_test.py` runs this harness and checks that no text in the window's views is
under 11 pt. The other probes of the menu bar are plain binaries too:

| Probe | Compile with | Checks |
| --- | --- | --- |
| `MenuBarFeaturesTests.swift` | `App/MenuBarFeatures.swift` | registry ids and keys, the section merge and order, "Needs you", the rows of the right-click menu, the reminder's truth table |
| `MenuBarContextMenuTests.swift` | `App/MenuBarFeatures.swift`, `App/MenuBarContextMenu.swift` | the rendered `NSMenu` and Dock menu, `picked`, greyed rows, which clicks reach the menu |
| `MenuBarPanelFrameTests.swift` | `App/MenuBarPanelFrame.swift` | the three layouts by screen width, the window's one size for every proposal, its heights; the Settings window's frame inside the visible frame |
| `MeetingCardsTests.swift` | `Shared/MeetingCards.swift`, run with `tests/fixtures/meetings` | the Swift twin decodes every shared fixture; the words for VoiceOver |

`tests/integration/apple_menu_bar_features_test.py`, `apple_menu_bar_context_menu_test.py`,
`apple_menu_bar_panel_frame_test.py` and `apple_meeting_cards_test.py` run them.

The harness binary has no app icon, so the snapshots show a generic icon where the app shows its own, and the page's
columns are stand-ins. The status item, the window's placement under it, the real page, a real right click and
VoiceOver still need a signed build.
