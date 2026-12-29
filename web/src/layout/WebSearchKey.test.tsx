// The key of the search service (ADR 0226): typed once, sent in a body, gone from the page, never shown again.
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import type { SchemaSearchStanding } from "@/api/client";
import { Providers, queryClient } from "@/app/providers";
import { expectAccessible, mockApi } from "@/test/render";
import { WebSearchKey } from "./WebSearchKey";

const KEY = "made-up-key-0123";
const standing = (more: Partial<SchemaSearchStanding> = {}): SchemaSearchStanding => ({
  service: "Brave Search",
  key: "missing",
  key_page: "https://keys.fixture.net/",
  says: "Brave Search has no key yet. The search of your Heinzels' own AI (Anthropic) does it.",
  used: 0,
  month_max: 1000,
  left: 1000,
  usd_each: 0.005,
  ...more,
});

function show(now: SchemaSearchStanding, answers: Record<string, unknown> = {}) {
  sessionStorage.setItem("hz.token", "test-token");
  const { calls } = mockApi({ "/api/heinzel/web-search-standing": () => now, ...answers });
  const shown = render(
    <Providers client={queryClient()}>
      <WebSearchKey />
    </Providers>,
  );
  return { calls, ...shown };
}

it("takes a key, keeps it nowhere on the page and then says how many searches are left", async () => {
  const user = userEvent.setup();
  const kept = standing({ key: "kept", says: "Brave Search searches the web for your Heinzels.", left: 996 });
  const { calls, container } = show(standing(), { "/api/heinzel/set-web-search-key": () => kept });
  const field = await screen.findByLabelText("Key for Brave Search");
  expect(field).toHaveAttribute("type", "password");
  expect(screen.getByRole("link", { name: "Get a key" })).toHaveAttribute("href", "https://keys.fixture.net/");
  await expectAccessible(container);
  await user.type(field, ` ${KEY} `);
  await user.click(screen.getByRole("button", { name: "Keep this key" }));
  await screen.findByText("Brave Search searches the web for your Heinzels.");
  await waitFor(() => expect(field).toHaveValue(""));
  expect(screen.getByText("996 of 1000 searches left this month. Each costs 0.5 cents.")).toBeInTheDocument();
  const [sent, ...more] = calls.filter((call) => call.url.includes("set-web-search-key"));
  expect(more).toEqual([]);
  expect(sent?.url).not.toContain(KEY);
  expect(await sent?.json()).toEqual({ value: KEY });
  expect(container.innerHTML).not.toContain(KEY);
});

it("takes the key away again", async () => {
  const user = userEvent.setup();
  const { calls } = show(standing({ key: "kept" }), { "/api/heinzel/remove-web-search-key": () => standing() });
  await user.click(await screen.findByRole("button", { name: "Remove key" }));
  await waitFor(() => expect(screen.queryByRole("button", { name: "Remove key" })).toBeNull());
  expect(calls.filter((call) => call.url.includes("remove-web-search-key"))).toHaveLength(1);
});

it("is not there without a search service", async () => {
  const { container } = show(standing({ service: "", key: null }));
  await waitFor(() => expect(container.querySelector("section")).toBeNull());
});
