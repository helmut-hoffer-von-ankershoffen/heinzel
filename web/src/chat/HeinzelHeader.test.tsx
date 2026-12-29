// The header's state: face and word agree while a turn runs, the word follows the backend while the chat stays open,
// and a lifecycle fact wins over idle only.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { mockApi } from "@/test/render";
import { HeinzelHeader } from "./HeinzelHeader";

const id = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const other = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW";
const row = (session_id: string, extra: object = {}) => ({
  session_id,
  name: session_id === id ? "Helmi" : "Fritz",
  state: "awake",
  last_seq: 1,
  updated_at: "2026-11-14T09:00:00Z",
  activity: "idle",
  waiting_count: 0,
  runs_last_hour: 0,
  queued_runs: 0,
  last_run_failed: false,
  ...extra,
});

function Address() {
  const { pathname, search } = useLocation();
  return <output data-testid="address">{pathname + search}</output>;
}

function show(busy: boolean, at = "/", onClose = () => {}) {
  const view = (flag: boolean) => (
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[at]}>
        <Address />
        <HeinzelHeader
          sessionId={id}
          name="Helmi"
          look={{}}
          busy={flag}
          inside={{
            ...{ open: false, small: false, room: undefined, toggle: () => {}, close: () => {}, go: () => {} },
            ...{ button: { current: null }, picture: { current: null }, opener: { current: null } },
          }}
          nameButton={{ current: null }}
          onSearch={() => {}}
          onClose={onClose}
        />
      </MemoryRouter>
    </QueryClientProvider>
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const result = render(view(busy));
  return { ...result, again: (flag: boolean) => result.rerender(view(flag)) };
}

afterEach(() => vi.useRealTimers());

describe("the header's switch button", () => {
  it("has a name that starts with the text it shows: the name and the word (label in name)", async () => {
    mockApi({ "/api/heinzel/sessions": { sessions: [row(id, { activity: "waiting_for_you" })] } });
    show(false);
    const face = await screen.findByRole("button", { name: /^Helmi, Waits for your yes\. Switch Heinzel$/ });
    const visible = [...face.querySelectorAll("span span")].map((span) => span.textContent?.trim()).join(", ");
    expect(visible).toBe("Helmi, Waits for your yes");
    expect(face.getAttribute("aria-label")?.startsWith(visible)).toBe(true);
  });
});

describe("the header's list", () => {
  it("shows the Heinzels of the other workspaces below the own ones, each with its home", async () => {
    const there = {
      ...{ id: other, name: "Nele", workspace: "larch", connection: "ws-1", role: "", mood: "", because: "" },
      ...{ jobs: [], wakes: ["Looks at the washing, every hour"], tags: [], follows: [], page: "", look: null },
      ...{ home: "https://larch.example.test:8460", path: `/heinzel/${other}`, as_of: "2026-12-26T14:00:00Z" },
      ...{ there: true, heard: null },
    };
    mockApi({
      "/api/heinzel/sessions": { sessions: [row(id)] },
      "/api/heinzel/neighbours": { heinzels: [there, { ...there, id, name: "Otto", there: false }] },
    });
    show(false);
    await userEvent.click(await screen.findByRole("button", { name: /Switch Heinzel$/ }));
    const list = within(await screen.findByRole("dialog"));
    const nele = await list.findByRole("link", { name: /^Nele/ });
    expect(nele).toHaveTextContent("On larch · Looks at the washing, every hour");
    expect(nele).toHaveAttribute("href", `${there.home}${there.path}`);
    expect(list.getByRole("link", { name: /^Otto/ })).toHaveTextContent("On larch, which is not there now");
    expect(list.getAllByRole("listitem").map((each) => each.textContent?.slice(0, 4))).toEqual([
      "Helm",
      "Nele",
      "Otto",
    ]);
  });
});

