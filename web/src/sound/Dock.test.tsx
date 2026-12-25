import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SchemaSoundList, SchemaSoundscapeView } from "@/api/client";
import { clampToWindow, placePopover } from "@/lib/placement";
import { shell } from "@/test/fixtures";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { nearSlot, resetDock, setFloating, setMinimized } from "./dock";
import { resetPagePolicy } from "./queries";
import { resetSound, resume, soundState } from "./store";

const RESIZE = "Resize the player (drag, or arrow keys)";

const ORIGIN = "https://www.youtube-nocookie.com";
const base = { module: null, plugin: null, selected: false, effective: false, fade_seconds: 4 };
const off: SchemaSoundscapeView = { ...base, name: "off", title: "Off", kind: "off" };
const fm: SchemaSoundscapeView = {
  ...base,
  name: "fixture-radio",
  title: "Fixture radio",
  kind: "stream",
  stream: {
    provider: "youtube",
    video: "abcdefghijk",
    embed_url: `${ORIGIN}/embed/abcdefghijk`,
    frame_origin: ORIGIN,
    watch_url: "https://www.youtube.com/watch?v=abcdefghijk",
  },
};
const focus: SchemaSoundscapeView = {
  ...base,
  name: "focus",
  title: "Die Heinzelmännchen",
  kind: "layers",
  layers: [],
};

function list(selected: string): SchemaSoundList {
  return {
    selected,
    effective: selected,
    soundscapes: [off, fm, focus].map((s) => ({ ...s, selected: s.name === selected, effective: s.name === selected })),
    signals: {},
    volume: 50,
    follow_theme: false,
    mute_in_meetings: true,
    duck_while_typing: true,
  };
}

const api = (selected = "fixture-radio") =>
  mockApi({ ...shell, "/api/system/sound/list": list(selected), "/api/system/sound/use": list("off") });

const player = () => screen.findByRole("region", { name: "Fixture radio player" });
const dockSlot = () => document.querySelector("[data-sound-dock]") as HTMLElement;

async function play() {
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: /^Choose a soundscape$/ }));
  const dialog = await screen.findByRole("dialog", { name: "Sound" });
  await user.click(within(dialog).getByRole("button", { name: "Play Fixture radio" }));
  return { user, card: await player() };
}

beforeEach(() => resetDock());
afterEach(() => {
  resetSound();
  resetPagePolicy();
  resetDock();
  vi.restoreAllMocks();
});

