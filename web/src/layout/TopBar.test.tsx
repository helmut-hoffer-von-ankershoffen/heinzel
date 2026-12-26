import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { HEARTBEAT } from "@/lib/refreshFeedback";
import { TopBar } from "./TopBar";

function bar(chatOpen: boolean) {
  return (
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <TopBar
          chatOpen={chatOpen}
          onToggleChat={() => {}}
          terminalOpen={false}
          onToggleTerminal={() => {}}
          calendarOpen={false}
          onOpenCalendar={() => {}}
        />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("TopBar title", () => {
  it("names a plugin's page as its declaration does", async () => {
    const client = new QueryClient();
    client.setQueryData(
      ["ui", "views"],
      [{ id: "weather:page", slot: "page", route: "/plugins/weather", title: "Weather" }],
    );
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={["/plugins/weather"]}>
          <TopBar
            chatOpen={false}
            onToggleChat={() => {}}
            terminalOpen={false}
            onToggleTerminal={() => {}}
            calendarOpen={false}
            onOpenCalendar={() => {}}
          />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByText("Weather")).toBeInTheDocument();
  });

  it("says beside a plugin's page where its numbers come from, and beside no other", async () => {
    const page = { slot: "page", title: "Weather" };
    const client = new QueryClient();
    client.setQueryData(
      ["ui", "views"],
      [
        { ...page, id: "weather:page", route: "/plugins/weather", about: { where: "The national weather service." } },
        { ...page, id: "weather:plain", route: "/plugins/plain", about: null },
      ],
    );
    const at = (path: string) =>
      render(
        <QueryClientProvider client={client}>
          <MemoryRouter initialEntries={[path]}>
            <TopBar
              chatOpen={false}
              onToggleChat={() => {}}
              terminalOpen={false}
              onToggleTerminal={() => {}}
              calendarOpen={false}
              onOpenCalendar={() => {}}
            />
          </MemoryRouter>
        </QueryClientProvider>,
      );
    const marked = at("/plugins/weather");
    const buttons = screen.getAllByRole("button");
    const sign = screen.getByRole("button", { name: "About these numbers" });
    expect(buttons.indexOf(sign)).toBe(buttons.indexOf(screen.getByRole("button", { name: "Weather" })) + 1);
    await userEvent.setup().click(sign);
    expect(screen.getByRole("dialog", { name: "About these numbers" })).toHaveTextContent(
      "The national weather service.",
    );
    marked.unmount();
    at("/plugins/plain");
    expect(screen.queryByRole("button", { name: "About these numbers" })).toBeNull();
  });

  it("lets the plugin's name go whole before the page's own name is cut", () => {
    const client = new QueryClient();
    client.setQueryData(
      ["ui", "views"],
      [{ id: "media:drafts", slot: "page", route: "/plugins/media", title: "Heinzel Media: Drafts" }],
    );
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={["/plugins/media"]}>
          <TopBar
            chatOpen={false}
            onToggleChat={() => {}}
            terminalOpen={false}
            onToggleTerminal={() => {}}
            calendarOpen={false}
            onOpenCalendar={() => {}}
          />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const title = screen.getByRole("button", { name: "Heinzel Media: Drafts" });
    // jsdom lays nothing out; web/e2e/titlebar.mjs measures it. Read aloud, the plugin's name still comes first.
    const row = title.firstElementChild;
    const [plugin, page] = Array.from(row?.children ?? []);
    expect([plugin?.textContent, page?.textContent]).toEqual(["Heinzel Media: ", "Drafts"]);
    // The page's name is placed first, so the plugin's is the one that wraps to the second line, which is not shown.
    expect(row).toHaveClass("flex-wrap", "h-[1lh]", "overflow-clip");
    expect(plugin).toHaveClass("order-2", "whitespace-pre"); // the space after the colon stays
    expect(page).toHaveClass("order-1", "max-w-full");
    expect(page?.querySelector("svg")).not.toBeNull(); // the arrow stands right behind the name
  });
});

describe("TopBar chat button", () => {
  it("places calendar and reload after terminal and before the mascot", () => {
    render(bar(false));
    const buttons = screen.getAllByRole("button");
    const terminal = buttons.findIndex((button) => /terminal/i.test(button.getAttribute("aria-label") ?? ""));
    const calendar = buttons.findIndex((button) => button.getAttribute("aria-label") === "Open calendar");
    const reload = buttons.findIndex((button) => /reload|refresh/i.test(button.getAttribute("aria-label") ?? ""));
    const chat = buttons.findIndex((button) => /chat/i.test(button.getAttribute("aria-label") ?? ""));
    expect(terminal).toBeGreaterThanOrEqual(0);
    expect([calendar, reload, chat]).toEqual([terminal + 1, terminal + 2, terminal + 3]);
  });
  it("puts the browser next to the terminal and keeps reload last before the mascot", () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <TopBar
            chatOpen={false}
            onToggleChat={() => {}}
            terminalOpen={false}
            onToggleTerminal={() => {}}
            calendarOpen={false}
            onOpenCalendar={() => {}}
            onToggleBrowser={() => {}}
          />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const labels = screen.getAllByRole("button").map((button) => button.getAttribute("aria-label") ?? "");
    const at = (pattern: RegExp) => labels.findIndex((label) => pattern.test(label));
    const terminal = at(/terminal/i);
    expect([at(/browser/i), at(/^Open calendar$/), at(/refresh/i), at(/chat/i)]).toEqual([
      terminal + 1,
      terminal + 2,
      terminal + 3,
      terminal + 4,
    ]);
  });
  it("is a Heinzelmännchen head with no background, open shown by a dot and aria-pressed", () => {
    const { container, rerender } = render(bar(false));
    const button = screen.getByRole("button", { name: /chat/i });
    expect(button).toHaveAttribute("aria-pressed", "false");
    expect(button.className).not.toContain("bg-accent");
    // A head only: the figure draws outside its box (a hat tilts, it hops), but the body below never hangs into the page.
    expect(container.querySelector('svg[data-view="head"]')).toHaveClass("[clip-path:inset(-60%_-60%_0_-60%)]");
    expect(screen.getByTestId("chat-open-dot")).toHaveClass("opacity-0");
    rerender(bar(true));
    expect(screen.getByRole("button", { name: /chat/i })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByTestId("chat-open-dot")).toHaveClass("opacity-100");
  });
});

