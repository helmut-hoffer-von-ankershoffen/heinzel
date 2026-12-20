import { QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { queryClient } from "@/app/providers";
import { StatusItems, TodayWidgets } from "@/components/Contributions";
import { MACHINE_TIMEOUT } from "@/components/MachineGallery";
import { mockApi } from "@/test/render";

const card = (value: string, caption: string) => ({
  kind: "graphic",
  label: "Computer resources",
  value,
  caption,
  tone: "ok",
  rows: [{ label: "Load (1 min)", value: "0.65", detail: "8 cores", tone: "ok" }],
});
const routes = {
  "/api/system/ui/widgets": [
    {
      id: "resource:machine",
      module: "resource",
      title: "Computer resources",
      slots: { today: true },
      refresh: 60,
      widget: card("CPU 7%", "desk"),
    },
  ],
};
const machines = [
  { id: "w1", name: "Loft", local: false, current: false },
  { id: "this-mac", name: "Desk", local: true, current: true },
  { id: "w2", name: "Attic", local: false, current: false },
];

const today = () =>
  render(
    <QueryClientProvider client={queryClient()}>
      <MemoryRouter>
        <TodayWidgets />
      </MemoryRouter>
    </QueryClientProvider>,
  );

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

function app(machine: (id: string, kind: string) => Promise<unknown>, list = machines) {
  vi.stubGlobal("heinzelDesktop", { workspaces: { machines: vi.fn().mockResolvedValue(list), machine } });
  mockApi(routes);
}

it("shows this computer first and reads another workspace only when its slide shows", async () => {
  const user = userEvent.setup();
  const machine = vi.fn().mockResolvedValue({
    state: "ok",
    entry: { widget: card("CPU 41%", "loft-host") },
  });
  app(machine);
  today();
  const gallery = await screen.findByRole("group", { name: "Computer resources" });
  await within(gallery).findByRole("tab", { name: "Loft" });
  expect(
    within(gallery)
      .getAllByRole("tab")
      .map((tab) => tab.getAttribute("aria-label")),
  ).toEqual(["Desk (this computer)", "Loft", "Attic"]);
  expect(within(gallery).getByText("CPU 7%")).toBeVisible();
  expect(machine).not.toHaveBeenCalled();
  await user.click(within(gallery).getByRole("button", { name: "Next view" }));
  expect(await within(gallery).findByText("CPU 41%")).toBeVisible();
  expect(machine.mock.calls).toEqual([["w1", "widgets"]]);
});

it.each([
  ["unreachable", "Not reachable right now."],
  ["signin", "Open this workspace once to sign in."],
  ["unsupported", "No readings: update Heinzel or its resource plugin."],
])("says plainly when a workspace is %s, with the others still there", async (state, words) => {
  const user = userEvent.setup();
  app(vi.fn().mockResolvedValue({ state }));
  today();
  await user.click(await screen.findByRole("tab", { name: "Attic" }));
  expect(await screen.findByText(words)).toBeVisible();
  await user.keyboard("{ArrowLeft}{ArrowLeft}");
  await waitFor(() => expect(screen.getByRole("tab", { selected: true })).toHaveAccessibleName("Desk (this computer)"));
  expect(screen.getByText("CPU 7%")).toBeVisible();
});

it("stops waiting for an app that never answers", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
  app(() => new Promise(() => {}));
  today();
  await user.click(await screen.findByRole("tab", { name: "Loft" }));
  const loft = within(await screen.findByRole("tabpanel", { name: "Loft" }));
  expect(loft.getByText("Checking…")).toBeVisible();
  await vi.advanceTimersByTimeAsync(MACHINE_TIMEOUT);
  expect(await loft.findByText("Not reachable right now.")).toBeVisible();
});

it.each([
  ["a browser", undefined],
  ["an app with no other workspace", [machines[1]]],
])("keeps the plain card in %s", async (_, list) => {
  if (list) app(vi.fn(), list as typeof machines);
  else mockApi(routes);
  today();
  expect(await screen.findByText("CPU 7%")).toBeVisible();
  expect(screen.queryByRole("tablist")).toBeNull();
});

it("swipes through the status pane's readings too, keeping the frame's structure", async () => {
  const user = userEvent.setup();
  const detail = (host: string) => [{ text: `Host: ${host}`, tone: "neutral" }];
  app(
    vi
      .fn()
      .mockResolvedValue({ state: "ok", entry: { item: { text: "Computer resources", detail: detail("loft-host") } } }),
  );
  mockApi({
    "/api/system/ui/status": [
      {
        id: "resource:machine",
        module: "resource",
        slots: { footer: true },
        item: { text: "Computer resources", tone: "ok", detail: detail("desk") },
      },
    ],
  });
  render(
    <QueryClientProvider client={queryClient()}>
      <MemoryRouter>
        <StatusItems slot="footer" />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  await user.click(await screen.findByRole("button", { name: /^Computer resources/ }));
  expect(await screen.findByText("Host: desk")).toBeVisible();
  await user.click(await screen.findByRole("tab", { name: "Loft" }));
  expect(await screen.findByText("Host: loft-host")).toBeVisible();
});

it("shows the footer CPU sample on Today as it changes, without sampling for the card", async () => {
  const meter = (value: number | null) => ({
    id: "resource:machine",
    module: "resource",
    slots: { footer: true },
    refresh: 2,
    item: { text: "Computer resources", tone: "ok", detail: [], meters: [{ label: "CPU", value, tone: "ok" }] },
  });
  const client = queryClient();
  const { calls } = mockApi({ ...routes, "/api/system/ui/status": [meter(26.6)] });
  const surfaces = (footer: boolean) => (
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <TodayWidgets />
        {footer && <StatusItems slot="footer" />}
      </MemoryRouter>
    </QueryClientProvider>
  );
  const { rerender } = render(surfaces(true));
  expect(await screen.findByText("CPU 26.6%")).toBeVisible();
  expect(screen.getByRole("button", { name: /CPU: 26.6%/ })).toBeVisible();
  mockApi({ "/api/system/ui/status": [meter(null)] });
  await act(() => client.refetchQueries({ queryKey: ["ui", "status", "resource:machine"], exact: true }));
  expect(await screen.findByText("CPU Unavailable")).toBeVisible();
  expect(screen.getByRole("button", { name: /CPU: unavailable/ })).toBeVisible();
  rerender(surfaces(false));
  expect(await screen.findByText("CPU 7%")).toBeVisible();
  expect(calls.filter(({ url }) => url.includes("/system/ui/widgets")).length).toBe(1);
});