describe("the mini-player docked in the sidebar", () => {
  it("is laid over the dock slot between the clock line and the account row, as wide as the column", async () => {
    api();
    const { card } = await play();
    const nav = screen.getAllByRole("navigation", { name: "Main" })[0] as HTMLElement;
    expect(card.parentElement).toBe(document.body); // never moved in the DOM, so its iframe never reloads
    expect(card).toHaveAttribute("data-dock", "docked");
    expect(card.style.width).toBe("0px"); // the slot's width (jsdom has no layout)
    expect(dockSlot().className).toContain("-mx-2"); // the full width of the column, past its padding
    const precedes = (a: Node, b: Node) => Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
    expect(precedes(nav, dockSlot())).toBe(true);
    const account = dockSlot().nextElementSibling as HTMLElement;
    expect(within(account).getAllByRole("button", { name: /^Choose a soundscape$/ })).toHaveLength(1);
    expect(dockSlot().parentElement).toBe(account.parentElement);
  });

  it("sits directly above a compact account row: no margin band, one hairline, same height as the window footer", async () => {
    api();
    const { card } = await play();
    const account = dockSlot().nextElementSibling as HTMLElement;
    // The card closes on the account row's hairline: no border of its own below, no margin or padding band between.
    expect(card.className).toContain("border-t");
    expect(card.className).not.toMatch(/(^|\s)border-(y|b)(\s|$)/);
    expect(account.className).toContain("border-t-[0.5px]");
    expect(account.className).not.toMatch(/(^|\s)(mt-|mb-)/);
    expect(dockSlot().className).not.toMatch(/(^|\s)(mt-|mb-|p[tby]?-)/);
    // The row hugs its 36px buttons (h-12, as the top bars) instead of the old 60px, and the window footer matches
    // so the hairline still runs across the window.
    expect(account.className).toContain("h-12");
    expect(account.className).not.toContain("h-[60px]");
    expect(screen.getByRole("contentinfo").parentElement?.className).toContain("h-12");
  });

  it("widens only for a docked YouTube card and restores the width on pop-out and close", async () => {
    api();
    const { user, card } = await play();
    const shell = screen.getByTestId("app-shell");
    const frame = card.querySelector("iframe");
    expect(shell.style.getPropertyValue("--nav-expanded-width")).toBe("357px");
    await user.click(within(card).getByRole("button", { name: "Pop the player out of the sidebar" }));
    expect(shell.style.getPropertyValue("--nav-expanded-width")).toBe("256px");
    expect(card.querySelector("iframe")).toBe(frame);
    await user.click(within(card).getByRole("button", { name: "Dock the player in the sidebar" }));
    expect(shell.style.getPropertyValue("--nav-expanded-width")).toBe("357px");
    expect(card.querySelector("iframe")).toBe(frame);
    await user.click(within(card).getByRole("button", { name: "Hide the player (sound keeps playing)" }));
    expect(shell.style.getPropertyValue("--nav-expanded-width")).toBe("256px");
  });

  it.each([
    [720, "357px"],
    [600, "256px"],
  ])("sizes the expanded YouTube sidebar in a %ipx window", async (width, expected) => {
    const original = window.innerWidth;
    // Opened by the person in this narrow window; without that it starts folded.
    localStorage.setItem("hz.nav.open.narrow", "true");
    try {
      Object.defineProperty(window, "innerWidth", { configurable: true, value: width });
      api();
      await play();
      expect(screen.getByTestId("app-shell").style.getPropertyValue("--nav-expanded-width")).toBe(expected);
    } finally {
      Object.defineProperty(window, "innerWidth", { configurable: true, value: original });
      localStorage.removeItem("hz.nav.open.narrow");
    }
  });

  it("pops out with its button, docks again with its button, and remembers both", async () => {
    api();
    const { user, card } = await play();
    await user.click(within(card).getByRole("button", { name: "Pop the player out of the sidebar" }));
    const floating = await player();
    expect(floating).toHaveAttribute("data-dock", "floating");
    expect(floating.className).toContain("fixed");
    expect(floating.className).toContain("w-[482px]");
    expect(floating.className).toContain("max-w-[calc(var(--hz-viewport-width,100vw)-1rem)]");
    expect(floating.parentElement).toBe(document.body);
    expect(JSON.parse(localStorage.getItem("hz.sound.player") ?? "{}").docked).toBe(false);
    await user.click(within(floating).getByRole("button", { name: "Dock the player in the sidebar" }));
    expect(await player()).toHaveAttribute("data-dock", "docked");
    expect(JSON.parse(localStorage.getItem("hz.sound.player") ?? "{}").docked).toBe(true);
  });

  it.each([178, 256, 357, 430])("retains the %ipx dock width until manually resized", async (width) => {
    api();
    const { user, card } = await play();
    const media = card.querySelector("iframe");
    vi.spyOn(dockSlot(), "getBoundingClientRect").mockReturnValue(new DOMRect(0, 40, width, 200));
    fireEvent(window, new Event("resize"));
    expect(card.style.width).toBe(`${width}px`);
    await user.click(within(card).getByRole("button", { name: "Pop the player out of the sidebar" }));
    expect(card.style.width).toBe(`${width}px`);
    expect(within(card).queryByRole("slider", { name: /width/i })).toBeNull();
    fireEvent.keyDown(within(card).getByRole("button", { name: RESIZE }), { key: "ArrowRight", shiftKey: true });
    expect(card.style.width).toBe(`${Math.max(202, width + 64)}px`);
    expect(card.querySelector("iframe")).toBe(media);
  });

  it("resizes a floating card without replacing its media element", async () => {
    api();
    const { user, card } = await play();
    const frame = card.querySelector("iframe");
    expect(frame).not.toBeNull();
    await user.click(within(card).getByRole("button", { name: "Pop the player out of the sidebar" }));
    const corner = within(card).getByRole("button", { name: RESIZE });
    expect(corner).toHaveAttribute("title", "Resize the player (drag, or arrow keys)");
    // Dragging the corner like a window's: wider by the pointer's travel, persisted for the next visit.
    fireEvent.pointerDown(corner, { clientX: 500, clientY: 500, pointerId: 1 });
    fireEvent.pointerMove(corner, { clientX: 380, clientY: 500, pointerId: 1 });
    fireEvent.pointerUp(corner, { pointerId: 1 });
    expect(card.style.width).toBe("362px");
    expect(JSON.parse(localStorage.getItem("hz.sound.player") ?? "{}").width).toBe(362);
    // The right border drags too; the keyboard alternative steps and clamps to the minimum.
    const edge = card.querySelector<HTMLElement>('[data-player-resize="x"]');
    expect(edge).not.toBeNull();
    // The same mouse resizes both handles. jsdom only has one active pointer (mouse id 1).
    fireEvent.pointerDown(edge as HTMLElement, { clientX: 100, clientY: 0, pointerId: 1 });
    fireEvent.pointerMove(edge as HTMLElement, { clientX: 120, clientY: 0, pointerId: 1 });
    fireEvent.pointerUp(edge as HTMLElement, { pointerId: 1 });
    expect(card.style.width).toBe("382px");
    fireEvent.keyDown(corner, { key: "Home" });
    expect(card.style.width).toBe("202px");
    fireEvent.keyDown(corner, { key: "ArrowLeft" });
    expect(card.style.width).toBe("202px");
    fireEvent.keyDown(corner, { key: "ArrowRight" });
    expect(card.style.width).toBe("218px");
    expect(card.querySelector("iframe")).toBe(frame);
    await user.click(within(card).getByRole("button", { name: "Dock the player in the sidebar" }));
    expect(within(card).queryByRole("button", { name: RESIZE })).toBeNull();
    expect(card.querySelector("iframe")).toBe(frame);
  });

  it("follows the dock's measured bounds and releases its reserved height when floating", async () => {
    api();
    let bounds = { left: 12, top: 400, width: 240 };
    const originalBounds = HTMLElement.prototype.getBoundingClientRect;
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
      if (!this.hasAttribute("data-sound-dock")) return originalBounds.call(this);
      return new DOMRect(bounds.left, bounds.top, bounds.width, 200);
    });
    vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockImplementation(function (this: HTMLElement) {
      return this.hasAttribute("data-dock") ? 200 : 0;
    });
    const { user, card } = await play();
    expect(card).toHaveStyle({ left: "12px", top: "400px", width: "240px" });
    expect(dockSlot()).toHaveStyle({ height: "200px" });
    bounds = { left: 20, top: 360, width: 260 };
    fireEvent(window, new Event("resize"));
    await waitFor(() => expect(card).toHaveStyle({ left: "20px", top: "360px", width: "260px" }));
    await user.click(within(card).getByRole("button", { name: "Pop the player out of the sidebar" }));
    expect(card).toHaveAttribute("data-dock", "floating");
    expect(dockSlot().style.height).toBe("");
  });

  it("keeps playing: the very same frame stays mounted when it docks and undocks", async () => {
    api();
    const { user, card } = await play();
    const frame = within(card).getByTitle("Fixture radio player") as HTMLIFrameElement;
    const mounted = vi.fn();
    const watch = new MutationObserver((records) => {
      for (const record of records) for (const node of record.removedNodes) if (node.contains(frame)) mounted();
    });
    watch.observe(document.body, { childList: true, subtree: true });
    await user.click(within(card).getByRole("button", { name: "Pop the player out of the sidebar" }));
    expect(await screen.findByRole("region", { name: "Fixture radio player" })).toHaveAttribute(
      "data-dock",
      "floating",
    );
    await user.click(screen.getByRole("button", { name: "Dock the player in the sidebar" }));
    await waitFor(() => expect(card).toHaveAttribute("data-dock", "docked"));
    await user.click(screen.getByRole("button", { name: "Collapse navigation" }));
    await waitFor(() => expect(card).not.toBeVisible());
    await user.click(screen.getByRole("button", { name: "Expand navigation" }));
    await waitFor(() => expect(card).toHaveAttribute("data-dock", "docked"));
    watch.disconnect();
    expect(mounted).not.toHaveBeenCalled(); // never removed from the page, not even for a moment
    expect(frame.isConnected).toBe(true);
    expect(within(card).getByTitle("Fixture radio player")).toBe(frame);
    expect(document.querySelectorAll("iframe")).toHaveLength(1);
  });

  it("detaches when dragged out and snaps back when dropped near the dock spot", async () => {
    api();
    const { card } = await play();
    const header = card.querySelector("header") as HTMLElement;
    vi.spyOn(dockSlot(), "getBoundingClientRect").mockReturnValue(new DOMRect(0, 500, 256, 0));
    vi.spyOn(card, "getBoundingClientRect").mockReturnValue(new DOMRect(0, 500, 256, 190));
    fireEvent.pointerDown(header, { clientX: 20, clientY: 510, pointerId: 1 });
    fireEvent.pointerMove(header, { clientX: 420, clientY: 310, pointerId: 1 });
    fireEvent.pointerUp(header, { clientX: 420, clientY: 310, pointerId: 1 });
    const floating = await screen.findByRole("region", { name: "Fixture radio player" });
    await waitFor(() => expect(floating).toHaveAttribute("data-dock", "floating"));
    expect(floating.style.left).toBe("400px");
    expect(floating.style.top).toBe("300px");
    // Dragged back to within reach of the dock spot.
    vi.spyOn(floating, "getBoundingClientRect").mockReturnValue(new DOMRect(400, 300, 288, 190));
    const handle = floating.querySelector("header") as HTMLElement;
    fireEvent.pointerDown(handle, { clientX: 420, clientY: 310, pointerId: 1 });
    fireEvent.pointerMove(handle, { clientX: 50, clientY: 520, pointerId: 1 });
    fireEvent.pointerUp(handle, { clientX: 50, clientY: 520, pointerId: 1 });
    await waitFor(() => expect(document.querySelector("[data-dock='docked']")).not.toBeNull());
  });

  it("drags from the touch grip, cancels without saving, and clamps the final position", async () => {
    api();
    const { user, card } = await play();
    await user.click(within(card).getByRole("button", { name: "Pop the player out of the sidebar" }));
    vi.spyOn(card, "getBoundingClientRect").mockReturnValue(new DOMRect(100, 100, 288, 190));
    vi.spyOn(dockSlot(), "getBoundingClientRect").mockReturnValue(new DOMRect(0, 500, 256, 0));
    const handle = within(card).getByRole("button", { name: "Move the player (arrow keys)" });
    const icon = handle.querySelector("svg") as SVGElement;
    const header = card.querySelector("header") as HTMLElement;
    // Synthetic touch events never register active fingers in jsdom. Check capture on this header only.
    header.setPointerCapture = vi.fn();
    const before = localStorage.getItem("hz.sound.player");
    fireEvent.pointerDown(icon, { clientX: 110, clientY: 110, pointerId: 2, pointerType: "touch" });
    expect(header.setPointerCapture).toHaveBeenLastCalledWith(2);
    fireEvent.pointerMove(header, { clientX: 160, clientY: 150, pointerId: 2, pointerType: "touch" });
    expect(card.style.top).not.toBe("0px");
    fireEvent.pointerCancel(header, { pointerId: 2, pointerType: "touch" });
    expect(localStorage.getItem("hz.sound.player")).toBe(before);
    fireEvent.pointerMove(header, { clientX: 900, clientY: 900, pointerId: 2, pointerType: "touch" });
    fireEvent.pointerUp(header, { clientX: 900, clientY: 900, pointerId: 2, pointerType: "touch" });
    expect(localStorage.getItem("hz.sound.player")).toBe(before);
    fireEvent.pointerDown(icon, { clientX: 110, clientY: 110, pointerId: 3, pointerType: "touch" });
    expect(header.setPointerCapture).toHaveBeenLastCalledWith(3);
    fireEvent.pointerMove(header, { clientX: 5000, clientY: 5000, pointerId: 3, pointerType: "touch" });
    fireEvent.pointerUp(header, { clientX: 5000, clientY: 5000, pointerId: 3, pointerType: "touch" });
    const expected = clampToWindow(4990, 4990, { width: 288, height: 190 });
    expect(JSON.parse(localStorage.getItem("hz.sound.player") ?? "{}")).toMatchObject({
      docked: false,
      x: expected.x,
      y: expected.y,
    });
    const saved = localStorage.getItem("hz.sound.player");
    const dock = within(card).getByRole("button", { name: "Dock the player in the sidebar" });
    fireEvent.pointerDown(dock, { clientX: 110, clientY: 110, pointerId: 4, pointerType: "touch" });
    fireEvent.pointerMove(header, { clientX: 250, clientY: 200, pointerId: 4, pointerType: "touch" });
    fireEvent.pointerUp(header, { clientX: 250, clientY: 200, pointerId: 4, pointerType: "touch" });
    expect(localStorage.getItem("hz.sound.player")).toBe(saved);
    await user.click(dock);
    expect(card).toHaveAttribute("data-dock", "docked");
  });

  it("moves with the arrow keys when floating", async () => {
    api();
    const { user, card } = await play();
    await user.click(within(card).getByRole("button", { name: "Pop the player out of the sidebar" }));
    const floating = await player();
    const move = within(floating).getByRole("button", { name: "Move the player (arrow keys)" });
    move.focus();
    const left = Number.parseInt(floating.style.left, 10);
    await user.keyboard("{ArrowRight}");
    expect(Number.parseInt((await player()).style.left, 10)).toBe(left + 16);
  });

  it("keeps a docked stream in micro form with working play and pause when collapsed", async () => {
    api();
    const { user, card } = await play();
    const frame = within(card).getByTitle("Fixture radio player");
    await user.click(screen.getByRole("button", { name: "Collapse navigation" }));
    expect(card).toHaveAttribute("data-dock", "docked");
    expect(card).not.toBeVisible();
    expect(dockSlot().style.height).toBe("");
    await user.click(screen.getByRole("button", { name: "Pause Fixture radio" }));
    expect(soundState().playing).toBe(false);
    await user.click(screen.getByRole("button", { name: "Play Fixture radio" }));
    expect(soundState().playing).toBe(true);
    expect(frame.isConnected).toBe(true);
    await user.click(screen.getByRole("button", { name: "Choose a soundscape" }));
    expect(await screen.findByRole("dialog", { name: "Sound" })).toBeVisible();
    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("button", { name: "Expand navigation" }));
    expect(await player()).toBeVisible();
    expect(within(card).getByTitle("Fixture radio player")).toBe(frame);
  });

  it("can start playback directly from the collapsed sidebar", async () => {
    api();
    const user = userEvent.setup();
    renderAt("/");
    await user.click(await screen.findByRole("button", { name: "Collapse navigation" }));
    expect(document.querySelector("iframe")).toBeNull();
    await user.click(await screen.findByRole("button", { name: "Play Fixture radio" }));
    expect(soundState().playing).toBe(true);
    expect(document.querySelector("iframe")).toBeInTheDocument();
    expect(document.querySelector("[data-dock='docked']")).not.toBeVisible();
  });

  it("stays floating after a collapse and an expand when it was popped out before", async () => {
    api();
    const { user, card } = await play();
    await user.click(within(card).getByRole("button", { name: "Pop the player out of the sidebar" }));
    await user.click(screen.getByRole("button", { name: "Collapse navigation" }));
    await user.click(screen.getByRole("button", { name: "Expand navigation" }));
    expect(await player()).toHaveAttribute("data-dock", "floating");
  });

  it("works without storage", async () => {
    const set = Storage.prototype.setItem;
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(function (this: Storage, key: string, value: string) {
      if (key === "hz.sound.player") throw new Error("denied");
      return set.call(this, key, value);
    });
    api();
    const { user, card } = await play();
    await user.click(within(card).getByRole("button", { name: "Pop the player out of the sidebar" }));
    expect(await player()).toHaveAttribute("data-dock", "floating");
  });

  it("has no accessibility violations docked or floating", async () => {
    api();
    const { user, card } = await play();
    // axe can't look into a cross-origin frame in jsdom: the card's header is the part that is ours.
    await expectAccessible(card.querySelector("header") as HTMLElement);
    await user.click(within(card).getByRole("button", { name: "Pop the player out of the sidebar" }));
    await expectAccessible((await player()).querySelector("header") as HTMLElement);
  });
});