function Probe({ fetcher }: { fetcher: () => Promise<string> }) {
  const { data } = useQuery({ queryKey: ["probe"], queryFn: fetcher, staleTime: Number.POSITIVE_INFINITY });
  return <output>{data}</output>;
}

/** The update plan's poll: every two seconds, on every screen; this one never answers. */
function Heartbeat({ fetcher }: { fetcher: () => Promise<string> }) {
  useQuery({ queryKey: ["web", "auto-update"], queryFn: fetcher, refetchInterval: 2_000, meta: HEARTBEAT });
  return null;
}

describe("TopBar reload", () => {
  it("rests while a heartbeat poll runs, and stops after a refresh that fails or times out", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const heartbeat = vi.fn(() => new Promise<string>(() => undefined));
    let settle: ((error: Error) => void) | undefined;
    const fetcher = vi.fn(() =>
      fetcher.mock.calls.length === 1
        ? Promise.resolve("first")
        : new Promise<string>((_, reject) => {
            settle = reject;
          }),
    );
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <Heartbeat fetcher={heartbeat} />
          <Probe fetcher={fetcher} />
          <TopBar
            chatOpen={false}
            onToggleChat={() => {}}
            terminalOpen={false}
            onToggleTerminal={() => {}}
            calendarOpen={false}
            onOpenCalendar={() => {}}
          />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await screen.findByText("first");
    expect(heartbeat).toHaveBeenCalled();
    const reload = screen.getByRole("button", { name: "Refresh" });
    // The heartbeat is still in flight, and the icon rests.
    await waitFor(() => expect(reload).toHaveAttribute("aria-busy", "false"));
    expect(client.getQueryState(["web", "auto-update"])?.fetchStatus).toBe("fetching");
    expect(reload.querySelector("svg")).not.toHaveClass("motion-safe:animate-spin");
    for (const failure of [new Error("down"), new DOMException("late", "TimeoutError") as Error]) {
      fireEvent.click(reload);
      await waitFor(() => expect(reload).toHaveAttribute("aria-busy", "true"));
      expect(reload.querySelector("svg")).toHaveClass("motion-safe:animate-spin");
      act(() => settle?.(failure));
      await waitFor(() => expect(reload).toHaveAttribute("aria-busy", "false"));
      expect(reload.querySelector("svg")).not.toHaveClass("motion-safe:animate-spin");
      expect(reload.querySelector("svg")).toHaveClass("text-bad");
    }
  });
  it("marks a failed refetch and clears the error as the next read starts", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    let fail = false;
    let resolve!: (value: string) => void;
    const fetcher = () =>
      fail
        ? Promise.reject(new Error("offline"))
        : new Promise<string>((done) => {
            resolve = done;
          });
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <Probe fetcher={fetcher} />
          <TopBar
            chatOpen={false}
            onToggleChat={() => {}}
            terminalOpen={false}
            onToggleTerminal={() => {}}
            calendarOpen={false}
            onOpenCalendar={() => {}}
          />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    act(() => resolve("first"));
    await screen.findByText("first");
    fail = true;
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    const failed = await screen.findByRole("button", { name: "Refresh — Refresh failed" });
    expect(failed.querySelector("svg")).toHaveClass("text-bad");
    fail = false;
    fireEvent.click(failed);
    const refresh = await screen.findByRole("button", { name: "Refresh" });
    await waitFor(() => expect(refresh).toHaveAttribute("aria-busy", "true"));
    expect(refresh.querySelector("svg")).toHaveClass("motion-safe:animate-spin");
    act(() => resolve("again"));
    await screen.findByText("again");
  });
  it("refetches even fresh queries on screen and shows the refetch while it runs", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const pending: ((value: string) => void)[] = [];
    const fetcher = vi.fn(() => new Promise<string>((resolve) => pending.push(resolve)));
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <Probe fetcher={fetcher} />
          <TopBar
            chatOpen={false}
            onToggleChat={() => {}}
            terminalOpen={false}
            onToggleTerminal={() => {}}
            calendarOpen={false}
            onOpenCalendar={() => {}}
          />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    act(() => pending.shift()?.("first"));
    await screen.findByText("first");
    const reload = screen.getByRole("button", { name: "Refresh" });
    await waitFor(() => expect(reload).toHaveAttribute("aria-busy", "false"));
    expect(reload).toHaveAttribute("title", "Refresh");
    fireEvent.click(reload);
    await waitFor(() => expect(reload).toHaveAttribute("aria-busy", "true"));
    // While it spins the tooltip says why; the accessible name stays the action.
    expect(reload.getAttribute("title")).toMatch(/^Getting the latest data… probe/);
    expect(reload).toHaveAccessibleName("Refresh");
    await waitFor(() => expect(fetcher).toHaveBeenCalledTimes(2));
    act(() => pending.shift()?.("second"));
    await screen.findByText("second");
    await waitFor(() => expect(reload).toHaveAttribute("aria-busy", "false"));
  });
});

