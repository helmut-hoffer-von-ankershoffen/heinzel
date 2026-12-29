import { expect, it } from "vitest";

// Escape and the focus of a pane, a menu or a dialog are one hook's business (lib/paneFocus.ts). A handler of its own
// hears Escape only while the focus is inside, which a click does not give in WebKit: the Mac app and Safari.
const FILES = import.meta.glob<string>("../**/*.{ts,tsx}", { query: "?raw", import: "default", eager: true });

/** Who may ask for Escape, and for what. Everything else closes with `usePaneFocus`, or is a native modal dialog. */
const OWN: Record<string, string> = {
  "../lib/paneFocus.ts": "the hook",
  "../about/AboutDialog.tsx": "a native modal dialog: the browser asks it to close wherever the focus is",
  "../heinzel/page/ConfirmDialog.tsx": "a native modal dialog",
  "../alerts/AlertScreen.tsx": "a native modal dialog: Escape says Later, and the browser may not close it by itself",
  "../layout/PluginsSection.tsx": "a native modal dialog over the settings, which must not hear its Escape",
  "../components/OperationDialog.tsx":
    "keeps its keys from what it covers; the hook closes it when the focus is outside",
  "../bookmarks/BookmarkNavigation.tsx": "cancels a drag",
  "../chat/MessageTime.tsx": "hides a message's time; the message holds the focus",
  "../chat/time/Contents.tsx": "a field: the heading as it was",
  "../chat/time/FindBar.tsx": "leaves the search form, whose field has the focus",
  "../chat/time/Rail.tsx": "cancels a drag",
  "../chat/voice/useVoice.ts": "throws a recording away, wherever the focus is",
  "../layout/Combobox.tsx": "a field with a list: the field has the focus",
  "../layout/SchemaValue.tsx": "a field: its value as it was",
  "../layout/SettingControls.tsx": "a field: its value as it was",
  "../layout/TerminalPanel.tsx": "the rename field, and the terminal's own Escape key",
  "../layout/QuickEntry.tsx": "closes the menu bar window from its field",
  "../layout/quickEntryModel.ts": "closes the menu bar window from its field",
  "../made-kit/chart.ts": "lets go of the point somebody looks at in a chart; it closes nothing",
  "../features/point/Picker.tsx": "keeps every other key from the page; Escape it leaves to the hook",
  "../sound/AlbumControls.tsx": "may stand in a window of its own, with its own document; its list takes the focus",
  "../sound/PlayerCard.tsx": "leaves full screen",
};

it("lets one hook close panes, menus and dialogs on Escape", () => {
  const asks = Object.entries(FILES)
    .filter(([path, source]) => !/\.test\.tsx?$/.test(path) && /[!=]== "Escape"/.test(source))
    .map(([path]) => path)
    .sort();
  expect(asks).toEqual(Object.keys(OWN).sort());
});
