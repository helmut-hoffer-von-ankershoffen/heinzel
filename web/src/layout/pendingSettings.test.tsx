import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { reloadHeld } from "@/features/runtime/updates/work";
import { shell } from "@/test/fixtures";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { type PendingSetting, pendingSettings } from "./pendingSettings";

const port: PendingSetting = {
  key: "hz.ui_port",
  title: "Port",
  value: 8800,
  text: "8800",
  over: "8765",
  expected: { section: "hz", key: "ui_port", value: 8800 },
};

it("keeps what waits for a restart across a reload of the page, as the composer keeps its text", async () => {
  pendingSettings.stage(port, 8765);
  vi.resetModules(); // the page loads again: the module starts fresh, the tab's storage stays
  const again = await import("./pendingSettings");
  expect(again.pendingSettings.get().changes).toEqual([port]);
  again.pendingSettings.discard();
  vi.resetModules();
  expect((await import("./pendingSettings")).pendingSettings.get().changes).toEqual([]);
});

it("does not trust what the storage holds: a record that does not fit is nothing", async () => {
  sessionStorage.setItem("hz.pending-settings.v1", JSON.stringify({ version: 1, changes: [{ key: "x y" }] }));
  vi.resetModules();
  expect((await import("./pendingSettings")).pendingSettings.get().changes).toEqual([]);
  sessionStorage.setItem("hz.pending-settings.v1", "{half");
  vi.resetModules();
  expect((await import("./pendingSettings")).pendingSettings.get().changes).toEqual([]);
});

it("never stores a secret, and holds the reload while one waits", () => {
  const secret = { ...port, key: "ai.key", title: "Key", value: "s3cret", text: '"s3cret"', expected: null };
  pendingSettings.stage(secret, undefined);
  expect(sessionStorage.getItem("hz.pending-settings.v1")).toBeNull();
  expect(reloadHeld()).toBe(true);
  pendingSettings.discard();
  expect(reloadHeld()).toBe(false);
});

it("holds the reload when the tab could not keep the settings", () => {
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new Error("full");
  });
  pendingSettings.stage(port, 8765);
  expect(reloadHeld()).toBe(true);
  vi.restoreAllMocks();
  pendingSettings.discard();
  expect(reloadHeld()).toBe(false);
});

it("lets nothing hold a reload once the settings are kept in the tab", () => {
  pendingSettings.stage(port, 8765);
  expect(reloadHeld()).toBe(false);
});

it("says that settings wait for a restart, outside Settings, and offers to apply them", async () => {
  mockApi({ ...shell, "/api/system/plugin/pending": { restart_required: false, changes: [] } });
  pendingSettings.stage(port, 8765);
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: /1 setting waits for a restart/ }));
  expect(await screen.findByText("Restart to apply these settings for Connected workspace.")).toBeInTheDocument();
  expect(screen.getByText("Port", { exact: true })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Restart now" })).toBeInTheDocument();
});

it("holds the reload for a setting the tab can not keep, instead of losing the whole list", async () => {
  const long = { ...port, key: "hz.b", value: "x".repeat(5000), text: "x".repeat(5000) };
  pendingSettings.stage(port, 8765);
  pendingSettings.stage(long, "other");
  expect(reloadHeld()).toBe(true); // base: nothing held it, and the reload dropped both
  vi.resetModules();
  expect((await import("./pendingSettings")).pendingSettings.get().changes).toEqual([port]);
});

it("keeps a reset to the default across a reload", async () => {
  const reset = {
    ...port,
    key: "hz.a",
    value: null,
    text: null,
    expected: { section: "hz", key: "a", value: undefined },
  };
  pendingSettings.stage(reset, 5);
  vi.resetModules();
  expect((await import("./pendingSettings")).pendingSettings.get().changes).toHaveLength(1);
});