function compactBar() {
  const client = new QueryClient({
    defaultOptions: { queries: { staleTime: Number.POSITIVE_INFINITY, retry: false } },
  });
  client.setQueryData(
    ["ui", "actions"],
    [
      {
        id: "clock:team",
        slots: { header: true },
        label: "Team clock",
        badge_label: "Time zones in working hours",
        icon: "clock",
        refresh: 300,
        badge: 2,
        effect: { kind: "command", command: "hz clock", runs: true },
      },
      {
        id: "clock:zero",
        slots: { header: true },
        label: "Idle clock",
        badge_label: "Idle time zones",
        icon: "clock",
        refresh: 300,
        badge: 0,
        effect: { kind: "command", command: "hz clock", runs: true },
      },
      {
        id: "clock:disabled",
        slots: { header: true },
        label: "Unavailable clock",
        icon: "clock",
        refresh: 300,
        effect: null,
        problem: "Clock service offline",
      },
      { id: "clock:hidden", slots: { header: false }, label: "Hidden clock", icon: "clock", refresh: 300 },
    ],
  );
  const terminal = vi.fn();
  const calendar = vi.fn();
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/doctor"]}>
        <button type="button">Outside</button>
        <TopBar
          chatOpen={false}
          onToggleChat={() => {}}
          terminalOpen={false}
          onToggleTerminal={terminal}
          calendarOpen={false}
          onOpenCalendar={calendar}
          onOpenNavigation={() => {}}
        />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { client, terminal, calendar };
}