describe("deleting for good from the chat's own menu", () => {
  it("asks first, and does nothing by itself", async () => {
    const { calls } = mockApi({
      "/api/heinzel/sessions": { sessions: [row(id)] },
      "/api/heinzel/deletion-preview": { session_id: id, name: "Helmi", jobs: [], files: 0 },
    });
    show(false);
    await userEvent.click(await screen.findByRole("button", { name: /^Helmi.*Switch Heinzel$/ }));
    await userEvent.click(screen.getByRole("button", { name: "Delete Helmi for good…" }));
    const question = within(await screen.findByRole("alertdialog", { name: "Delete Helmi for good?" }));
    await userEvent.click(question.getByRole("button", { name: "Keep Helmi" }));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(calls.filter((call) => call.method === "POST")).toHaveLength(0);
  });

  it.each([
    {
      view: "its large view, which goes with it",
      at: `/heinzel/${id}?chat=${id}&inside=now`,
      to: "/heinzel",
      closed: 0,
    },
    { view: "another page, which stays", at: `/doctor?chat=${id}`, to: "/doctor", closed: 1 },
  ])("leaves the chat once it is deleted, beside $view", async ({ at, to, closed }) => {
    mockApi({
      "/api/heinzel/sessions": { sessions: [row(id)] },
      "/api/heinzel/deletion-preview": { session_id: id, name: "Helmi", jobs: [], files: 0 },
      "/api/heinzel/delete-for-good": { session_id: id, deleted_at: "2026-12-28T10:00:00Z" },
    });
    const onClose = vi.fn();
    show(false, at, onClose);
    await userEvent.click(await screen.findByRole("button", { name: /^Helmi.*Switch Heinzel$/ }));
    await userEvent.click(screen.getByRole("button", { name: "Delete Helmi for good…" }));
    const red = await screen.findByRole("button", { name: "Delete for good" });
    await waitFor(() => expect(red).toBeEnabled());
    await userEvent.click(red);
    await waitFor(() => expect(screen.getByTestId("address")).toHaveTextContent(new RegExp(`^${to}$`)));
    expect(onClose).toHaveBeenCalledTimes(closed);
  });
});

describe("the header's state", () => {
  it("says nothing while nothing goes on, and what it does with the working face while a turn runs", async () => {
    mockApi({ "/api/heinzel/sessions": { sessions: [row(id)] } });
    const { again } = show(false);
    const face = await screen.findByRole("button", { name: /^Helmi.*\. Switch Heinzel$/ });
    const picture = () => screen.getByRole("button", { name: "Customize Helmi" }).querySelector("svg");
    await waitFor(() => expect(face).toHaveAccessibleName("Helmi. Switch Heinzel"));
    expect(picture()).toHaveAttribute("data-state", "idle");
    again(true);
    expect(face).toHaveAccessibleName("Helmi, Thinks. Switch Heinzel");
    expect(picture()).toHaveAttribute("data-state", "hammering");
  });

  it("says what the running answer does, whatever else waits", async () => {
    mockApi({ "/api/heinzel/sessions": { sessions: [row(id, { activity: "waiting_for_you" })] } });
    show(true);
    const face = await screen.findByRole("button", { name: /^Helmi.*\. Switch Heinzel$/ });
    await waitFor(() => expect(face).toHaveAccessibleName("Helmi, Thinks. Switch Heinzel"));
  });

  it("follows the backend while the chat stays open", async () => {
    let activity = "working";
    mockApi({ "/api/heinzel/sessions": () => ({ sessions: [row(id, { activity })] }) });
    vi.useFakeTimers({ shouldAdvanceTime: true });
    show(false);
    const face = await screen.findByRole("button", { name: /^Helmi.*\. Switch Heinzel$/ });
    await waitFor(() => expect(face).toHaveAccessibleName("Helmi, Works on a job. Switch Heinzel"));
    activity = "waiting_for_you";
    await act(() => vi.advanceTimersByTimeAsync(21_000));
    await waitFor(() => expect(face).toHaveAccessibleName("Helmi, Waits for your yes. Switch Heinzel"));
  });

  it("shows New for a proposal that is idle, and the activity once it has one", async () => {
    mockApi({
      "/api/heinzel/sessions": {
        sessions: [row(id), row(other, { state: "proposed" })],
      },
    });
    const user = userEvent.setup();
    show(false);
    await user.click(await screen.findByRole("button", { name: /^Helmi.*\. Switch Heinzel$/ }));
    const list = await screen.findByRole("dialog", { name: "Your Heinzels" });
    const fritz = within(list).getByRole("button", { name: /Fritz/ });
    expect(within(fritz).getByText("New")).toBeInTheDocument();
  });

  it("lets a working proposal show Working, and a retired one Retired", async () => {
    mockApi({
      "/api/heinzel/sessions": {
        sessions: [row(id, { state: "retired" }), row(other, { state: "proposed", activity: "working" })],
      },
    });
    const user = userEvent.setup();
    show(false);
    await user.click(await screen.findByRole("button", { name: /^Helmi.*\. Switch Heinzel$/ }));
    const list = await screen.findByRole("dialog", { name: "Your Heinzels" });
    expect(within(within(list).getByRole("button", { name: /Fritz/ })).getByText("Working")).toBeInTheDocument();
    expect(within(within(list).getByRole("button", { name: /^Helmi/ })).getByText("Retired")).toBeInTheDocument();
  });
});
