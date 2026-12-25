import { describe, expect, it } from "vitest";
import { contributionIsActive, contributionPath, leadingEntry } from "./navigation";

const current = { pathname: "/doctor", search: "?view=probe&panel=chat", hash: "#details" };
describe("contributed navigation", () => {
  it("opens an unknown provider's panel without discarding the current page or filters", () => {
    expect(contributionPath("/?panel=unforeseen:inspector", current)).toBe(
      "/doctor?view=probe&panel=unforeseen%3Ainspector#details",
    );
  });
  it("preserves explicitly selected pages and non-panel destinations", () => {
    for (const path of [
      "/plugins/unforeseen/page",
      "/?settings=unforeseen",
      "/doctor?panel=unforeseen:inspector",
      "/?panel=x#anchor",
    ])
      expect(contributionPath(path, current)).toBe(path);
  });

  it("matches only the selected query panel and keeps ordinary route matching", () => {
    expect(contributionIsActive("/?panel=clock", current, true)).toBe(false);
    expect(contributionIsActive("/?panel=chat", current, false)).toBe(true);
    expect(contributionIsActive("/?panel=clock", { ...current, search: "?view=probe" }, true)).toBe(false);
    expect(contributionIsActive("/doctor", current, true)).toBe(true);
    expect(contributionIsActive("/settings", current, false)).toBe(false);
    expect(contributionIsActive("/doctor?panel=conditions", { ...current, search: "?panel=chat" }, true)).toBe(false);
    expect(
      contributionIsActive("/doctor?panel=conditions", { ...current, search: "?panel=conditions&view=probe" }, true),
    ).toBe(true);
    expect(contributionIsActive("/doctor?panel=conditions", { ...current, search: "?view=probe" }, true)).toBe(false);
    expect(contributionIsActive("/doctor?panel=conditions", { ...current, search: "?panel=conditions" }, false)).toBe(
      false,
    );
  });
});

describe("the entry of a plugin's other pages", () => {
  const pages = [
    { module: "media", slot: "page", route: "/media" },
    { module: "media", slot: "page", route: "/media/plan" },
    { module: "media", slot: "page", route: "/media/plan/week" },
    { module: "media", slot: "page", route: "/connections" },
    { module: "media", slot: "sidebar", route: null },
    { module: "harbor", slot: "page", route: "/media-harbor" },
  ];
  const home = { id: "home", module: "media", path: "/media" };
  const plan = { id: "plan", module: "media", path: "/media/plan?view=list" };
  const harbor = { id: "harbor", module: "harbor", path: "/doctor?panel=harbor" };

  it("is the plugin's only one, wherever its page lies", () => {
    for (const route of ["/media", "/media/plan", "/media/plan/week", "/connections"])
      expect(leadingEntry([harbor, home], pages, route)).toBe("home");
    expect(leadingEntry([harbor, home], pages, "/media-harbor")).toBe("harbor");
  });
  it("is the nearest of several, and none where they are equally far", () => {
    expect(leadingEntry([home, plan], pages, "/media/plan/week")).toBe("plan");
    expect(leadingEntry([home, plan], pages, "/media")).toBe("home");
    expect(leadingEntry([home, plan], pages, "/connections")).toBeNull();
    expect(leadingEntry([plan, { ...plan, id: "again" }], pages, "/media/plan/week")).toBeNull();
  });
  it("is none on a page that no plugin declares, and never one that only opens a panel", () => {
    expect(leadingEntry([home], pages, "/doctor")).toBeNull();
    expect(leadingEntry([home], pages, "/media/unknown")).toBeNull();
    expect(leadingEntry([{ ...home, path: "/?panel=media:inspector" }], pages, "/media/plan")).toBeNull();
  });
});
