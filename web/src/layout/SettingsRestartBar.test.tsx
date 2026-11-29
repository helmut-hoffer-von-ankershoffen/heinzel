import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import type { SchemaSettingInfo } from "@/api/client";
import { Providers, queryClient } from "@/app/providers";
import { config, shell } from "@/test/fixtures";
import { expectAccessible, mockApi } from "@/test/render";
import { pendingSettings } from "./pendingSettings";
import { SettingsDialog } from "./SettingsDialog";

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

function serve() {
  let instance = "first";
  let restarts = 0;
  const api = mockApi({
    ...shell,
    "/api/system/config/show": { ...config, settings },
    "/api/system/config/set": "/home/mira/.config/hz/config.toml",
    "/api/system/config/set-many": "/home/mira/.config/hz/config.toml",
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
  return { calls, restarts: () => restarts };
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

const bar = () => screen.getByRole("region", { name: /needs? a restart$/ });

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
    expect(within(bar()).getByText("2 changes need a restart")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Restart and apply" })).toHaveLength(1);
    const live = document.querySelector("[data-settings-restart-live]");
    expect(live).toHaveAttribute("aria-live", "polite");
    expect(live?.textContent).toBe("2 changes need a restart");
    expect(api.calls("/api/system/config/set-many")).toHaveLength(0);

    await user.click(within(bar()).getByRole("button", { name: "Restart and apply" }));
    const confirm = within(bar()).getByRole("alertdialog");
    expect(within(confirm).getByText("Drafts")).toBeInTheDocument();
    expect(within(confirm).getByText("Failed runs")).toBeInTheDocument();
    await user.click(within(confirm).getByRole("button", { name: "Restart and apply hz ui" }));
    await waitFor(() => expect(screen.queryByRole("region", { name: /needs? a restart$/ })).not.toBeInTheDocument());
    const writes = api.calls("/api/system/config/set-many");
    expect(writes).toHaveLength(1);
    expect(new URL(writes[0]?.url ?? "http://x").searchParams.getAll("assign")).toEqual([
      "system.notify.draft=false",
      "system.notify.failed=false",
    ]);
    expect(api.calls("/api/system/config/set")).toHaveLength(0);
    expect(api.restarts()).toBe(1);
    expect(live?.textContent).toBe("Restarted. Your changes are in effect.");
  });

  it("applies a live setting at once and leaves it out of the bar", async () => {
    const api = serve();
    show();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("switch", { name: "Questions in chat" }));
    await waitFor(() => expect(api.calls("/api/system/config/set")).toHaveLength(1));
    expect(screen.queryByRole("region", { name: /needs? a restart$/ })).not.toBeInTheDocument();
  });

  it("keeps changes across settings pages, reviews them, undoes one and discards the rest", async () => {
    const api = serve();
    const view = show();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("switch", { name: "Drafts" }));
    view.show("files");
    await user.selectOptions(await screen.findByRole("combobox", { name: "Log level" }), "DEBUG");
    expect(within(bar()).getByText("2 changes need a restart")).toBeInTheDocument();
    view.show("notifications");
    expect(await screen.findByRole("switch", { name: "Drafts" })).toHaveAttribute("aria-checked", "false");

    const review = within(bar()).getByRole("button", { name: "Review" });
    await user.click(review);
    expect(review).toHaveAttribute("aria-expanded", "true");
    const list = within(bar()).getByRole("list", { name: "Changes that need a restart" });
    expect(within(list).getByText("Drafts")).toBeInTheDocument();
    expect(within(list).getByText(": DEBUG")).toBeInTheDocument();
    await expectAccessible(bar());
    await user.click(within(list).getByRole("button", { name: "Undo Log level" }));
    expect(within(bar()).getByText("1 change needs a restart")).toBeInTheDocument();

    await user.click(within(bar()).getByRole("button", { name: "Discard" }));
    expect(screen.queryByRole("region", { name: /needs? a restart$/ })).not.toBeInTheDocument();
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
    expect(screen.queryByRole("region", { name: /needs? a restart$/ })).not.toBeInTheDocument();
  });

  it("asks before closing with pending changes, and keeps them for later", async () => {
    const api = serve();
    const view = show();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("switch", { name: "Drafts" }));
    await user.click(screen.getByRole("button", { name: "Close settings" }));
    const ask = screen.getByRole("alertdialog", { name: "Restart for your changes?" });
    expect(within(ask).getByText(/1 change needs a restart/)).toBeInTheDocument();
    expect(view.onClose).not.toHaveBeenCalled();
    await expectAccessible(ask);
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("alertdialog", { name: "Restart for your changes?" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Close settings" }));
    await user.click(screen.getByRole("button", { name: "Keep for later" }));
    expect(view.onClose).toHaveBeenCalledOnce();
    view.unmount();

    show();
    expect(await screen.findByRole("switch", { name: "Drafts" })).toHaveAttribute("aria-checked", "false");
    expect(within(bar()).getByText("1 change needs a restart")).toBeInTheDocument();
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
});
