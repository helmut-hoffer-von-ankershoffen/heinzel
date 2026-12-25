import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import type { SchemaSettingInfo } from "@/api/client";
import { ConnectorRestart } from "./ConnectorRestart";

const running = vi.hoisted(() => ({ mail: {} as object }));
vi.mock("@/api/queries", () => ({
  useCapabilities: () => ({ data: { capabilities: [{ name: "mail", ...running.mail }], adapters: [] } }),
}));

const show = (value: unknown, source = "user") =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ConnectorRestart
        title="Mailbox"
        serves={["imap:mail"]}
        settings={[{ section: "capabilities", key: "mail", value, source } as unknown as SchemaSettingInfo]}
      />
    </QueryClientProvider>,
  );
const offered = () => screen.queryByRole("button", { name: "Restart now" }) !== null;

beforeEach(() => {
  running.mail = { bound: "google", adapters: ["google"] };
});

it("offers the restart once the first mailbox is there and the running hz does not read it yet", () => {
  show(["google", "imap"]);
  expect(screen.getByRole("status")).toHaveTextContent("Restart Heinzel to finish this change.");
  expect(offered()).toBe(true);
});

it("offers it when the last mailbox is gone and the running hz still asks for its mail", () => {
  running.mail = { bound: "google", adapters: ["google", "imap"] };
  show("google");
  expect(offered()).toBe(true);
});

it.each([
  ["both agree", ["google", "imap"], "user", { bound: "google", adapters: ["google", "imap"] }],
  ["an hz before lists", "imap", "user", { bound: "imap" }],
  ["another connector serves it", "google", "user", { bound: "google", adapters: ["google"] }],
  ["nobody chose one", null, "default", { bound: "imap", adapters: ["imap"] }],
])("says nothing when %s", (_, value, source, now) => {
  running.mail = now;
  show(value, source);
  expect(offered()).toBe(false);
});
