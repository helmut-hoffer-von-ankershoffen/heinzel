import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import type { SchemaSettingInfo } from "@/api/client";
import { Providers, queryClient } from "@/app/providers";
import { config, shell } from "@/test/fixtures";
import { expectAccessible, mockApi } from "@/test/render";
import { pendingSettings } from "./pendingSettings";
import { activatePlugins } from "./pluginActivation";
import { SettingsDialog } from "./SettingsDialog";
import { SettingsRestartBar } from "./SettingsRestartBar";

const toggle = (key: string, title: string, live = false): SchemaSettingInfo => ({
  section: "system.notify",
  key,
  value: true,
  default: true,
  source: "default",
  env: `HZ_SYSTEM_NOTIFY__${key.toUpperCase()}`,
  description: `${title} help.`,
  json_schema: { type: "boolean", title, ...(live ? { "x-live": true } : {}) },
});

const settings: SchemaSettingInfo[] = [
  toggle("draft", "Drafts"),
  toggle("failed", "Failed runs"),
  toggle("chat_questions", "Questions in chat", true),
  {
    section: "hz",
    key: "log_level",
    value: "INFO",
    default: "WARNING",
    source: "user",
    env: "HZ_LOG_LEVEL",
    description: "How much to log.",
    json_schema: { type: "string", title: "Log level", enum: ["DEBUG", "INFO", "WARNING"] },
  },
];

function serve(pluginChanges: object[] = []) {
  let instance = "first";
  let restarts = 0;
  let refused = false;
  const api = mockApi({
    ...shell,
    "/api/system/config/show": { ...config, settings },
    "/api/heinzel/workspaces": { name: "Lisbon Studio", connections: [] },
    "/api/system/plugin/pending": { restart_required: pluginChanges.length > 0, changes: pluginChanges },
    "/api/system/config/set": "/home/mira/.config/hz/config.toml",
    "/api/system/config/set-many": () => {
      if (refused) return { status: 400, body: { error: "refused" } };
      return "/home/mira/.config/hz/config.toml";
    },
    "/api/lifecycle": () => ({ instance, version: "1.0.0", restartable: true }),
    "/api/restart": () => {
      restarts++;
      const retired = instance;
      instance = "second";
      return { restarting: true, instance: retired };
    },
    "/api/lifecycle/verify": () => ({ instance, version: "1.0.0", matches: true, mismatched: [] }),
  });
  const calls = (path: string) => api.calls.filter((call) => new URL(call.url).pathname === path);
  return {
    calls,
    all: () => api.calls,
    restarts: () => restarts,
    refuseWrites: () => {
      refused = true;
    },
  };
}

function show(section = "notifications", onClose = vi.fn()) {
  const onSection = vi.fn();
  const client = queryClient();
  const view = (page: string) => (
    <Providers client={client}>
      <MemoryRouter>
        <SettingsDialog section={page} initialQuery="" onSection={onSection} onClose={onClose} />
      </MemoryRouter>
    </Providers>
  );
  const rendered = render(view(section));
  return { ...rendered, onClose, show: (page: string) => rendered.rerender(view(page)) };
}

const bar = () => screen.getByRole("region", { name: /waiting for restart\.$/ });

