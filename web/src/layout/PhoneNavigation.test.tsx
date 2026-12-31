// The phone's navigation: everything the rail of icons offered, from the bottom bar with one tap or from its drawer.
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SchemaNavEntry } from "@/api/client";
import { everyday, shell } from "@/test/fixtures";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { mostUsed, noteUse } from "./navUse";
import { fitBar, noteButton, tightTop } from "./phoneBar";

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
const stream = { provider: "youtube", video: "x", embed_url: "about:blank", watch_url: "https://example.com/" };
const raining = {
  selected: "rain",
  effective: "rain",
  soundscapes: [{ name: "rain", title: "Rain", kind: "stream", stream, selected: true, effective: true }],
  signals: {},
  volume: 50,
  follow_theme: false,
  mute_in_meetings: false,
  duck_while_typing: false,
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

  it("opens My profile and Settings in two presses each without going through the account menu", async () => {
    mockApi(answers);
    const user = userEvent.setup();
    const { router } = renderAt("/doctor");
    for (const name of ["My profile", "Settings"]) {
      await user.click((await quick()).getByRole("button", { name: /^Open navigation/ }));
      const drawer = await screen.findByRole("dialog", { name: "Main" });
      await user.click(within(drawer).getByRole("link", { name, exact: true }));
      await waitFor(() => expect(drawer).not.toHaveAttribute("open"));
      expect(router.state.location.pathname).toBe("/profile");
    }
    expect(await screen.findByRole("dialog", { name: "Settings" })).toBeVisible();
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
    expect([320, 360, 390, 430, 479].map((width) => fitBar(width, false).entries)).toEqual([1, 2, 2, 3, 4]);
  });

  it("plays and pauses a chosen sound with one tap, as the rail did; its player is in the drawer", async () => {
    mockApi({ ...answers, "/api/system/sound/list": raining });
    const user = userEvent.setup();
    renderAt("/doctor");
    const bar = await quick();
    await user.click(await bar.findByRole("button", { name: "Play Rain" }));
    await user.click(await bar.findByRole("button", { name: "Pause Rain" }));
    expect(await bar.findByRole("button", { name: "Play Rain" })).toBeInTheDocument();
    // It takes the place of one entry, so the bar never grows beyond its screen.
    expect(bar.getByRole("link", { name: "Alpha" })).toBeInTheDocument();
    expect(bar.queryByRole("link", { name: "Beta" })).not.toBeInTheDocument();
    expect([320, 390].map((width) => fitBar(width, true).entries)).toEqual([0, 1]);
  });

  it("learns from every way an entry is opened", async () => {
    mockApi(answers);
    renderAt("/team");
    await quick();
    await waitFor(() => expect(JSON.parse(localStorage.getItem("hz.nav.used") ?? "{}")).toEqual({ "/team": 1 }));
  });
});

