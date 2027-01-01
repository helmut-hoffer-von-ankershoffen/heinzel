import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Palette } from "lucide-react";
import { describe, expect, it } from "vitest";
import type { SchemaNavEntry, SchemaPluginInfo } from "@/api/client";
import { ICONS } from "@/components/Contributions";
import type { ViewEntry } from "@/plugins/Views";
import { config, shell } from "@/test/fixtures";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { sourceLabel } from "./PluginsSection";
import { pageOf, settingsNav } from "./settingsSections";

const provider: SchemaPluginInfo = {
  name: "harbor",
  distribution: "heinzel-harbor",
  version: "1.0.0",
  modules: ["harbor"],
  summary: "Local conditions.",
  first_party: false,
  enabled: true,
  error: null,
  source_kind: "git",
  source_url: null,
  revision: null,
  homepage: null,
  layers: [],
  capabilities: [],
  playbooks: [],
  themes: [],
  kinds: [],
};
const entry: SchemaNavEntry = {
  id: "harbor:conditions",
  module: "harbor",
  plugin: "heinzel-harbor",
  title: "Local conditions",
  icon: "cloud-sun",
  declared: true,
  order: 50,
  settings: { group: "preferences", sections: ["harbor"] },
  sidebar: { kind: "navigate", path: "/doctor?panel=conditions" },
};
const answers = {
  ...shell,
  "/api/system/plugin/list": [provider],
  "/api/system/ui/navigation": [entry],
  "/api/system/config/show": {
    ...config,
    settings: [
      ...config.settings,
      {
        section: "harbor",
        key: "place",
        value: "Lisbon",
        default: "Lisbon",
        source: "default",
        env: "HZ_HARBOR__PLACE",
        description: "The location to display.",
        section_title: "Conditions service",
        json_schema: { type: "string", title: "Weather location" },
      },
    ],
  },
};