describe("Settings that need a restart", () => {
  it("collects several changes in one bar and applies them with one write and one restart", async () => {
    const api = serve();
    show();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("switch", { name: "Drafts" }));
    await user.click(screen.getByRole("switch", { name: "Failed runs" }));
    // The controls show the chosen value, marked, and no box of its own per setting.
    expect(screen.getByRole("switch", { name: "Drafts" })).toHaveAttribute("aria-checked", "false");
    expect(screen.getByRole("switch", { name: "Failed runs" })).toHaveAttribute("aria-checked", "false");
    expect(screen.getAllByText("Applies after restart")).toHaveLength(2);
    expect(within(bar()).getByText("Drafts and Failed runs waiting for restart.")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Restart now" })).toHaveLength(1);
    const live = document.querySelector("[data-settings-restart-live]");
    expect(live).toHaveAttribute("aria-live", "polite");
    expect(live?.textContent).toBe("Drafts and Failed runs waiting for restart.");
    expect(api.calls("/api/system/config/set-many")).toHaveLength(0);

    // One click, no second box.
    await user.click(within(bar()).getByRole("button", { name: "Restart now" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    await waitFor(() =>
      expect(screen.queryByRole("region", { name: /waiting for restart\.$/ })).not.toBeInTheDocument(),
    );
    const writes = api.calls("/api/system/config/set-many");
    expect(writes).toHaveLength(1);
    expect(new URL(writes[0]?.url ?? "http://x").searchParams.getAll("assign")).toEqual([
      "system.notify.draft=false",
      "system.notify.failed=false",
    ]);
    expect(api.calls("/api/system/config/set")).toHaveLength(0);
    expect(api.restarts()).toBe(1);
    expect(live?.textContent).toBe("Done. Your changes are in effect.");
  });

  it("applies a live setting at once and leaves it out of the bar", async () => {
    const api = serve();
    show();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("switch", { name: "Questions in chat" }));
    await waitFor(() => expect(api.calls("/api/system/config/set")).toHaveLength(1));
    expect(screen.queryByRole("region", { name: /waiting for restart\.$/ })).not.toBeInTheDocument();
  });

  it("keeps changes across settings pages, names them in one sentence and discards them", async () => {
    const api = serve();
    const view = show();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("switch", { name: "Drafts" }));
    view.show("files");
    await user.selectOptions(await screen.findByRole("combobox", { name: "Log level" }), "DEBUG");
    expect(within(bar()).getByText("Drafts and Log level waiting for restart.")).toBeInTheDocument();
    view.show("notifications");
    expect(await screen.findByRole("switch", { name: "Drafts" })).toHaveAttribute("aria-checked", "false");
    expect(
      within(bar())
        .getAllByRole("button")
        .map((button) => button.getAttribute("aria-label") ?? button.textContent),
    ).toEqual(["Discard change to Drafts", "Discard change to Log level", "Discard", "Restart now"]);
    await expectAccessible(bar());

    await user.click(within(bar()).getByRole("button", { name: "Discard" }));
    expect(screen.queryByRole("region", { name: /waiting for restart\.$/ })).not.toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Drafts" })).toHaveAttribute("aria-checked", "true");
    expect(screen.queryByText("Applies after restart")).not.toBeInTheDocument();
    expect(api.calls("/api/system/config/set-many")).toHaveLength(0);
  });

  it("drops a change when it is turned back", async () => {
    serve();
    show();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("switch", { name: "Drafts" }));
    await user.click(screen.getByRole("switch", { name: "Drafts" }));
    expect(screen.queryByRole("region", { name: /waiting for restart\.$/ })).not.toBeInTheDocument();
  });

  it("asks before closing with pending changes, and keeps them for later", async () => {
    const api = serve();
    const view = show();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("switch", { name: "Drafts" }));
    await user.click(screen.getByRole("button", { name: "Close settings" }));
    const ask = screen.getByRole("alertdialog", { name: "Restart for your changes?" });
    expect(within(ask).getByText("Drafts", { exact: true })).toBeInTheDocument();
    // The question stands alone: the bar behind it offers no second button.
    expect(screen.getAllByRole("button", { name: "Restart now" })).toHaveLength(1);
    expect(view.onClose).not.toHaveBeenCalled();
    await expectAccessible(ask);
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("alertdialog", { name: "Restart for your changes?" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Close settings" }));
    await user.click(screen.getByRole("button", { name: "Apply at next restart" }));
    expect(view.onClose).toHaveBeenCalledOnce();
    view.unmount();

    show();
    expect(await screen.findByRole("switch", { name: "Drafts" })).toHaveAttribute("aria-checked", "false");
    expect(within(bar()).getByText("Drafts waiting for restart.")).toBeInTheDocument();
    expect(api.calls("/api/system/config/set-many")).toHaveLength(0);
  });

  it("discards from the close question", async () => {
    serve();
    const view = show();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("switch", { name: "Drafts" }));
    await user.click(screen.getByRole("button", { name: "Close settings" }));
    await user.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Discard" }));
    expect(view.onClose).toHaveBeenCalledOnce();
    expect(pendingSettings.get().changes).toEqual([]);
  });

  it("restarts now from the close question and closes once applied", async () => {
    const api = serve();
    const view = show();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("switch", { name: "Drafts" }));
    await user.click(screen.getByRole("button", { name: "Close settings" }));
    await user.click(screen.getByRole("button", { name: "Restart now" }));
    await waitFor(() => expect(view.onClose).toHaveBeenCalledOnce());
    expect(api.calls("/api/system/config/set-many")).toHaveLength(1);
    expect(api.restarts()).toBe(1);
  });

  it("closes without asking when nothing waits for a restart", async () => {
    serve();
    const view = show();
    const user = userEvent.setup();
    await screen.findByRole("switch", { name: "Drafts" });
    await user.click(screen.getByRole("button", { name: "Close settings" }));
    expect(view.onClose).toHaveBeenCalledOnce();
  });

  const weather = [{ change: "installed", distribution: "heinzel-weather", version: "0.1.0" }];

  it("shows one banner and one button for a plugin change plus settings, and applies both", async () => {
    serve(weather);
    const view = show();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("switch", { name: "Drafts" }));
    view.show("connectors");
    expect(await screen.findByRole("region", { name: "Drafts and plugins waiting for restart." })).toBeVisible();
    expect(screen.queryByRole("heading", { name: "Plugin changes need a restart" })).not.toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Restart now" })).toHaveLength(1);
  });

  it("shows a named settings batch in the web server confirmation and verifies the retained settings", async () => {
    const api = serve();
    const view = show();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("switch", { name: "Drafts" }));
    view.show("web-server");
    await user.click(screen.getByRole("button", { name: "Restart web server" }));
    const confirmation = screen.getByRole("alertdialog", { name: "Restart web server" });
    expect(within(confirmation).getByText("Changes for Lisbon Studio")).toBeVisible();
    expect(within(confirmation).getByText("Notifications · Turn off")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Restart now" })).not.toBeInTheDocument();
    expect(api.calls("/api/system/config/set-many")).toHaveLength(0);
    await user.click(within(confirmation).getByRole("button", { name: "Restart web server" }));
    expect(await screen.findByText("Web server restarted and reconnected.")).toBeVisible();
    expect(api.calls("/api/system/config/set-many")).toHaveLength(1);
    expect(api.restarts()).toBe(1);
    const verify = api.calls("/api/lifecycle/verify")[0];
    expect(await verify?.json()).toMatchObject({
      settings: [{ section: "system.notify", key: "draft", value: false }],
    });
  });

  it("writes the waiting settings before the plugin restart, so none is lost", async () => {
    const api = serve(weather);
    show();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("switch", { name: "Drafts" }));
    const reload = vi.fn();
    await activatePlugins(reload, () => true);
    const paths = api.all().map((call) => new URL(call.url).pathname);
    expect(paths.indexOf("/api/system/config/set-many")).toBeLessThan(paths.indexOf("/api/restart"));
    expect(api.calls("/api/system/config/set-many")).toHaveLength(1);
    expect(reload).toHaveBeenCalledOnce();
    expect(pendingSettings.get().changes).toEqual([]);
  });

  it("does not restart when the waiting settings cannot be written", async () => {
    const api = serve(weather);
    show();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("switch", { name: "Drafts" }));
    api.refuseWrites();
    const reload = vi.fn();
    await activatePlugins(reload, () => true);
    expect(api.restarts()).toBe(0);
    expect(reload).not.toHaveBeenCalled();
    expect(pendingSettings.get().changes).toHaveLength(1);
  });

  it("loads the page again when the restart also loaded changed plugins", async () => {
    const api = serve(weather);
    const reload = vi.fn();
    pendingSettings.stage(
      {
        key: "system.notify.draft",
        title: "Drafts",
        value: false,
        text: "false",
        over: "true",
        expected: { section: "system.notify", key: "draft", value: false },
      },
      true,
    );
    render(
      <Providers client={queryClient()}>
        <SettingsRestartBar reload={reload} />
      </Providers>,
    );
    const banner = await screen.findByRole("region", { name: "Drafts and plugins waiting for restart." });
    await userEvent.setup().click(within(banner).getByRole("button", { name: "Restart now" }));
    await waitFor(() => expect(reload).toHaveBeenCalledOnce());
    expect(api.calls("/api/system/config/set-many")).toHaveLength(1);
    expect(api.restarts()).toBe(1);
  });
});