describe("the sound popover", () => {
  it("is in the body, above the player, with the controls and a way to Settings", async () => {
    const calls = api().calls;
    const { user } = await play();
    const speaker = (await screen.findAllByRole("button")).find(
      (button) => button.getAttribute("aria-haspopup") === "dialog",
    );
    expect(speaker).toBeTruthy();
    await user.pointer({ keys: "[MouseRight]", target: speaker });
    const dialog = await screen.findByRole("dialog", { name: "Sound" });
    expect(dialog.parentElement).toBe(document.body);
    expect(dialog.className).toContain("z-(--layer-popover)");
    expect(dialog.className).toContain("fixed");
    expect((await player()).className).toContain("z-(--layer-media)");
    for (const name of ["Softer while I type", "Follow my theme", "Mute during meetings"])
      expect(within(dialog).getByRole("switch", { name })).toBeInTheDocument();
    expect(within(dialog).queryByRole("switch", { name: "Sound on" })).not.toBeInTheDocument();
    expect(
      within(dialog)
        .getAllByRole("radio")
        .map((r) => r.textContent),
    ).toEqual(["Fixture radioPlays from YouTube", "Die Heinzelmännchen"]);
    expect(within(dialog).queryByRole("radio", { name: /^Off/ })).not.toBeInTheDocument();
    const settingsShortcut = within(dialog).getByRole("link", { name: "More in Settings" });
    expect(settingsShortcut).toHaveAttribute("href", "/?settings=hz");
    expect(settingsShortcut.querySelector("svg")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("switch", { name: "Softer while I type" }));
    await waitFor(() =>
      expect(
        calls.some((c) => c.url.includes("/system/config/set") && c.url.includes("key=system.sound.duck_while_typing")),
      ).toBe(true),
    );
    await expectAccessible(dialog);
  });

  it("choosing a real soundscape selects it when the configured choice is off", async () => {
    const calls = api("off").calls;
    const user = userEvent.setup();
    renderAt("/");
    await user.click(await screen.findByRole("button", { name: "Choose a soundscape" }));
    const dialog = await screen.findByRole("dialog", { name: "Sound" });
    await user.click(within(dialog).getByRole("radio", { name: /^Fixture radio/ }));
    await waitFor(() => expect(calls.some((c) => c.url.includes("/system/sound/use?name=fixture-radio"))).toBe(true));
  });
});