describe("compact TopBar menus", () => {
  it("uses one labeled shortcut presentation for built-ins and dynamic plugin actions", async () => {
    const user = userEvent.setup();
    const { client, terminal, calendar } = compactBar();
    const invalidate = vi.spyOn(client, "invalidateQueries");
    const trigger = screen.getByRole("button", { name: "More workspace actions" });
    await user.click(trigger);
    const tools = screen.getByRole("region", { name: "More workspace actions" });
    const tool = within(tools);
    const shortcuts = ["Open a terminal", "Open calendar", "Refresh", "Team clock (2)", "Unavailable clock"].map(
      (name) => tool.getByRole("button", { name }),
    );
    expect(new Set(shortcuts.map((button) => button.className)).size).toBe(1);
    expect(shortcuts[0]).toHaveFocus();
    const team = tool.getByRole("button", { name: "Team clock (2)" });
    expect(team).toHaveTextContent("Team clock");
    expect(within(team).getByText("Time zones in working hours")).toBeVisible();
    expect(team).toHaveAccessibleDescription("Time zones in working hours");
    expect(team).not.toHaveAttribute("title");
    const idle = tool.getByRole("button", { name: "Idle clock" });
    expect(idle).not.toHaveAttribute("aria-describedby");
    expect(idle).not.toHaveTextContent("Idle time zones");
    expect(shortcuts[4]).toBeDisabled();
    // Why it does nothing is in words: a disabled button's tooltip reaches no finger and no keyboard.
    expect(within(shortcuts[4] as HTMLElement).getByText("Clock service offline")).toBeVisible();
    expect(shortcuts[4]).toHaveAccessibleDescription("Clock service offline");
    expect(shortcuts[4]).not.toHaveAttribute("title");
    expect(tool.queryByRole("button", { name: "Hidden clock" })).not.toBeInTheDocument();
    expect(tool.queryByText(/Copy/)).not.toBeInTheDocument();

    await user.keyboard("{Enter}");
    expect(terminal).toHaveBeenCalledOnce();
    expect(trigger).toHaveFocus();
    await user.click(trigger);
    await user.click(
      within(screen.getByRole("region", { name: "More workspace actions" })).getByRole("button", {
        name: "Open calendar",
      }),
    );
    expect(calendar).toHaveBeenCalledOnce();
    await user.click(trigger);
    await user.click(
      within(screen.getByRole("region", { name: "More workspace actions" })).getByRole("button", { name: "Refresh" }),
    );
    await waitFor(() => expect(invalidate).toHaveBeenCalledOnce());

    await user.click(trigger);
    await user.click(
      within(screen.getByRole("region", { name: "More workspace actions" })).getByRole("button", {
        name: "Team clock (2)",
      }),
    );
    expect(tools).not.toBeInTheDocument();
    // The command stays behind its existing confirmation even after the shortcuts pane closes.
    expect(await screen.findByRole("alertdialog")).toHaveTextContent("hz clock");
  });

  it("keeps the two copies under the screen title and preserves keyboard and outside dismissal", async () => {
    const user = userEvent.setup();
    compactBar();
    const copyText = vi.spyOn(navigator.clipboard, "writeText");
    const title = screen.getByRole("button", { name: "Doctor" });
    await user.click(title);
    // It holds things to do with this page, not other pages, and says so before and after it opens.
    expect(title).toHaveAttribute("title", "Copy this page’s link or command");
    const menu = screen.getByRole("menu", { name: "This page: Doctor" });
    expect(within(menu).getByText("This page")).toBeVisible();
    expect(within(menu).getByText("hz system doctor")).not.toHaveClass("truncate");
    const command = within(menu).getByRole("menuitem", { name: /Copy the hz command/ });
    const link = within(menu).getByRole("menuitem", { name: "Copy link to this screen" });
    expect(within(menu).getAllByRole("menuitem")).toEqual([command, link]);
    expect(command).toHaveFocus();
    await user.keyboard("{ArrowDown}");
    expect(link).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(title).toHaveFocus();
    expect(menu).not.toBeInTheDocument();

    await user.click(title);
    await user.keyboard("{Enter}");
    expect(copyText).toHaveBeenLastCalledWith("hz system doctor");
    await user.click(title);
    await user.keyboard("{End}{Enter}");
    expect(copyText).toHaveBeenLastCalledWith(window.location.origin + window.location.pathname);
    await user.click(title);
    await user.click(screen.getByRole("button", { name: "Outside" }));
    expect(title).toHaveAttribute("aria-expanded", "false");
  });
});