describe("navigation declared by any installed provider", () => {
  it("preserves provider titles and gives legacy theme/weather preferences semantic closed icons", () => {
    const theme = {
      ...provider,
      name: "acme",
      distribution: "heinzel-acme",
      modules: ["acme"],
      kinds: ["theme" as const],
    };
    const weather = { ...provider, capabilities: ["field-notes:weather"] };
    const legacy = (module: string): SchemaNavEntry => ({
      ...entry,
      id: `${module}:@settings`,
      module,
      plugin: `heinzel-${module}`,
      title: module === "harbor" ? "Weather" : "ACME",
      icon: "code",
      declared: false,
      settings: { sections: [module], group: "preferences" },
    });
    const nav = settingsNav(["acme", "harbor"], [theme, weather], [legacy("acme"), legacy("harbor")]);
    expect(nav.pages.find((page) => page.id === "acme:@settings")).toMatchObject({ title: "ACME", icon: Palette });
    expect(nav.pages.find((page) => page.id === "harbor:@settings")).toMatchObject({
      title: "Weather",
      icon: ICONS["cloud-sun"],
    });
    const declared = settingsNav(["harbor"], [weather], [{ ...entry, title: "weather", icon: "code" }]);
    expect(declared.pages.find((page) => page.id === entry.id)).toMatchObject({ title: "weather", icon: ICONS.code });
    const mixedCase = settingsNav(["harbor"], [weather], [{ ...entry, title: "eBay settings" }]);
    expect(mixedCase.pages.find((page) => page.id === entry.id)?.title).toBe("eBay settings");
  });

  it("renders ACME and Weather preference labels with semantic icons in the actual Settings navigation", async () => {
    const theme = {
      ...provider,
      name: "acme",
      distribution: "heinzel-acme",
      modules: ["acme"],
      kinds: ["theme" as const],
    };
    const weather = {
      ...provider,
      name: "weather",
      distribution: "heinzel-weather",
      modules: ["weather"],
      capabilities: ["openmeteo:weather"],
    };
    const navigation = ["acme", "weather"].map(
      (name): SchemaNavEntry => ({
        ...entry,
        id: `${name}:@settings`,
        module: name,
        plugin: `heinzel-${name}`,
        title: name === "acme" ? "ACME" : "Weather",
        icon: "code",
        declared: false,
        settings: { group: "preferences", sections: [name] },
      }),
    );
    mockApi({
      ...answers,
      "/api/system/plugin/list": [theme, weather],
      "/api/system/ui/navigation": navigation,
      "/api/system/config/show": { ...config, settings: [] },
    });
    renderAt("/doctor?settings=acme:@settings");
    const dialog = await screen.findByRole("dialog", { name: "Settings" });
    const nav = await within(dialog).findByRole("navigation", { name: "Settings" });
    const acme = await within(nav).findByRole("button", { name: "ACME" });
    const forecast = within(nav).getByRole("button", { name: "Weather" });
    expect(acme.querySelector(".lucide-palette")).toBeInTheDocument();
    expect(forecast.querySelector(".lucide-cloud-sun")).toBeInTheDocument();
    expect(acme.querySelector(".lucide-code")).not.toBeInTheDocument();
    await userEvent.setup().click(forecast);
    expect(await within(dialog).findByRole("heading", { name: "Weather" })).toBeInTheDocument();
  });

  it("offers the same provider and every host page through the compact page selector", async () => {
    mockApi(answers);
    const user = userEvent.setup();
    renderAt("/doctor?settings=appearance");
    const dialog = await screen.findByRole("dialog", { name: "Settings" });
    const picker = await within(dialog).findByRole("combobox", { name: "Settings page" });
    expect(within(picker).getByRole("option", { name: "Local conditions" })).toBeInTheDocument();
    expect(within(picker).getByRole("option", { name: "Configuration files" })).toBeInTheDocument();
    await user.selectOptions(picker, entry.id);
    expect(await within(dialog).findByLabelText("Weather location")).toHaveValue("Lisbon");
    expect(picker).toHaveValue(entry.id);
    await user.type(within(dialog).getByRole("searchbox"), "location");
    expect(await within(dialog).findByRole("heading", { name: "Matching settings" })).toBeInTheDocument();
    await user.clear(within(dialog).getByRole("searchbox"));
    await user.selectOptions(picker, "appearance");
    expect(within(dialog).getByRole("searchbox")).toHaveValue("");
    expect(await within(dialog).findByRole("radiogroup", { name: "Mode" })).toBeInTheDocument();
  });

  it("uses declared title/icon in settings and the same declared route in full and collapsed navigation", async () => {
    mockApi(answers);
    const user = userEvent.setup();
    const view = renderAt("/doctor?settings=harbor");
    const dialog = await screen.findByRole("dialog", { name: "Settings" });
    const settingsNav = await within(dialog).findByRole("navigation", { name: "Settings" });
    const settingsEntry = await within(settingsNav).findByRole("button", { name: "Local conditions" });
    expect(settingsEntry.querySelector("svg")).toHaveClass("lucide-cloud-sun");
    expect(await within(dialog).findByLabelText("Weather location")).toHaveValue("Lisbon");
    expect(within(dialog).getByRole("region", { name: "Conditions service" })).toBeInTheDocument();
    expect(within(dialog).queryByText("Private", { exact: true })).not.toBeInTheDocument();
    expect(within(dialog).getAllByText("source not reported yet", { exact: true }).length).toBeGreaterThan(0);
    await user.click(within(dialog).getByRole("button", { name: "Close settings" }));
    const link = screen.getByRole("link", { name: "Local conditions" });
    expect(link).toHaveAttribute("href", "/doctor?panel=conditions");
    await user.click(screen.getByRole("button", { name: "Collapse navigation" }));
    expect(screen.getByRole("link", { name: "Local conditions" })).toHaveAttribute("href", "/doctor?panel=conditions");
    await expectAccessible(view.container);
  });

  it("marks only the selected provider panel in expanded and compact navigation", async () => {
    const clock = {
      ...entry,
      id: "harbor:clock",
      title: "World Clock",
      sidebar: { kind: "navigate" as const, path: "/?panel=clock" },
    };
    const conditions = {
      ...entry,
      title: "Local conditions",
      sidebar: { kind: "navigate" as const, path: "/?panel=conditions" },
    };
    mockApi({ ...answers, "/api/system/ui/navigation": [clock, conditions] });
    renderAt("/doctor?panel=conditions");

    expect(await screen.findByRole("link", { name: "Local conditions" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "World Clock" })).not.toHaveAttribute("aria-current");
    await userEvent.setup().click(screen.getByRole("button", { name: "Collapse navigation" }));
    expect(screen.getByRole("link", { name: "Local conditions" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "World Clock" })).not.toHaveAttribute("aria-current");
  });

  it("shows how many things wait on the entry, says it in words, and asks no plugin that does not count", async () => {
    const counted = { ...entry, waiting_label: "to read" };
    let count = 3;
    const { calls } = mockApi({
      ...answers,
      "/api/system/ui/navigation": [counted],
      "/api/system/ui/waiting": () => [{ id: entry.id, count, problem: null }],
    });
    const user = userEvent.setup();
    const { unmount } = renderAt("/doctor");
    const full = await screen.findByRole("link", { name: "Local conditions, 3 to read" });
    expect(within(full).getByText("3")).toHaveAttribute("aria-hidden", "true");
    await user.click(screen.getByRole("button", { name: "Collapse navigation" }));
    const rail = screen.getByRole("link", { name: "Local conditions, 3 to read" });
    expect(within(rail).getByText("3")).toBeInTheDocument();
    unmount();

    count = 140;
    const many = renderAt("/doctor");
    expect(await screen.findByRole("link", { name: "Local conditions, more than 99 to read" })).toHaveTextContent(
      "99+",
    );
    many.unmount();

    count = 0;
    const none = renderAt("/doctor");
    const quiet = await screen.findByRole("link", { name: "Local conditions" });
    await waitFor(() => expect(calls.filter((call) => call.url.endsWith("/ui/waiting")).length).toBeGreaterThan(2));
    expect(quiet.querySelector("[data-count]")).toBeNull();
    none.unmount();

    const plain = mockApi(answers);
    renderAt("/doctor");
    await screen.findByRole("link", { name: "Local conditions" });
    expect(plain.calls.some((call) => call.url.endsWith("/ui/waiting"))).toBe(false);
  });

  it("drops the number once it is not fresh any more", async () => {
    let up = true;
    mockApi({
      ...answers,
      "/api/system/ui/navigation": [{ ...entry, waiting_label: "to read" }],
      "/api/system/ui/waiting": () =>
        up ? [{ id: entry.id, count: 3, problem: null }] : { status: 503, body: { error: "busy" } },
    });
    const { client } = renderAt("/doctor");
    await screen.findByRole("link", { name: "Local conditions, 3 to read" });
    up = false;
    await act(() => client.refetchQueries({ queryKey: ["ui", "waiting"] }));
    expect(await screen.findByRole("link", { name: "Local conditions" })).toBeInTheDocument();
  });

  it("keeps the entry without a number when counting fails", async () => {
    mockApi({
      ...answers,
      "/api/system/ui/navigation": [{ ...entry, waiting_label: "to read" }],
      "/api/system/ui/waiting": [{ id: entry.id, count: null, problem: "harbor:main failed: OSError" }],
    });
    renderAt("/doctor");
    const link = await screen.findByRole("link", { name: "Local conditions" });
    expect(link.querySelector("[data-count]")).toBeNull();
    expect(screen.queryByText(/OSError/)).not.toBeInTheDocument();
  });

  it.each([
    ["/doctor?panel=conditions&view=probe", true],
    ["/doctor?panel=chat", false],
    ["/doctor?view=probe", false],
  ] as const)("matches a concrete provider query target at %s", async (path, selected) => {
    mockApi(answers);
    renderAt(path);
    const link = await screen.findByRole("link", { name: "Local conditions" });
    if (selected) expect(link).toHaveAttribute("aria-current", "page");
    else expect(link).not.toHaveAttribute("aria-current");
  });

  it.each(["not installed", "disabled"])(
    "omits absent contributions when a provider is %s, even if old config remains",
    async (state) => {
      mockApi({
        ...answers,
        "/api/system/ui/navigation": [],
        "/api/system/plugin/list": state === "disabled" ? [{ ...provider, enabled: false }] : [],
      });
      renderAt("/doctor?settings=appearance");
      const dialog = await screen.findByRole("dialog", { name: "Settings" });
      const nav = await within(dialog).findByRole("navigation", { name: "Settings" });
      expect(within(nav).queryByRole("button", { name: "World Clock" })).not.toBeInTheDocument();
      expect(within(nav).queryByRole("button", { name: "Local conditions" })).not.toBeInTheDocument();
      expect(screen.queryByRole("link", { name: "Local conditions" })).not.toBeInTheDocument();
    },
  );

  it("keeps legacy host sections on their conceptual pages and never invents private provenance", () => {
    const fallback: SchemaNavEntry = {
      ...entry,
      id: "system.daemon:@settings",
      module: "system.daemon",
      plugin: null,
      title: "Internal daemon",
      declared: false,
      settings: { group: "preferences", sections: ["system.daemon"] },
      sidebar: null,
    };
    const nav = settingsNav(["system", "harbor"], [provider], [fallback, entry]);
    expect(pageOf("system.daemon", nav.pages)?.id).toBe("daemon");
    expect(nav.pages.some((page) => page.id === fallback.id)).toBe(false);
    expect(pageOf("harbor", nav.pages)?.id).toBe(entry.id);
    expect(sourceLabel(provider)).toBe("source not reported yet");
    expect(sourceLabel(provider, false, "https://github.com/helmut-hoffer-von-ankershoffen/heinzel-contrib")).toBe(
      "Community",
    );
    expect(sourceLabel(provider, false, "https://github.com/acme-example/heinzel-harbor")).toBe("Custom");
    expect(sourceLabel(provider, true, "https://github.com/acme-example/heinzel-harbor")).toBe("Private");
    expect(sourceLabel(provider, false, "https://github.com/acme-example/heinzel-harbor")).toBe("Custom");
  });

  it("marks a plugin's entry on every page of that plugin, and as the page itself only where it leads", async () => {
    const page = (route: string, title: string): ViewEntry => ({
      id: `media:${route}`,
      module: "media",
      plugin: "heinzel-media",
      title,
      slot: "page",
      route,
      abi: 1,
      actions: {},
      bundle: null,
      fallback: "Needs a newer Heinzel.",
      order: 50,
      problem: null,
      refresh: 60,
      section: null,
      source: null,
      styles: [],
    });
    const media: SchemaNavEntry = {
      ...entry,
      id: "media:pages",
      module: "media",
      plugin: "heinzel-media",
      title: "Media",
      sidebar: { kind: "navigate", path: "/media" },
    };
    mockApi({
      ...answers,
      "/api/system/ui/navigation": [entry, media],
      "/api/system/ui/views": [page("/media", "Media"), page("/media/universe", "Media: Universe")],
    });
    for (const [path, current] of [
      ["/media/universe", "true"],
      ["/media", "page"],
      ["/doctor", null],
    ] as const) {
      const { unmount } = renderAt(path);
      const link = await screen.findByRole("link", { name: "Media" });
      if (current) await waitFor(() => expect(link).toHaveAttribute("aria-current", current));
      else expect(link).not.toHaveAttribute("aria-current");
      expect(screen.getByRole("link", { name: "Local conditions" })).not.toHaveAttribute("aria-current");
      unmount();
    }
  });
});