describe("placement", () => {
  const view = { width: 1000, height: 700 };
  const size = { width: 288, height: 400 };
  it("keeps the popover inside the window, shifted in from the left edge", () => {
    const at = placePopover({ left: 10, right: 40, top: 650, bottom: 690 }, size, "above", view);
    expect(at.left).toBeGreaterThanOrEqual(8);
    expect(at.top).toBeGreaterThanOrEqual(8);
    expect(at.left + size.width).toBeLessThanOrEqual(view.width - 8);
  });
  it("goes below the anchor when there is no room above, and beside the rail", () => {
    expect(placePopover({ left: 600, right: 640, top: 100, bottom: 140 }, size, "above", view).top).toBe(146);
    const beside = placePopover({ left: 0, right: 56, top: 600, bottom: 640 }, size, "right", view);
    expect(beside.left).toBe(64);
    expect(beside.top + size.height).toBeLessThanOrEqual(view.height - 8);
  });
  it("flips to the left of an anchor at the window's right edge", () => {
    expect(placePopover({ left: 900, right: 960, top: 600, bottom: 640 }, size, "right", view).left).toBe(604);
  });
  it("clamps a floating card to the window and recognises the dock spot", () => {
    expect(clampToWindow(-50, 900, { width: 288, height: 190 }, view)).toEqual({ x: 0, y: 510 });
    expect(nearSlot(30, 530, { left: 0, top: 500 })).toBe(true);
    expect(nearSlot(300, 100, { left: 0, top: 500 })).toBe(false);
  });
});