describe("what the bar gives up with larger text", () => {
  const shown = (width: number, sound: boolean, button?: number) => {
    const { entries, ...bar } = fitBar(width, sound, button);
    return [...Object.entries(bar).flatMap(([name, there]) => (there ? [name] : [])), ...(entries ? [entries] : [])];
  };

  it("keeps the countdown and More: entries go first, then Search, Notifications, Today, and Pause last", () => {
    const all = ["today", "notifications", "search"];
    // Page zoom makes the screen narrower: 390 px at 100, 125, 150, 175 and 200 %.
    expect([390, 312, 260, 223, 195].map((width) => shown(width, false))).toEqual([
      [...all, 2],
      all,
      all,
      ["today", "notifications"],
      ["today"],
    ]);
    expect([390, 312, 260, 223, 195, 160].map((width) => shown(width, true))).toEqual([
      ["sound", ...all, 1],
      ["sound", ...all],
      ["sound", "today", "notifications"],
      ["sound", "today"],
      ["sound"],
      [],
    ]);
    // Larger text makes the buttons larger: 24 px instead of 16 is a button of 66.
    expect(shown(390, false, 66)).toEqual(all);
    expect(shown(320, false, 66)).toEqual(["today"]);
    // Whatever stands there leaves room for two items and the edges.
    for (const button of [44, 55, 66, 88])
      for (let width = 150; width < 480; width++)
        for (const sound of [false, true]) {
          const { entries, ...bar } = fitBar(width, sound, button);
          const taken = (1 + entries + Object.values(bar).filter(Boolean).length) * button;
          if (width >= (84 / 44) * button + button)
            expect(width - taken).toBeGreaterThanOrEqual((84 / 44) * button - 0.01);
        }
  });

  it("never puts the countdown under More, also while the footer has measured less room than it needs", async () => {
    // Beside a navigation that has not given way yet: 50 px for items of 36.
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
      const width = this.tagName === "FOOTER" ? 50 : this.hasAttribute("data-footer-content") ? 36 : 0;
      return new DOMRect(0, 0, width, 24);
    });
    mockApi(answers);
    renderAt("/doctor");
    await quick();
    const footer = await screen.findByRole("contentinfo");
    const part = (id: string) => footer.querySelector(`[data-footer-part="${id}"]`);
    await waitFor(() => expect(part("@health")).toHaveAttribute("data-footer-hidden", "overflow"));
    expect(part("@meeting")).not.toHaveAttribute("inert");
    expect(part("@meeting")).not.toHaveAttribute("data-footer-hidden");
    expect(part("@more")).not.toHaveAttribute("inert");
    vi.restoreAllMocks();
  });

  it("measures its own button, and has in the drawer by name what left the bar", async () => {
    const measured = vi
      .spyOn(HTMLButtonElement.prototype, "getBoundingClientRect")
      .mockReturnValue(new DOMRect(0, 0, 88, 88));
    mockApi(answers);
    const user = userEvent.setup();
    renderAt("/doctor");
    const bar = await quick();
    await waitFor(() => expect(bar.queryByRole("button", { name: /^Search/ })).not.toBeInTheDocument());
    expect(bar.queryByRole("button", { name: /^Notifications/ })).not.toBeInTheDocument();
    // The calendar has given up its place in the top bar too, and is under its More.
    expect(tightTop(390, 88)).toBe(true);
    expect(tightTop(390, 44)).toBe(false);
    expect(screen.queryByRole("button", { name: "Open calendar" })).not.toBeInTheDocument();
    await user.click(await bar.findByRole("button", { name: /^Open navigation/ }));
    const drawer = within(await screen.findByRole("dialog", { name: "Main" }));
    for (const name of [/^Notifications/, /^Search/]) expect(drawer.getByRole("button", { name })).toBeInTheDocument();
    await user.click(drawer.getByRole("button", { name: /^Search/ }));
    expect(await screen.findByRole("dialog", { name: /^Search navigation/ })).toBeInTheDocument();
    measured.mockRestore();
    noteButton(44);
  });

  it("has Pause by its name first in the drawer once the bar has no room for it", async () => {
    widthOf(160); // 320 px at 200 %
    mockApi({ ...answers, "/api/system/sound/list": raining });
    const user = userEvent.setup();
    renderAt("/doctor");
    const bar = await quick();
    await user.click(await bar.findByRole("button", { name: /^Open navigation/ }));
    const drawer = within(await screen.findByRole("dialog", { name: "Main" }));
    await user.click(await drawer.findByRole("button", { name: "Play Rain" }));
    const pause = await drawer.findByRole("button", { name: "Pause Rain" });
    expect(bar.queryByRole("button", { name: /Rain$/ })).not.toBeInTheDocument();
    const rows = within(drawer.getByRole("navigation", { name: "Main" })).getAllByRole("listitem");
    expect(rows[0]).toContainElement(pause);
    await user.click(pause);
    expect(await drawer.findByRole("button", { name: "Play Rain" })).toBeInTheDocument();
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
