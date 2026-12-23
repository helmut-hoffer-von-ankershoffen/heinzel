# A sheet keeps room for a keyboard that is gone

A small app that shows a SwiftUI fault on the iPad, and the test that Heinzel's way around it works
(`makesNoRoomForKeyboard` in `apple/App/SheetKeyboardRoom.swift`). It shows a second fault with the keyboard too, WebKit's
on the iPhone ([below](#a-page-that-moves-away-when-the-phone-is-turned)). It needs a simulator with the software
keyboard, so it is in none of the test lanes. Run it after a change to a sheet or to the workspace's web view, and with
each new iOS, on an iPad and on an iPhone (`name=iPhone 17`):

```sh
xcodebuild test -project apple/tests/SheetKeyboard/SheetKeyboard.xcodeproj -scheme SheetKeyboard \
  -derivedDataPath apple/.build/sheet-keyboard -destination 'platform=iOS Simulator,name=iPad Pro 11-inch (M5)'
```

About three minutes. On an iPhone, where the fault was never seen, it shows that the way around breaks nothing. When
`testSwiftUIAloneStillKeepsTheRoom` fails on the iPad, SwiftUI has been repaired: `makesNoRoomForKeyboard` can go.

"No software keyboard": pressing the keyboard's own hide key once puts it away for good. This brings it back:

```sh
xcrun simctl spawn booted defaults write com.apple.keyboard.preferences AutomaticMinimizationEnabled -bool false
```

## For Apple's Feedback Assistant (written down, not sent)

**Title:** SwiftUI sheet on iPad keeps the keyboard safe area of a keyboard that was dismissed before it was presented

**Area:** SwiftUI. **Seen in:** iOS 27.2 (24B8117), iPad Pro 11-inch (M5) simulator, Xcode 27.3. Not tried on a device.

**Steps**, in the attached app, started with the environment variable `PLAIN=1`:

1. Start the app with the iPad in portrait, then turn it to landscape.
2. Tap the text field, so that the software keyboard shows. Tap "Stop typing"; the keyboard goes.
3. Tap "Open small". The sheet is 300 points high and holds a list with a footer in `safeAreaInset(edge: .bottom)`.

**Expected:** The bottom safe area is 0, the footer is at the lower edge of the sheet.

**Actual:** The sheet's hosting controller keeps a bottom safe area for the keyboard: 356 points where the keyboard was 428
points high, 320 where it was 340. It is more than the sheet's height, so the footer is drawn over the list at the top. At the
same moment UIKit reports `safeAreaInsets.bottom == 0` for the same view, and its `keyboardLayoutGuide` is at the lower
edge.

- It stays so while the sheet is open, and sheets opened later have it too, at any detent. Turning to portrait, or sending
  the app to the background and back, ends it for the sheets opened after that.
- The kind of field (`TextField` or an input in `WKWebView`) and how the keyboard was dismissed make no difference. The
  keyboard may also have been gone for seconds, or have been up in portrait only.
- It does not happen in portrait, on an iPhone, or when the app was started in landscape.
- `ignoresSafeArea(.keyboard)` does not help: the content is placed too high.
- `UIHostingController.safeAreaRegions = .container` on the sheet's controller does. A `NavigationStack` in the sheet has a
  controller of its own that needs the same.

## A page that moves away when the phone is turned

Turned upright while typing in the page, an iPhone moved the page up, past its own end: the field was cut off at the top,
and the room above the keyboard was empty until the keyboard closed. Heinzel's way around it is `PageEnd` in
`apple/App/PageEnd.swift`: without a finger on it, the page does not stand past its end. When
`testWebKitAloneStillMovesThePageAway` fails on the iPhone, WebKit has been repaired: `PageEnd` can go.

### For Apple's Feedback Assistant (written down, not sent)

**Title:** WKWebView scrolls past the end of its content when an iPhone is rotated while a text field in the page has focus

**Area:** WebKit. **Seen in:** iOS 27.2 (24B8117), iPhone 17 simulator, Xcode 27.3. Not tried on a device; not seen on an
iPad.

**Steps**, in the attached app, started with the environment variables `CHAT=1` and `PLAIN=1`. It shows a `WKWebView` in
SwiftUI, which ends above the keyboard. The page is exactly as high as `visualViewport` and has a `textarea` at its lower
edge.

1. In portrait, tap the text field, so that the software keyboard shows.
2. Turn the phone to landscape, then back to portrait.

**Expected:** The page fills the web view; `scrollView.contentOffset.y` is 0.

**Actual:** The page is scrolled up although content and view are of the same height: `contentSize.height` 420,
`bounds.height` 420, `contentOffset.y` 49. In an app with a page of more parts it was 312. It stays there until the keyboard
closes. During the turn `-[WKWebView _keyboardChangedWithInfo:adjustScrollView:]` calls
`-[WKWebView _scrollToAndRevealSelectionIfNeeded]`, which starts `setContentOffset:animated:YES`. At that moment
`contentSize` is still the one from landscape (402 x 114).
