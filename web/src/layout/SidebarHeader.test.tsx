import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { acmeTheme, config, everyday, shell, theme, themeList } from "@/test/fixtures";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

/** The swarm's figures inside `root`: the product mark is a team, never one Heinzel. */
const figures = (root: HTMLElement) =>
  within(root).getByTestId("heinzel-swarm").querySelectorAll(":scope > g[transform]").length;

describe("Sidebar header", () => {
  it("keeps Close next to the navigation controls in the built-in mobile drawer", async () => {
    const width = window.innerWidth;
    vi.stubGlobal("heinzelDesktop", { mobileWorkspace: true });
    Object.defineProperty(window, "innerWidth", { configurable: true, value: 390 });
    try {
      mockApi({ ...shell, "/api/system/expert": everyday, "/api/system/theme/list": themeList("default") });
      const user = userEvent.setup();
      renderAt("/doctor");
      await user.click(screen.getByRole("button", { name: "Open navigation" }));
      const drawer = await screen.findByRole("dialog", { name: "Main" });
      const home = await within(drawer).findByRole("link", { name: "Today" });
      const close = within(drawer).getByRole("button", { name: "Close" });
      expect(home).toHaveAttribute("href", "/");
      expect(close.parentElement).toBe(home.parentElement);
      expect(within(drawer).queryByRole("link", { name: "Heinzelmännchen home" })).toBeNull();
      expect(within(drawer).queryByRole("button", { name: "Collapse navigation" })).toBeNull();
      await user.click(close);
      expect(screen.queryByRole("dialog", { name: "Main" })).toBeNull();
      // Native dialog focus restoration is checked in the browser fixture.
    } finally {
      vi.unstubAllGlobals();
      Object.defineProperty(window, "innerWidth", { configurable: true, value: width });
    }
  });

  it("omits the built-in brand row, keeps the team link and preserves the collapsed rail mark", async () => {
    mockApi({
      ...shell,
      "/api/system/expert": everyday,
      "/api/system/theme/list": themeList("default", [theme()]),
    });
    const user = userEvent.setup();
    renderAt("/doctor");
    const navigation = screen.getByRole("complementary", { name: "Main" });
    const home = await within(navigation).findByRole("link", { name: "Today" });
    expect(home).toHaveAttribute("href", "/");
    expect(within(navigation).queryByTestId("heinzel-wordmark")).toBeNull();
    // The Heinzels screen is several Heinzels too: its navigation icon is the team glyph, not one face.
    const heinzels = await within(navigation).findByRole("link", { name: "Heinzelmännchen" });
    expect(heinzels).toHaveAttribute("href", "/heinzel");
    expect(within(heinzels).getByTestId("heinzel-team")).toBeInTheDocument();
    // The collapse button is the top bar's icon button (36 px) with a 44 px hit area around it.
    const collapse = within(navigation).getByRole("button", { name: "Collapse navigation" });
    expect(collapse.parentElement).toBe(home.parentElement);
    expect(collapse).toHaveClass("size-9", "before:-inset-1");
    await expectAccessible(navigation);
    await user.click(collapse);
    const expand = within(navigation).getByRole("button", { name: "Expand navigation" });
    expect(within(expand).getByTestId("heinzel-swarm")).toHaveClass("size-7");
    expect(figures(expand)).toBe(5);
    expect(within(navigation).getByRole("link", { name: "Heinzelmännchen" })).toContainElement(
      within(navigation).getByTestId("heinzel-team"),
    );
  });

  it.each([
    ["on", true],
    ["off", false],
  ])("shows the theme's mark beside the team name only when asked (%s), once in each layout", async (_, asked) => {
    mockApi({
      ...shell,
      "/api/system/expert": everyday,
      "/api/system/theme/list": themeList("acme", [theme(), { ...acmeTheme, mark_beside_team_name: asked }]),
      "/api/system/config/show": { ...config, settings: [{ section: "team", key: "name", value: "Test Team" }] },
    });
    const user = userEvent.setup();
    renderAt("/doctor");
    const navigation = screen.getByRole("complementary", { name: "Main" });
    const marks = () => navigation.querySelectorAll(`img[src="${acmeTheme.logo?.mark}"]`);
    const brand = await within(navigation).findByRole("link", { name: "Test Team" });
    await within(navigation).findByRole("button", { name: "Collapse navigation" });
    await vi.waitFor(() => expect(marks()).toHaveLength(asked ? 1 : 0));
    if (asked) expect(brand).toContainElement(marks()[0] as HTMLElement);
    await expectAccessible(navigation);
    await user.click(within(navigation).getByRole("button", { name: "Collapse navigation" }));
    expect(marks()).toHaveLength(1);
    expect(within(navigation).getByRole("button", { name: "Expand navigation" })).toContainElement(
      marks()[0] as HTMLElement,
    );
  });

  it("shows the mark once in the phone's navigation drawer", async () => {
    const width = window.innerWidth;
    vi.stubGlobal("heinzelDesktop", { mobileWorkspace: true });
    Object.defineProperty(window, "innerWidth", { configurable: true, value: 390 });
    try {
      mockApi({
        ...shell,
        "/api/system/expert": everyday,
        "/api/system/theme/list": themeList("acme", [theme(), { ...acmeTheme, mark_beside_team_name: true }]),
        "/api/system/config/show": { ...config, settings: [{ section: "team", key: "name", value: "Test Team" }] },
      });
      const user = userEvent.setup();
      renderAt("/doctor");
      await user.click(screen.getByRole("button", { name: "Open navigation" }));
      const drawer = await screen.findByRole("dialog", { name: "Main" });
      const brand = await within(drawer).findByRole("link", { name: "Test Team" });
      const marks = () => document.querySelectorAll(`img[src="${acmeTheme.logo?.mark}"]`);
      await vi.waitFor(() => expect(marks()).toHaveLength(1));
      expect(brand).toContainElement(marks()[0] as HTMLElement);
    } finally {
      vi.unstubAllGlobals();
      Object.defineProperty(window, "innerWidth", { configurable: true, value: width });
    }
  });
});
