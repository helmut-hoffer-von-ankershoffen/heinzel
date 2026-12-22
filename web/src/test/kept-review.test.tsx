// What a review found after pages began to keep their last data: an old meeting that looked fresh and could be joined, a
// refused sign-in that no longer ended what was shown, and Refresh behind a button without a name. `kept.test.tsx` holds
// the rule for every panel; these are the cases as they were met.
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { MenuBarSurface } from "@/layout/MenuBarCalendar";
import { InstalledView, type ViewEntry } from "@/plugins/Views";
import { doctor, shell } from "@/test/fixtures";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});
const pause = (ms: number) => act(() => new Promise<void>((resolve) => setTimeout(resolve, ms)));
const refused = { status: 401, body: { error: "refused" } };

function calendar(failure: { status: number; body: object }) {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const now = Date.now();
  const at = (minutes: number) => new Date(now + minutes * 60_000).toISOString();
  const current = {
    id: "1",
    title: "Budget",
    start: at(-10),
    end: at(90),
    conference_url: "https://meet.google.com/abc-defg-hij",
  };
  const state = { up: true };
  mockApi({
    ...shell,
    "/api/org/agenda": () => (state.up ? { current, next: null, problem: null, timezone: "UTC" } : failure),
  });
  return {
    fail: () => {
      state.up = false;
      return act(() => vi.advanceTimersByTimeAsync(61_000));
    },
  };
}

describe("an old meeting state is not shown as fresh, and nothing acts on it", () => {
  it("the footer's calendar item says that it is not fresh", async () => {
    const { fail } = calendar({ status: 503, body: {} });
    renderAt("/doctor");
    const item = await screen.findByRole("button", { name: /^Calendar: In Budget/ });
    await fail();
    expect(item).toHaveAccessibleName(/unavailable|offline|as of|not up to date/i);
  });
  it("offers no Join from it", async () => {
    const { fail } = calendar({ status: 503, body: {} });
    render(<MenuBarSurface />);
    expect(await screen.findByRole("link", { name: /Join Budget/ })).toBeInTheDocument();
    await fail();
    expect(screen.queryByRole("link", { name: /Join Budget/ })).not.toBeInTheDocument();
  });
});

describe("a refused sign-in ends what was shown", () => {
  it("in the calendar pane", async () => {
    const { fail } = calendar(refused);
    render(<MenuBarSurface />);
    await screen.findAllByText(/In Budget/);
    await fail();
    expect(screen.queryAllByText(/Budget/)).toHaveLength(0);
  });
  it("in the chat", async () => {
    const id = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
    let up = true;
    mockApi({
      ...shell,
      "/api/system/doctor": doctor,
      "/api/heinzel/sessions": () =>
        up
          ? {
              sessions: [
                { session_id: id, name: "Helmi", state: "awake", last_seq: 0, updated_at: "2026-11-14T09:00:00Z" },
              ],
            }
          : refused,
      "/api/heinzel/session": () =>
        up
          ? {
              session_id: id,
              heinzel_id: id,
              name: "Helmi",
              messages: [{ id: "m1", seq: 1, role: "user", text: "private words", status: "completed" }],
            }
          : refused,
    });
    const { client } = renderAt("/doctor");
    const chat = within(await screen.findByRole("complementary", { name: "Chat" }));
    await chat.findByText("private words");
    up = false;
    await act(() => client.refetchQueries({ queryKey: ["heinzel"] }).catch(() => undefined));
    await pause(1500);
    expect(chat.queryByText("private words")).not.toBeInTheDocument();
  });
  it("in a plugin page, also when the next refresh fails for another reason", async () => {
    let status = 200;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (request: Request) =>
        new URL(request.url).pathname === "/api/example/tasks"
          ? status === 200
            ? Response.json({ count: 3 })
            : new Response("no", { status })
          : new Response("{}", { status: 404 }),
      ),
    );
    const entry = {
      id: "example:tasks",
      title: "Tasks",
      fallback: "Use the CLI.",
      slot: "page",
      order: 0,
      refresh: 60,
      abi: 1,
      section: null,
      route: "/x",
      bundle: "/b.js",
      styles: [],
      actions: {},
      source: { path: "/example/tasks", method: "GET", query: {} },
      problem: null,
    } as ViewEntry;
    const client = queryClient();
    client.setQueryData(["view-factory", entry.id, entry.bundle], () => ({ data }: { data: unknown }) => (
      <p>{`Tasks: ${(data as { count?: number } | undefined)?.count}`}</p>
    ));
    render(
      <Providers client={client}>
        <MemoryRouter>
          <InstalledView entry={entry} onClose={() => undefined} />
        </MemoryRouter>
      </Providers>,
    );
    await screen.findByText("Tasks: 3");
    for (status of [403, 503] as number[])
      await act(() => client.refetchQueries({ queryKey: ["view-data", entry.id] }));
    await pause(50);
    expect(screen.queryByText("Tasks: 3")).not.toBeInTheDocument();
  });
  it("in a page of the app, also when the next refresh fails for another reason", async () => {
    let answer: unknown = doctor;
    mockApi({ ...shell, "/api/system/doctor": () => answer });
    const { client } = renderAt("/doctor");
    const main = within(await screen.findByRole("main"));
    await main.findAllByText(/uv is not on PATH/);
    for (const failure of [refused, { status: 503, body: { error: "busy" } }]) {
      answer = failure;
      await act(() => client.refetchQueries({ queryKey: ["system", "doctor"] }).catch(() => undefined));
      await pause(1500);
    }
    expect(main.queryAllByText(/uv is not on PATH/)).toHaveLength(0);
  }, 20_000);
});

describe("Refresh on a Heinzel's page on a phone", () => {
  it("stays behind a button with a name", async () => {
    // jsdom has no widths: under 480 px the Refresh button is hidden, and the title's menu is the only other place.
    const id = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
    mockApi({
      ...shell,
      "/api/heinzel/session": { session_id: id, heinzel_id: id, name: "Helmi", state: "awake", messages: [] },
    });
    renderAt(`/heinzel/${id}`);
    const refresh = await screen.findByRole("button", { name: /^Refresh/ });
    if (!refresh.className.includes("max-[479px]:hidden")) return;
    const menu = document.querySelector<HTMLElement>('.workspace-topbar [aria-haspopup="menu"]') as HTMLElement;
    expect(menu).toHaveAccessibleName();
    fireEvent.click(menu);
    expect(await screen.findByRole("menuitem", { name: /Refresh/ })).toBeInTheDocument();
  });
});
