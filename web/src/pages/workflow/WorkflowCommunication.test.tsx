import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, it } from "vitest";
import type { CrewNet, Line } from "@/chat/inside/crew/net";
import type { Address } from "@/crew/types";
import { format } from "@/i18n";
import { mockApi } from "@/test/render";
import { WorkflowCommunication } from "./WorkflowCommunication";

const workspaces = [
  { id: "local", name: "Garden" },
  { id: "w-b", name: "Studio" },
];
const writer: Address = { name: "Moss", workspace: "", workspace_name: "", heinzel: "shared" };
const reader: Address = { ...writer, workspace: "w-b", workspace_name: "Studio" };
const last = "2026-01-02T03:04:00Z";
const posted: Line = { one: writer, other: null, topic: "weather", follows: true, messages: 2, last };
const net: CrewNet = {
  heinzels: [],
  topics: [{ topic: "weather", messages: 27 }],
  lines: [
    { ...posted, other: reader, topic: "", follows: false, messages: 4 },
    posted,
    { ...posted, one: reader, messages: 0, last: null },
  ],
  missing: ["Details unavailable"],
  left_out: 7,
};
function mount(answer: unknown, selected: string | null = null) {
  const { calls } = mockApi({ "/api/heinzel/crew-net": answer });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <WorkflowCommunication workspaces={workspaces} selected={selected} />
    </QueryClientProvider>,
  );
  expect(calls).toHaveLength(0);
  fireEvent.click(screen.getByRole("button", { name: /^Communication/ }));
  return calls;
}

it("distinguishes direct exchanges, topic posts and subscriptions using only the communication summary", async () => {
  const calls = mount(net);
  const list = await screen.findByRole("list");
  const rows = within(list);
  expect(rows.getByRole("radio", { name: /Moss on Garden and Moss on Studio/ })).toHaveAccessibleName(
    expect.stringContaining("Direct · 4 messages"),
  );
  expect(rows.getByRole("radio", { name: /Moss on Garden in #weather/ })).toHaveAccessibleName(
    expect.stringContaining(`Published · Subscribed · 2 messages · last ${format.dateTime(last)}`),
  );
  expect(rows.getByRole("radio", { name: /Moss on Studio in #weather/ })).toHaveAccessibleName(
    expect.stringContaining("Subscribed · 0 messages"),
  );
  expect(screen.getByText(/Delivery to subscribers is unknown/)).toBeInTheDocument();
  expect(screen.getByText(/outside this graph: 7/)).toBeInTheDocument();
  expect(screen.getByText(/some workspaces may be incomplete/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("radio", { name: "Topics" }));
  expect(rows.getAllByRole("radio")).toHaveLength(2);
  fireEvent.click(rows.getByRole("radio", { name: /Moss on Studio/ }));
  expect(rows.getAllByRole("radio")).toHaveLength(1);
  expect(rows.getByRole("radio", { name: /Moss on Studio in #weather/, checked: true })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "All connections", exact: true }));
  expect(rows.getAllByRole("radio", { checked: false })).toHaveLength(2);
  expect(calls.map((call) => new URL(call.url).pathname)).toEqual(["/api/heinzel/crew-net"]);
});

it("preserves a cross-workspace partner and excludes unrelated rows when a workspace is selected", async () => {
  mount(net, "w-b");
  const rows = within(await screen.findByRole("list"));
  expect(rows.getAllByRole("radio")).toHaveLength(2);
  expect(rows.getByRole("radio", { name: /Moss on Garden and Moss on Studio/ })).toBeInTheDocument();
  expect(rows.queryByRole("radio", { name: /Moss on Garden in #weather/ })).not.toBeInTheDocument();
});

it("distinguishes a refused read from an empty graph", async () => {
  mount({ status: 403, body: { error: "unavailable" } });
  expect(await screen.findByText("Communication records are unavailable.")).toBeInTheDocument();
  expect(screen.queryByText("No matching connections recorded here.")).not.toBeInTheDocument();
});