describe("the minimized player", () => {
  const HIDE = "Hide the player (sound keeps playing)";
  const speaker = (name: string | RegExp = "Show the player") => screen.getByRole("button", { name });
  const stored = () => JSON.parse(localStorage.getItem("hz.sound.player") ?? "{}") as Record<string, unknown>;

  it("hides without stopping; the speaker brings it back, and the next click opens the picker", async () => {
    api();
    const { user, card } = await play();
    const frame = card.querySelector("iframe");
    await user.click(within(card).getByRole("button", { name: HIDE }));
    expect(card).not.toBeVisible();
    expect(card.querySelector("iframe")).toBe(frame);
    expect(soundState()).toMatchObject({ playing: true, started: true });
    expect(dockSlot().style.height).toBe("");
    expect(stored().minimized).toBe(true);
    await user.click(speaker());
    expect(card).toBeVisible();
    expect(card.querySelector("iframe")).toBe(frame);
    expect(screen.queryByRole("dialog", { name: "Sound" })).toBeNull();
    expect(stored().minimized).toBe(false);
    await user.click(speaker("Choose a soundscape"));
    expect(screen.getByRole("dialog", { name: "Sound" })).toBeInTheDocument();
  });

  it("keeps a floating card's place", async () => {
    api();
    const { user, card } = await play();
    act(() => setFloating(120, 90));
    await user.click(within(card).getByRole("button", { name: HIDE }));
    expect(stored()).toMatchObject({ docked: false, x: 120, y: 90, minimized: true });
    await user.click(speaker());
    expect(card).toBeVisible();
    expect(card.style.left).toBe("120px");
    expect(card.style.top).toBe("90px");
  });

  it("stays minimized when the sound starts by itself after a reload, until something is picked", async () => {
    setMinimized(true);
    api();
    renderAt("/");
    await screen.findByRole("button", { name: "Choose a soundscape" });
    act(() => resume("fixture-radio"));
    const card = await screen.findByLabelText("Fixture radio player", { selector: "section" });
    expect(card).not.toBeVisible();
    const user = userEvent.setup();
    await user.click(speaker());
    expect(card).toBeVisible();
  });

  it("remembers being minimized in a fresh page", async () => {
    localStorage.setItem("hz.sound.player", JSON.stringify({ docked: true, minimized: true }));
    vi.resetModules();
    const fresh = await import("./dock");
    const { renderHook } = await import("@testing-library/react");
    expect(renderHook(() => fresh.useDockPref()).result.current.minimized).toBe(true);
  });

  it("shows the player again for a soundscape picked from the list", async () => {
    api();
    const { user, card } = await play();
    await user.click(within(card).getByRole("button", { name: HIDE }));
    fireEvent.contextMenu(speaker()); // long press or right click still opens the picker directly
    await user.click(
      within(await screen.findByRole("dialog", { name: "Sound" })).getByRole("radio", { name: /Fixture radio/ }),
    );
    expect(card).toBeVisible();
  });
});
