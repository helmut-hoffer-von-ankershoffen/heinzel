// The phone's navigation: everything the rail of icons offered, from the bottom bar with one tap or from its drawer.
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SchemaNavEntry } from "@/api/client";
import { everyday, shell } from "@/test/fixtures";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { mostUsed, noteUse } from "./navUse";
import { roomFor } from "./PhoneNavigation";

const plugin = (name: string, title: string, order: number, waiting_label: string | null = null): SchemaNavEntry => ({
  id: `${name}:main`,
  module: name,
  declared: true,
  plugin: `heinzel-${name}`,
  title,
  icon: "star",
  icon_src: null,
  order,
  settings: null,
  sidebar: { kind: "navigate", path: `/?panel=${name}:page` },
  waiting_label,
  problem: null,
});
const plugins = [plugin("alpha", "Alpha", 1), plugin("beta", "Beta", 2), plugin("gamma", "Gamma", 3, "to read")];
const width = window.innerWidth;
const widthOf = (px: number) => Object.defineProperty(window, "innerWidth", { configurable: true, value: px });

beforeEach(() => {
  localStorage.clear();
  widthOf(390);
});
afterEach(() => {
  vi.unstubAllGlobals();
  widthOf(width);
  localStorage.clear();
});

const answers = {
  ...shell,
  "/api/system/expert": everyday,
  "/api/system/ui/navigation": plugins,
  "/api/system/ui/waiting": [{ id: "gamma:main", count: 5, problem: null }],
};
const quick = async () => within(await screen.findByRole("navigation", { name: "Quick navigation" }));

describe("the phone's navigation", () => {
  it.each([undefined, { mobileWorkspace: true }])("replaces the rail in every phone (bridge: %s)", async (bridge) => {
    vi.stubGlobal("heinzelDesktop", bridge);
    mockApi(answers);
    const { container, unmount } = renderAt("/doctor");
    const bar = await quick();
    expect(bar.getByRole("link", { name: "Today" })).toHaveAttribute("href", "/");
    expect(bar.getByRole("button", { name: /^Notifications/ })).toBeInTheDocument();
    expect(bar.getByRole("button", { name: /^Search/ })).toBeInTheDocument();
    expect(await bar.findByRole("link", { name: "Alpha" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Expand navigation" })).not.toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /^Open navigation/ })).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Open calendar" })).toBeInTheDocument();
    await expectAccessible(container);
    unmount();
    if (bridge) return;
    widthOf(480);
    renderAt("/doctor");
    expect(await screen.findByRole("button", { name: "Expand navigation" })).toBeInTheDocument();
    expect(screen.queryByRole("navigation", { name: "Quick navigation" })).not.toBeInTheDocument();
  });

  it("opens every entry of the rail by its name, with Close where the menu button was", async () => {
    mockApi(answers);
    const user = userEvent.setup();
    renderAt("/doctor");
    const bar = await quick();
    await user.click(await bar.findByRole("button", { name: "Open navigation, 5 waiting" }));
    const drawer = within(await screen.findByRole("dialog", { name: "Main" }));
    for (const name of ["Heinzelmännchen", "Team graph", "Team roster", "Alpha", "Beta", "Gamma, 5 to read"])
      expect(await drawer.findByRole("link", { name })).toBeInTheDocument();
    for (const name of ["Choose a soundscape", "Switch between light and dark"])
      expect(drawer.getByRole("button", { name })).toBeInTheDocument();
    const close = drawer.getByRole("button", { name: "Close" });
    expect(close.nextElementSibling).toBe(drawer.getByTitle(/^Mira Example/));
    // What the bar behind it has is not said twice.
    expect(drawer.queryByRole("link", { name: "Today" })).not.toBeInTheDocument();
    await user.click(close);
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Main" })).not.toBeInTheDocument());
  });

  it("holds the entries this person opens most, each at its place, and only as many as fit", async () => {
    for (let times = 0; times < 3; times++) noteUse("gamma:main");
    noteUse("/team");
    mockApi(answers);
    renderAt("/doctor");
    const bar = await quick();
    const gamma = await bar.findByRole("link", { name: "Gamma, 5 to read" });
    expect(within(gamma).getByText("5")).toBeInTheDocument();
    expect(await bar.findByRole("link", { name: "Team roster" })).toBeInTheDocument();
    expect(bar.queryByRole("link", { name: "Alpha" })).not.toBeInTheDocument();
    // The number stands on the entry itself, so the menu button does not repeat it.
    expect(bar.getByRole("button", { name: "Open navigation" })).toBeInTheDocument();
    expect([360, 390, 430, 479].map((width) => roomFor(width))).toEqual([2, 2, 3, 4]);
    expect(roomFor(320)).toBe(1);
  });

  it("plays and pauses a chosen sound with one tap, as the rail did; its player is in the drawer", async () => {
    const stream = { provider: "youtube", video: "x", embed_url: "about:blank", watch_url: "https://example.com/" };
    const rain = { name: "rain", title: "Rain", kind: "stream", stream, selected: true, effective: true };
    mockApi({
      ...answers,
      "/api/system/sound/list": {
        selected: "rain",
        effective: "rain",
        soundscapes: [rain],
        signals: {},
        volume: 50,
        follow_theme: false,
        mute_in_meetings: false,
        duck_while_typing: false,
      },
    });
    const user = userEvent.setup();
    renderAt("/doctor");
    const bar = await quick();
    await user.click(await bar.findByRole("button", { name: "Play Rain" }));
    await user.click(await bar.findByRole("button", { name: "Pause Rain" }));
    expect(await bar.findByRole("button", { name: "Play Rain" })).toBeInTheDocument();
    // It takes the place of one entry, so the bar never grows beyond its screen.
    expect(bar.getByRole("link", { name: "Alpha" })).toBeInTheDocument();
    expect(bar.queryByRole("link", { name: "Beta" })).not.toBeInTheDocument();
    expect(roomFor(390, true)).toBe(1);
    expect(roomFor(320, true)).toBe(0);
  });

  it("learns from every way an entry is opened", async () => {
    mockApi(answers);
    renderAt("/team");
    await quick();
    await waitFor(() => expect(JSON.parse(localStorage.getItem("hz.nav.used") ?? "{}")).toEqual({ "/team": 1 }));
  });
});

describe("what is used most", () => {
  it("keeps the given order, prefers the first when nothing was used, and forgets old habits", () => {
    expect(mostUsed(["a", "b", "c"], 2)).toEqual(["a", "b"]);
    noteUse("c");
    expect(mostUsed(["a", "b", "c"], 2)).toEqual(["a", "c"]);
    for (let times = 0; times < 39; times++) noteUse("a");
    noteUse("a"); // the fortieth halves every number
    expect(JSON.parse(localStorage.getItem("hz.nav.used") ?? "{}")).toEqual({ a: 20 });
    expect(mostUsed([], 3)).toEqual([]);
    expect(mostUsed(["a"], -1)).toEqual([]);
  });

  it.each(["not json", "[]", '{"b":"many"}', "null"])("starts afresh with unreadable storage (%s)", (saved) => {
    localStorage.setItem("hz.nav.used", saved);
    expect(mostUsed(["a", "b"], 1)).toEqual(["a"]);
    noteUse("b");
    expect(mostUsed(["a", "b"], 1)).toEqual(["b"]);
  });
});
