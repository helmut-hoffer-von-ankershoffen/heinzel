import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { assertActionStructure } from "@/components/PaneActions";
import { shell } from "@/test/fixtures";
import { expectPane } from "@/test/pane";
import { eventStream, expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { axisLabel, type ChartData } from "./ChartBody";
import { ICONS, liveText, widgetText } from "./Contributions";

const entry = { module: "acme", plugin: "heinzel-acme", order: 500, refresh: 60, problem: null };

const status = [
  {
    ...entry,
    id: "acme:reviews",
    slots: { footer: true },
    item: {
      text: "3 reviews",
      tone: "warn",
      icon: "git-pull-request",
      detail: [{ text: "Oldest: 4 days", tone: "bad" }],
      actions: [
        {
          label: "Sync",
          effect: {
            kind: "operation",
            operation: "sync",
            arguments: {},
            call: {
              method: "POST",
              path: "/acme/sync",
              query: { dry_run: true },
              command: "hz acme sync --dry-run true",
              summary: "Sync the reviews.",
              read_only: false,
            },
          },
        },
      ],
    },
  },
  { ...entry, id: "acme:broken", slots: { footer: true }, item: null, problem: "acme:broken failed: RuntimeError" },
  {
    ...entry,
    id: "acme:zone",
    slots: { footer: false, sidebar: true },
    item: { text: "Lisbon", tone: "neutral", icon: "clock", live: { kind: "clock", zone: "Europe/Lisbon" } },
  },
];

const actions = [
  {
    ...entry,
    id: "acme:team",
    slots: { header: true },
    label: "Team clock",
    icon: "globe",
    badge: 2,
    badge_label: "Time zones in working hours",
    effect: { kind: "command", command: "hz clock", runs: true },
  },
  { ...entry, id: "acme:hidden", slots: { header: false }, label: "Hidden", icon: "zap", badge: 0, effect: null },
  {
    ...entry,
    module: "weather",
    plugin: "heinzel-weather",
    id: "weather:map",
    slots: { header: true },
    label: "Weather map",
    icon: "cloud-sun",
    badge: 0,
    effect: { kind: "command", command: "hz weather map", runs: true },
  },
];

const widgets = [
  {
    ...entry,
    id: "acme:at-work",
    slots: { today: true },
    refresh: 300,
    widget: { kind: "metric", label: "Zones at work now", value: "2/3", tone: "ok" },
  },
  {
    ...entry,
    id: "acme:commute",
    slots: { today: true },
    refresh: 300,
    widget: {
      kind: "graphic",
      label: "Commute home",
      value: "12 min",
      caption: "Light traffic",
      avatar: { accessories: ["sunglasses", "scarf"] },
    },
  },
  {
    ...entry,
    id: "acme:wide",
    slots: { today: true },
    refresh: 300,
    widget: { kind: "card", title: "Roadmap", body: "Three things", size: "wide", icon: "cloud-rain" },
  },
  {
    ...entry,
    module: "weather",
    plugin: "heinzel-weather",
    id: "weather:today",
    slots: { today: true },
    refresh: 900,
    widget: { kind: "card", title: "Weather", body: "Clear · 18°", icon: "cloud-sun" },
  },
];

const answers = {
  ...shell,
  "/api/system/ui/status": status,
  "/api/system/ui/actions": actions,
  "/api/system/ui/widgets": widgets,
  "/api/acme/sync": 1,
};

describe("Contributions", () => {
  it("shows each module's footer and sidebar items; a failing one is only a mark with its problem", async () => {
    mockApi(answers);
    const { container } = renderAt("/doctor");
    const footer = await screen.findByRole("button", { name: /^3 reviews/ });
    expect(footer.closest("[data-slot]")).toHaveAttribute("data-slot", "footer");
    expect(screen.getByRole("button", { name: /^acme:broken failed: RuntimeError, error$/ })).toBeInTheDocument();
    // In the sidebar only: its footer slot is off.
    const zone = await screen.findByText(/^Lisbon \d\d:\d\d:\d\d/);
    expect(zone.closest("[data-slot]")).toHaveAttribute("data-slot", "sidebar");
    await expectAccessible(container);
  });

  it.each(["footer", "sidebar"])(
    "preserves detail designations, state icons, sublines and times in %s",
    async (slot) => {
      mockApi({
        ...answers,
        "/api/system/ui/status": [
          {
            ...entry,
            id: "acme:clock",
            slots: { [slot]: true },
            item: {
              text: "Team time",
              icon: "clock",
              tone: "neutral",
              detail: [
                {
                  text: "Berlin",
                  badge: "Primary",
                  icon: "moon",
                  tone: "neutral",
                  secondary: "Starts in 1h 4m",
                  tooltip: "Sleeping",
                  live: { kind: "clock", zone: "Europe/Berlin" },
                },
              ],
            },
          },
        ],
      });
      renderAt("/doctor");
      await userEvent.hover(await screen.findByRole("button", { name: /^Team time/ }));
      const row = (await screen.findByText("Starts in 1h 4m")).closest("li");
      if (!row) throw new Error("Missing detail row");
      expect(within(row).getByText("Primary")).toBeInTheDocument();
      expect(row.querySelector(".lucide-moon")).toBeInTheDocument();
      expect(within(row).getByText(/^\d{2}:\d{2}:\d{2}$/)).toBeInTheDocument();
      expect(within(row).getByTitle("Sleeping")).toBeInTheDocument();
    },
  );

  it.each([true, false])("gives a sidebar line's kept pane a Close for a finger only (%s)", async (finger) => {
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: finger && query.includes("pointer: coarse"),
      addEventListener: () => {},
      removeEventListener: () => {},
    }));
    mockApi({
      ...answers,
      "/api/system/ui/status": [
        {
          ...entry,
          id: "acme:side",
          slots: { sidebar: true },
          item: { text: "Side line", icon: "clock", tone: "neutral", detail: [{ text: "Longer", tone: "neutral" }] },
        },
      ],
    });
    renderAt("/doctor");
    const user = userEvent.setup();
    const line = await screen.findByRole("button", { name: /^Side line/ });
    await user.click(line);
    const own = within(line.parentElement as HTMLElement);
    const pane = await own.findByRole("tooltip");
    // What the frames of the page go deaf by, so that a tap on one closes the pane.
    expect(pane).toHaveAttribute("data-pane-kept");
    const close = within(pane).queryByRole("button", { name: "Close" });
    expect(close !== null).toBe(finger);
    if (close) {
      await user.click(close);
      expect(own.queryByRole("tooltip")).not.toBeInTheDocument();
    }
    vi.unstubAllGlobals();
  });

  it("keeps a switch's longer lines in Details instead of bullets under it", async () => {
    const call = (operation: string) => ({
      method: "POST",
      path: `/acme/${operation}`,
      query: {},
      body: {},
      command: `hz acme ${operation}`,
      summary: `${operation} sharing`,
      read_only: false,
    });
    mockApi({
      ...answers,
      "/api/system/ui/status": [
        {
          ...entry,
          id: "acme:share",
          slots: { footer: true },
          item: {
            text: "Sharing",
            icon: "link",
            tone: "neutral",
            detail: [{ text: "A longer explanation that belongs on demand only.", tone: "neutral" }],
            toggle: {
              label: "Share over Acme",
              checked: false,
              requested: true,
              enable: { operation: "enable", arguments: {}, call: call("enable") },
              disable: { operation: "disable", arguments: {}, call: call("disable") },
              apply_settings: {},
              status: null,
              problem: null,
            },
          },
        },
      ],
    });
    const user = userEvent.setup();
    renderAt("/doctor");
    await user.hover(await screen.findByRole("button", { name: /^Sharing/ }));
    const control = await screen.findByRole("switch", { name: "Share over Acme" });
    expect(control).toHaveAttribute("aria-checked", "true");
    // The chat beside the screen has its own live region; this one is the switch's.
    expect(screen.getByText("Turning on…")).toHaveAttribute("role", "status");
    expect(screen.getByText("A longer explanation that belongs on demand only.")).not.toBeVisible();
    await user.click(screen.getByText("Details"));
    expect(screen.getByText("Details").closest("details")).toHaveAttribute("open");
    expect(screen.getByText("A longer explanation that belongs on demand only.")).toBeVisible();
  });

  it("shows a switch's one provider line as its status line, with no Details that only repeat it", async () => {
    const call = (operation: string) => ({
      method: "POST",
      path: `/acme/${operation}`,
      query: {},
      body: {},
      command: `hz acme ${operation}`,
      summary: `${operation} sharing`,
      read_only: false,
    });
    const item = (detail: string[]) => ({
      ...entry,
      id: "acme:share",
      slots: { footer: true },
      item: {
        text: "Sharing",
        icon: "link",
        tone: "neutral",
        detail: detail.map((text) => ({ text, tone: "neutral" })),
        toggle: {
          label: "Share over Acme",
          checked: false,
          requested: false,
          enable: { operation: "enable", arguments: {}, call: call("enable") },
          disable: { operation: "disable", arguments: {}, call: call("disable") },
          apply_settings: {},
          status: null,
          problem: null,
        },
      },
    });
    mockApi({ ...answers, "/api/system/ui/status": [item(["Private sharing is off."])] });
    renderAt("/doctor");
    await userEvent.hover(await screen.findByRole("button", { name: /^Sharing/ }));
    const pane = await screen.findByRole("region", { name: "Sharing" });
    await within(pane).findByRole("switch", { name: "Share over Acme" });
    expect(within(pane).getByRole("status")).toHaveTextContent(/^Private sharing is off\.$/);
    expect(within(pane).queryByText("Details")).toBeNull();
  });

  it("keeps a switch's further provider lines in Details after its status line", async () => {
    const call = (operation: string) => ({
      method: "POST",
      path: `/acme/${operation}`,
      query: {},
      body: {},
      command: `hz acme ${operation}`,
      summary: `${operation} sharing`,
      read_only: false,
    });
    mockApi({
      ...answers,
      "/api/system/ui/status": [
        {
          ...entry,
          id: "acme:share",
          slots: { footer: true },
          item: {
            text: "Sharing",
            icon: "link",
            tone: "warn",
            detail: [
              { text: "Sharing is blocked.", tone: "neutral" },
              { text: "Another service uses this address.", tone: "neutral" },
            ],
            toggle: {
              label: "Share over Acme",
              checked: false,
              requested: false,
              enable: { operation: "enable", arguments: {}, call: call("enable") },
              disable: { operation: "disable", arguments: {}, call: call("disable") },
              apply_settings: {},
              status: null,
              problem: null,
            },
          },
        },
      ],
    });
    renderAt("/doctor");
    await userEvent.hover(await screen.findByRole("button", { name: /^Sharing/ }));
    const pane = await screen.findByRole("region", { name: "Sharing" });
    await within(pane).findByRole("switch", { name: "Share over Acme" });
    expect(within(pane).getByRole("status")).toHaveTextContent(/^Sharing is blocked\.$/);
    expect(within(pane).getByText("Another service uses this address.")).not.toBeVisible();
    expect(within(pane).getAllByText("Sharing is blocked.")).toHaveLength(1);
    await userEvent.click(within(pane).getByText("Details"));
    expect(within(pane).getByText("Another service uses this address.")).toBeVisible();
  });

  it("draws a switch's Share, Copy and Open with the provider's actions in the pane's one frame row", async () => {
    const call = (operation: string) => ({
      method: "POST",
      path: `/acme/${operation}`,
      query: {},
      body: {},
      command: `hz acme ${operation}`,
      summary: `${operation} sharing`,
      read_only: false,
    });
    mockApi({
      ...answers,
      "/api/system/ui/status": [
        {
          ...entry,
          id: "acme:share",
          slots: { footer: true },
          item: {
            text: "Sharing",
            icon: "link",
            tone: "ok",
            actions: [{ label: "Open settings", icon: "list-checks", effect: { kind: "navigate", path: "/doctor" } }],
            toggle: {
              label: "Share over Acme",
              checked: true,
              requested: true,
              url: "https://workstation.example.test/",
              enable: { operation: "enable", arguments: {}, call: call("enable") },
              disable: { operation: "disable", arguments: {}, call: call("disable") },
              apply_settings: {},
              status: null,
              problem: null,
            },
          },
        },
      ],
    });
    renderAt("/doctor");
    await userEvent.hover(await screen.findByRole("button", { name: /^Sharing/ }));
    const pane = await screen.findByRole("region", { name: "Sharing" });
    const rows = pane.querySelectorAll("[data-pane-actions]");
    expect(rows).toHaveLength(1);
    // The frame's row, a direct child of the pane after its content, holds the switch's actions and the provider's.
    expect(rows[0]).toHaveAttribute("data-pane-frame");
    expect(rows[0]?.parentElement).toBe(pane);
    const row = rows[0] as HTMLElement;
    expect(within(row).getByRole("link", { name: "Open" })).toHaveAttribute(
      "href",
      "https://workstation.example.test/",
    );
    expect(within(row).getByRole("button", { name: "Open settings" })).toBeInTheDocument();
    expect(within(pane).getByRole("switch", { name: "Share over Acme" }).closest("[data-pane-actions]")).toBeNull();
    await expectPane(pane);
  });

  it("names a footer clock's pane by its zone, without a heading that repeats the time", async () => {
    mockApi({
      ...answers,
      "/api/system/ui/status": [
        {
          ...entry,
          id: "clock:world",
          slots: { footer: true },
          item: {
            text: "Berlin",
            tone: "neutral",
            presentation: "value",
            live: { kind: "clock", zone: "Europe/Berlin" },
            detail: [
              { text: "Berlin", badge: "Primary", tone: "neutral", live: { kind: "clock", zone: "Europe/Berlin" } },
              { text: "New York", tone: "neutral", live: { kind: "clock", zone: "America/New_York" } },
            ],
            actions: [{ label: "Open", effect: { kind: "command", command: "hz clock", runs: true } }],
          },
        },
      ],
    });
    const user = userEvent.setup();
    renderAt("/doctor");
    await user.hover(await screen.findByRole("button", { name: /^Berlin \d\d:\d\d:\d\d/ }));
    const pane = await screen.findByRole("region", { name: "Berlin" });
    expect(within(pane).queryByText(/^Berlin \d\d:\d\d:\d\d$/)).not.toBeInTheDocument();
    expect(within(pane).getByText("New York")).toBeInTheDocument();
    expect(within(pane).getByRole("button", { name: "Open" })).toBeInTheDocument();
    await expectPane(pane);
  });

  it("asks before a write and runs exactly the call the server built", async () => {
    const { calls } = mockApi({ ...answers, "/api/stream/acme/sync": () => eventStream([]) });
    const user = userEvent.setup();
    renderAt("/doctor");
    await user.hover(await screen.findByRole("button", { name: /^3 reviews/ }));
    await user.click(await screen.findByRole("button", { name: "Sync" }));
    const dialog = await screen.findByRole("dialog", { name: "Sync the reviews." });
    expect(within(dialog).getByText("hz acme sync --dry-run true")).toBeInTheDocument();
    expect(calls.some((call) => new URL(call.url).pathname === "/api/stream/acme/sync")).toBe(false);
    await user.click(within(dialog).getByRole("button", { name: "Run it" }));
    await waitFor(() => {
      const sync = calls.find((call) => new URL(call.url).pathname === "/api/stream/acme/sync");
      expect(sync?.method).toBe("POST");
      expect(new URL(sync?.url ?? "http://x").searchParams.get("dry_run")).toBe("true");
    });
  });

  it("adds header buttons with their badge, leaving out hidden ones", async () => {
    mockApi(answers);
    renderAt("/doctor");
    expect(await screen.findByRole("button", { name: "Team clock (2)" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Hidden/ })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Weather map" })).toBeInTheDocument();
    const team = screen.getByRole("button", { name: "Team clock (2)" });
    const hint = screen
      .getAllByRole("tooltip", { hidden: true })
      .find((tip) => tip.id === team.getAttribute("aria-describedby"));
    if (!hint) throw new Error("the badge hover pane is missing");
    expect(hint).toHaveTextContent(/^Time zones in working hours · 2$/);
    expect(team).toHaveAccessibleDescription("Time zones in working hours · 2");
    expect(hint).toHaveClass("hidden", "group-hover/badge:block", "group-focus-within/badge:block");
    expect(screen.getByRole("button", { name: "Weather map" })).not.toHaveAttribute("aria-describedby");
    expect(screen.queryByRole("button", { name: "Open weather report" })).not.toBeInTheDocument();
  });

  it("uses the action title and the visible badge when an older plugin supplies no badge label", async () => {
    mockApi({
      ...answers,
      "/api/system/ui/actions": [{ ...actions[0], label: "Inbox", badge: "99+", badge_label: undefined }],
    });
    renderAt("/doctor");
    const inbox = await screen.findByRole("button", { name: "Inbox (99+)" });
    expect(inbox).toHaveTextContent("99+");
    expect(inbox).toHaveAccessibleDescription("Inbox · 99+");
  });

  it("forwards a private contribution's flat JSON body without putting nested or sensitive values in the URL", async () => {
    const body = { name: "Personal draft", appearance: { hat: "blue", accessories: ["scarf"] } };
    const { calls } = mockApi({
      ...answers,
      "/api/stream/harbor/profile": () => eventStream([]),
      "/api/system/ui/status": [
        {
          ...entry,
          id: "harbor:profile",
          slots: { footer: true },
          item: {
            text: "Edit personal helper",
            icon: "bot",
            tone: "neutral",
            effect: {
              kind: "operation",
              operation: "profile",
              arguments: body,
              call: {
                method: "POST",
                path: "/harbor/profile",
                query: {},
                body,
                command: "hz harbor profile",
                summary: "Save the helper.",
                read_only: false,
              },
            },
          },
        },
      ],
    });
    const user = userEvent.setup();
    renderAt("/doctor");
    await user.hover(await screen.findByRole("button", { name: /Edit personal helper/ }));
    await user.click(await screen.findByRole("button", { name: "Run" }));
    const dialog = await screen.findByRole("dialog", { name: "Save the helper." });
    expect(calls.some((call) => new URL(call.url).pathname === "/api/stream/harbor/profile")).toBe(false);
    await user.click(within(dialog).getByRole("button", { name: "Run it" }));
    await waitFor(() =>
      expect(calls.some((call) => new URL(call.url).pathname === "/api/stream/harbor/profile")).toBe(true),
    );
    const sent = calls.find((call) => new URL(call.url).pathname === "/api/stream/harbor/profile");
    expect(new URL(sent?.url ?? "http://x").search).toBe("");
    expect(sent?.headers.get("Content-Type")).toBe("application/json");
    expect(await sent?.json()).toEqual(body);
  });

  it("asks the default Heinzel about a widget, framed as the module's text, without sending it", async () => {
    const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
    mockApi({
      ...answers,
      "/api/heinzel/sessions": {
        sessions: [
          { session_id: helmi, name: "Helmi", state: "awake", last_seq: 1, updated_at: "2026-11-14T09:00:00Z" },
        ],
      },
      "/api/heinzel/session": { session_id: helmi, heinzel_id: helmi, name: "Helmi", messages: [] },
    });
    const user = userEvent.setup();
    renderAt("/");
    const card = (await screen.findByText("2/3")).closest("li") as HTMLElement;
    await user.click(await within(card).findByRole("button", { name: "Ask Helmi" }));
    const chat = within(await screen.findByRole("complementary", { name: "Chat" }));
    const composer = (await chat.findByLabelText("Message Helmi")) as HTMLTextAreaElement;
    await waitFor(() => expect(composer.value).toBe("On my Today page the card “Zones at work now” says: 2/3\n"));
    assertActionStructure(card);
    sessionStorage.clear();
  });

  it("puts widgets on Today with dismiss, and no Ask while no Heinzel is named", async () => {
    mockApi(answers);
    renderAt("/");
    const card = (await screen.findByText("2/3")).closest("li") as HTMLElement;
    expect(within(card).getByText("Zones at work now")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Weather" })).toBeInTheDocument();
    // A card with nothing else to offer has no bottom row; Dismiss is the corner's chrome.
    expect(within(card).queryByRole("button", { name: "Ask about it" })).not.toBeInTheDocument();
    expect(card.querySelector("[data-pane-actions]")).toBeNull();
    const dismiss = within(card).getByRole("button", { name: "Hide Zones at work now" });
    expect(dismiss.closest("[data-pane-chrome]")).toHaveClass("absolute", "top-1.5", "right-1.5");
    assertActionStructure(card);
  });

  /** A server that remembers `hide` and `show` for the today slot, as the user file does. */
  function stateful() {
    const off = new Set<string>();
    const widgetsNow = () => widgets.map((w) => ({ ...w, slots: { today: !off.has(w.id) } }));
    const listNow = () =>
      widgets.map((w) => ({
        id: w.id,
        module: w.module,
        kind: "widget",
        title: w.id === "acme:at-work" ? "Zones at work" : w.id,
        slots: { today: !off.has(w.id) },
        defaults: { today: true },
      }));
    const item = (request: Request) => new URL(request.url).searchParams.get("item") ?? "";
    return mockApi({
      ...answers,
      "/api/system/ui/widgets": (request: Request) => {
        const only = new URL(request.url).searchParams.get("item");
        return widgetsNow().filter((w) => !only || w.id === only);
      },
      "/api/system/ui/list": () => listNow(),
      "/api/system/ui/hide": (request: Request) => {
        off.add(item(request));
        return listNow();
      },
      "/api/system/ui/show": (request: Request) => {
        off.delete(item(request));
        return listNow();
      },
      "/api/system/ui/restore": () => {
        off.clear();
        return listNow();
      },
    });
  }

  it("opens a card's detail page from Open in the corner, and the showing view's own page wins", async () => {
    const opened = [
      { ...widgets[0], detail: { kind: "navigate", path: "/doctor" } },
      {
        ...widgets[1],
        id: "acme:views",
        detail: { kind: "navigate", path: "/doctor" },
        views: [
          { id: "one", label: "One", widget: widgets[1]?.widget },
          {
            id: "two",
            label: "Two",
            widget: { kind: "metric", label: "Second", value: "7" },
            detail: { kind: "navigate", path: "/doctor/activity?show=compute" },
          },
        ],
      },
      ...widgets.slice(2),
    ];
    mockApi({ ...answers, "/api/system/ui/widgets": opened });
    const user = userEvent.setup();
    const { router } = renderAt("/");
    const card = (await screen.findByText("2/3")).closest("li") as HTMLElement;
    const open = within(card).getByRole("button", { name: "Open Zones at work now" });
    // The same corner on every card, left of Hide, and only on cards that have a page.
    expect(open.closest("[data-pane-chrome]")).toBe(
      within(card).getByRole("button", { name: "Hide Zones at work now" }).closest("[data-pane-chrome]"),
    );
    const weather = screen.getByRole("heading", { name: "Weather" }).closest("li") as HTMLElement;
    expect(within(weather).queryByRole("button", { name: /^Open / })).not.toBeInTheDocument();
    assertActionStructure(card);
    await expectAccessible(card);
    // The card with views opens the showing view's page once the person flips to it.
    const views = (await screen.findByText("Commute home")).closest("li") as HTMLElement;
    await user.click(within(views).getByRole("tab", { name: "Two" }));
    await user.click(within(views).getByRole("button", { name: "Open Commute home" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/doctor/activity"));
    expect(router.state.location.search).toBe("?show=compute");
    await router.navigate("/");
    await user.click(await screen.findByRole("button", { name: "Open Zones at work now" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/doctor"));
  });

  it("hides a widget with Hide, says so with Undo, and Undo brings it back", async () => {
    const { calls } = stateful();
    const user = userEvent.setup();
    renderAt("/");
    const card = (await screen.findByText("2/3")).closest("li") as HTMLElement;
    expect(screen.queryByRole("button", { name: /^Hidden widgets/ })).not.toBeInTheDocument();
    await user.click(within(card).getByRole("button", { name: "Hide Zones at work now" }));
    await waitFor(() => expect(screen.queryByText("2/3")).not.toBeInTheDocument());
    const hide = calls.find((call) => new URL(call.url).pathname === "/api/system/ui/hide");
    expect(hide?.method).toBe("POST");
    expect(new URL(hide?.url ?? "http://x").searchParams.get("slot")).toBe("today");
    // The chat beside Today has its own live region; the toast is the one that says Hidden.
    const toast = await waitFor(() => {
      const found = screen.getAllByRole("status", { name: "" }).find((item) => item.textContent?.includes("Hidden."));
      if (!found) throw new Error("no Hidden. toast yet");
      return found;
    });
    await user.click(within(toast).getByRole("button", { name: "Undo" }));
    expect(await screen.findByText("2/3")).toBeInTheDocument();
  });

  it("says in one line that a card could not be hidden, and keeps the card", async () => {
    mockApi({
      ...answers,
      "/api/system/ui/widgets": widgets,
      "/api/system/ui/hide": Response.json({ error: "read-only settings" }, { status: 500 }),
    });
    const user = userEvent.setup();
    renderAt("/");
    const card = (await screen.findByText("2/3")).closest("li") as HTMLElement;
    await user.click(within(card).getByRole("button", { name: "Hide Zones at work now" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("hz could not hide “Zones at work now”.");
    expect(screen.getByText("2/3")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Undo" })).not.toBeInTheDocument();
  });

  it("puts the keyboard on the next card after the X of one, never on nothing", async () => {
    stateful();
    const user = userEvent.setup();
    renderAt("/");
    const card = (await screen.findByText("2/3")).closest("li") as HTMLElement;
    const next = card.nextElementSibling as HTMLElement;
    within(card).getByRole("button", { name: "Hide Zones at work now" }).focus();
    await user.keyboard("{Enter}");
    await waitFor(() => expect(screen.queryByText("2/3")).not.toBeInTheDocument());
    await waitFor(() => expect(next).toContainElement(document.activeElement as HTMLElement));
  });

  it("lists hidden widgets on Today with a count, restores one or all, and goes away when none is hidden", async () => {
    const { calls } = stateful();
    const user = userEvent.setup();
    renderAt("/");
    await screen.findByText("2/3");
    for (const [id, name] of [
      ["acme:at-work", "Zones at work now"],
      ["acme:wide", "Roadmap"],
    ]) {
      const li = document.querySelector(`[data-widget="${id}"]`) as HTMLElement;
      await user.click(within(li).getByRole("button", { name: `Hide ${name}` }));
    }
    const control = await screen.findByRole("button", { name: "Hidden widgets (2)" });
    expect(control).toHaveTextContent("");
    await user.click(control);
    const dialog = await screen.findByRole("dialog", { name: "Hidden widgets" });
    expect(within(dialog).getByText("Zones at work now")).toBeInTheDocument();
    expect(within(dialog).getAllByText("acme")).toHaveLength(2);
    assertActionStructure(dialog);
    await user.click(within(dialog).getByRole("button", { name: "Restore Zones at work now" }));
    expect(await screen.findByText("2/3")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Hidden widgets (1)" })).toBeInTheDocument();
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Restore all" }));
    await screen.findByText("Roadmap");
    const restores = calls.filter((request) => new URL(request.url).pathname === "/api/system/ui/restore");
    expect(restores.map((request) => new URL(request.url).searchParams.get("slot"))).toEqual(["today"]);
    await waitFor(() => expect(screen.queryByRole("button", { name: /^Hidden widgets/ })).not.toBeInTheDocument());
  });

  it("shows one card per contribution id, however often the list repeats it", async () => {
    mockApi({ ...answers, "/api/system/ui/widgets": [...widgets, ...widgets] });
    renderAt("/");
    await screen.findByText("2/3");
    expect(screen.getAllByText("2/3")).toHaveLength(1);
    expect(document.querySelectorAll('[data-widget="acme:at-work"]')).toHaveLength(1);
  });

  it("lays widgets out by the size they ask for, or their kind's default", async () => {
    mockApi(answers);
    renderAt("/");
    const sizeOf = async (text: string) => ((await screen.findByText(text)).closest("li") as HTMLElement).dataset.size;
    expect(await sizeOf("2/3")).toBe("small");
    expect(await sizeOf("Roadmap")).toBe("wide");
    expect(await sizeOf("12 min")).toBe("medium");
    const roadmap = (await screen.findByText("Roadmap")).closest("li") as HTMLElement;
    expect(within(roadmap).getByText("Three things").className).not.toMatch(/truncate|line-clamp|nowrap/);
    expect(within(roadmap).getByRole("heading", { name: "Roadmap" }).querySelector("svg")).toBeInTheDocument();
  });

  it("draws a graphic widget: a big value beside a Heinzelmännchen dressed by data", async () => {
    mockApi(answers);
    renderAt("/");
    const card = (await screen.findByText("12 min")).closest("li") as HTMLElement;
    expect(within(card).getByText("Light traffic")).toBeInTheDocument();
    expect(within(card).getByRole("img", { name: /Your Heinzelmännchen.*sunglasses.*scarf/ })).toBeInTheDocument();
    await expectAccessible(card.parentElement as HTMLElement);
  });
});

describe("Graphic widget rows", () => {
  const merged = {
    ...entry,
    module: "weather",
    plugin: "heinzel-weather",
    id: "weather:weather-today",
    slots: { today: true },
    refresh: 900,
    widget: {
      kind: "graphic" as const,
      label: "Weather today",
      value: "-3°C",
      caption: "Woodtown",
      detail: "Partly cloudy · feels like -7°C, wear a scarf",
      avatar: { accessories: ["scarf" as const] },
      tone: "neutral" as const,
      row_layout: "columns" as const,
      rows: [
        {
          label: "Sun",
          icon: "cloud-snow" as const,
          icon_label: "Snow",
          value: "-4 to 0°C",
          detail: "0% rain",
          tone: "neutral" as const,
        },
        {
          label: "Mon",
          icon: "sun" as const,
          icon_label: "Sunny",
          value: "-2 to 3°C",
          hint: "Dry and bright",
          tone: "neutral" as const,
        },
        {
          label: "Tue",
          value: "1 to 4°C",
          tone: "warn" as const,
          timeline: {
            summary: "Works 09:00 to 17:00; now 14:20, at work",
            segments: [
              { start_minute: 0, end_minute: 420, kind: "night" as const },
              { start_minute: 540, end_minute: 1020, kind: "work" as const },
              { start_minute: 1020, end_minute: 1440, kind: "off" as const },
            ],
            now_minute: 860,
          },
        },
      ],
    },
  };

  it("draws the figure, the value, both lines and one compact entry per row with words for every icon", async () => {
    mockApi({ ...answers, "/api/system/ui/widgets": [merged] });
    renderAt("/");
    const card = (await screen.findByText("-3°C")).closest("li") as HTMLElement;
    expect(within(card).getByText("Woodtown")).toBeInTheDocument();
    expect(within(card).getByText("Partly cloudy · feels like -7°C, wear a scarf")).toBeInTheDocument();
    const rows = card.querySelector("[data-graphic-rows]") as HTMLElement;
    const items = within(rows).getAllByRole("listitem");
    expect(items.map((item) => item.textContent)).toEqual([
      "SunSnow-4 to 0°C0% rain",
      "MonSunny-2 to 3°CDry and bright",
      "Tue1 to 4°C",
    ]);
    // The 24-hour strip: one image named by its summary, a stretch per segment at its place, and now marked.
    const strip = within(items[2] as HTMLElement).getByRole("img", {
      name: "Works 09:00 to 17:00; now 14:20, at work",
    });
    const stretches = [...strip.querySelectorAll<HTMLElement>("[data-kind]")];
    const pct = (value: string) => Number.parseFloat(value).toFixed(1);
    expect(stretches.map((el) => [el.dataset.kind, pct(el.style.left), pct(el.style.width)])).toEqual([
      ["night", "0.0", "29.2"],
      ["work", "37.5", "33.3"],
      ["off", "70.8", "29.2"],
    ]);
    expect(pct((strip.querySelector("[data-now]") as HTMLElement).style.left)).toBe("59.7");
    expect(items[1]).toHaveAttribute("title", "Dry and bright");
    expect(within(items[0] as HTMLElement).getByText("Snow")).toHaveClass("sr-only");
    for (const icon of rows.querySelectorAll("svg")) expect(icon).toHaveAttribute("aria-hidden");
    await expectAccessible(card.parentElement as HTMLElement);
  });

  it("tells the time in a zone by the app's own clock, not by the minute of the last reading", async () => {
    const strip = {
      summary: "Works 09:00 to 17:00",
      now_minute: 716,
      segments: merged.widget.rows[2]?.timeline?.segments,
    };
    const row = { label: "Berlin", value: "11:56", clock_zone: "Europe/Berlin", tone: "neutral", timeline: strip };
    const rows = [row, { label: "Auckland", value: "23:56", clock_zone: "Pacific/Auckland", tone: "neutral" }];
    const widget = { ...merged.widget, value: "11:56", clock_zone: "Europe/Berlin", rows } as typeof merged.widget;
    vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-22T11:00:29Z") });
    try {
      mockApi({ ...answers, "/api/system/ui/widgets": [{ ...merged, widget }] });
      renderAt("/");
      const card = (await screen.findByText("Woodtown")).closest("li") as HTMLElement;
      expect(within(card).getAllByText("12:00")).toHaveLength(2);
      expect(within(card).getByText("Wed 00:00")).toBeInTheDocument(); // there it is tomorrow already
      expect(card).not.toHaveTextContent("11:56");
      const mark = () => Number.parseFloat((card.querySelector("[data-now]") as HTMLElement).style.left);
      expect(mark()).toBeCloseTo(50);
      expect(widgetText(widget)).toContain("Berlin: 12:00");
      vi.setSystemTime(new Date("2026-12-22T11:05:01Z")); // no new reading: the page is seen again (`useMinute`)
      act(() => void document.dispatchEvent(new Event("visibilitychange")));
      expect(within(card).getAllByText("12:05")).toHaveLength(2);
      expect(within(card).getByText("Wed 00:05")).toBeInTheDocument();
      expect(mark()).toBeCloseTo((725 / 1440) * 100);
    } finally {
      vi.useRealTimers();
    }
  });

  it("cuts no line of a list or of the left column: what is too long goes on below", async () => {
    const text = "Picture service, demo account: its key is no longer valid, sign in again";
    const detail = "Read an hour ago, and it is asked again as soon as the key is a new one";
    const line = "Sign in to the picture service again on the Mac that serves it";
    const list = { ...merged, id: "media:today", widget: { kind: "list", title: "Media", items: [{ text, detail }] } };
    const beside = { ...status[0], id: "media:key", slots: { footer: false, sidebar: true } };
    mockApi({
      ...answers,
      "/api/system/ui/widgets": [list],
      "/api/system/ui/status": [{ ...beside, item: { text: line, tone: "warn", icon: "circle-alert" } }],
    });
    renderAt("/");
    for (const words of [text, detail, line])
      expect((await screen.findByText(words)).className).not.toMatch(/truncate|line-clamp|nowrap/);
  });

  it("shows both of two items that say the same", async () => {
    const complaint = vi.spyOn(console, "error");
    const items = [
      { text: "The bell rings twice", detail: "Not started yet" },
      { text: "The bell rings twice", detail: "Being worked on" },
    ];
    const list = { ...merged, id: "issues:today", widget: { kind: "list", title: "Your issues", items } };
    mockApi({ ...answers, "/api/system/ui/widgets": [list] });
    renderAt("/");
    expect(await screen.findAllByText("The bell rings twice")).toHaveLength(2);
    expect(complaint.mock.calls.flat().join(" ")).not.toContain("same key");
  });

  it("keeps the last reading's time in a zone this browser doesn't know, and the rest of Today", async () => {
    const strip = {
      summary: "Works 09:00 to 17:00",
      now_minute: 720,
      segments: merged.widget.rows[2]?.timeline?.segments,
    };
    const row = { label: "Mars", value: "11:56", clock_zone: "Mars/Base", tone: "neutral", timeline: strip };
    const widget = { ...merged.widget, value: "11:57", clock_zone: "Mars/Base", rows: [row] } as typeof merged.widget;
    const list = {
      ...merged,
      id: "clock:zones",
      widget: {
        kind: "list",
        title: "World clock",
        items: [{ text: "Mars", live: { kind: "clock", zone: "Mars/Base" } }],
      },
    };
    mockApi({ ...answers, "/api/system/ui/widgets": [{ ...merged, widget }, list] });
    renderAt("/");
    const card = (await screen.findByText("11:57")).closest("li") as HTMLElement;
    expect(within(card).getByText("11:56")).toBeInTheDocument();
    expect((card.querySelector("[data-now]") as HTMLElement).style.left).toBe("50%");
    expect(await screen.findByText("World clock")).toBeInTheDocument();
    expect(widgetText(widget)).toContain("Mars: 11:56");
  });

  it("stacks the rows: each row's text on one line and its strip below it, outside that line", async () => {
    const stacked = { ...merged, widget: { ...merged.widget, row_layout: "stacked" as const } };
    mockApi({ ...answers, "/api/system/ui/widgets": [stacked] });
    renderAt("/");
    const card = (await screen.findByText("-3°C")).closest("li") as HTMLElement;
    const rows = card.querySelector("[data-graphic-rows]") as HTMLElement;
    expect(rows).toHaveAttribute("data-graphic-rows", "stacked");
    expect(rows).toHaveClass("grid-cols-1");
    const items = within(rows).getAllByRole("listitem");
    expect(items.map((item) => item.querySelector("[data-row-text]")?.textContent)).toEqual([
      "SunSnow-4 to 0°C0% rain",
      "MonSunny-2 to 3°C",
      "Tue1 to 4°C",
    ]);
    const strip = within(items[2] as HTMLElement).getByRole("img", {
      name: "Works 09:00 to 17:00; now 14:20, at work",
    });
    expect(strip.parentElement).toBe(items[2]);
    expect(strip).toHaveClass("w-full");
    await expectAccessible(card.parentElement as HTMLElement);
  });

  it("keeps the side-by-side layout for data without a row layout", async () => {
    const { row_layout: _, ...older } = merged.widget;
    mockApi({ ...answers, "/api/system/ui/widgets": [{ ...merged, widget: older }] });
    renderAt("/");
    const card = (await screen.findByText("-3°C")).closest("li") as HTMLElement;
    expect(card.querySelector("[data-graphic-rows]")).toHaveAttribute("data-graphic-rows", "columns");
    expect(card.querySelector("[data-row-text]")).toBeNull();
  });

  it("puts the rows into the one Ask text and draws nothing extra without rows", () => {
    expect(widgetText(merged.widget)).toBe(
      "Weather today: -3°C (Woodtown; Partly cloudy · feels like -7°C, wear a scarf). " +
        "Sun: Snow -4 to 0°C (0% rain); Mon: Sunny -2 to 3°C; Tue: 1 to 4°C [Works 09:00 to 17:00; now 14:20, at work]",
    );
    expect(
      widgetText({ kind: "graphic", label: "Commute", value: "12 min", tone: "neutral", row_layout: "columns" }),
    ).toBe("Commute: 12 min");
  });

  const shares = {
    summary: "Share of CPU time: github 70%, 2 others 30%",
    segments: [
      { label: "github", share: 0.7, detail: "heinzel-github" },
      { label: "2 others", share: 0.3, detail: null },
    ],
  };

  it("draws a share bar under the value and puts its summary into the Ask text", async () => {
    const widget = { ...merged.widget, rows: [], shares };
    mockApi({ ...answers, "/api/system/ui/widgets": [{ ...merged, widget }] });
    renderAt("/");
    const card = (await screen.findByText("-3°C")).closest("li") as HTMLElement;
    const bar = within(card).getByRole("img", { name: shares.summary });
    expect(bar.querySelectorAll("[data-share-segment]")).toHaveLength(2);
    expect(within(card).getByText("heinzel-github")).toBeInTheDocument();
    expect(widgetText(widget)).toContain(`. ${shares.summary}`);
    await expectAccessible(card.parentElement as HTMLElement);
  });
});

describe("Chart widget", () => {
  const chart: ChartData = {
    kind: "chart",
    title: "Temperature today",
    summary: "Warms from 10 to 14 degrees by 16:00; rain likely at noon.",
    unit: "°C",
    tone: "neutral",
    series: [
      { at: "2026-11-07T12:00", value: 10 },
      { at: "2026-11-07T14:00", value: 12 },
      { at: "2026-11-07T16:00", value: 14 },
    ],
    bars: [0.9, 0.2, 0],
    bars_label: "Rain chance",
    range: { low: 9, high: 15 },
    now: "2026-11-07T14:00",
  };

  it("draws an image named by the title and described by the summary, with axes, bars and a now marker", async () => {
    mockApi({
      ...answers,
      "/api/system/ui/widgets": [{ ...entry, id: "acme:temp", slots: { today: true }, refresh: 300, widget: chart }],
    });
    renderAt("/");
    const img = await screen.findByRole("img", { name: "Temperature today" });
    expect(img).toHaveAccessibleDescription(chart.summary);
    expect(screen.getAllByRole("row")).toHaveLength(chart.series.length + 1); // a header row and one row per point
    expect(img.querySelectorAll("polyline")).toHaveLength(1);
    expect(img.querySelectorAll("rect")).toHaveLength(4);
    expect(img.querySelector("line[stroke-dasharray]")).toBeInTheDocument();
    expect(screen.getAllByText("12:00").length).toBeGreaterThan(0); // an axis label and the table row
    expect(img.querySelectorAll("text")).toHaveLength(0); // labels are HTML, so they follow the text size
    // bars keep 3:1 against the card and are not outlined in the line colour
    expect(img.querySelector("rect.opacity-70.stroke-none")).toBeInTheDocument();
    expect(img.querySelector("rect.opacity-10.stroke-none")).toBeInTheDocument();
    expect(img.querySelectorAll("g.stroke-muted-foreground line")).toHaveLength(2); // a visible range band
    expect(screen.getByText("9 to 15 °C · Rain chance")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Time" })).toBeInTheDocument();
    expect((img.closest("li") as HTMLElement).dataset.size).toBe("medium");
    await expectAccessible((img.closest("li") as HTMLElement).parentElement as HTMLElement);
  });

  it("draws a two-point series with each label once", async () => {
    const two: ChartData = { ...chart, series: chart.series.slice(0, 2), bars: [0.9, 0.2], now: "2026-11-07T12:00" };
    mockApi({
      ...answers,
      "/api/system/ui/widgets": [{ ...entry, id: "acme:two", slots: { today: true }, refresh: 300, widget: two }],
    });
    renderAt("/");
    const img = await screen.findByRole("img", { name: "Temperature today" });
    const labels = (img.parentElement as HTMLElement).querySelectorAll("div[aria-hidden] span");
    expect([...labels].map((label) => label.textContent)).toEqual(["12:00", "14:00"]);
  });

  it("keeps its title clear of the corner's Open and Hide (the weather forecast card, bead mkzdb)", async () => {
    mockApi({
      ...answers,
      "/api/system/ui/widgets": [
        {
          ...entry,
          id: "acme:temp",
          slots: { today: true },
          refresh: 300,
          widget: chart,
          detail: { kind: "navigate", path: "/plugins/acme/forecast" },
        },
      ],
    });
    renderAt("/");
    const card = (await screen.findByRole("img", { name: "Temperature today" })).closest("li") as HTMLElement;
    expect(within(card).getByRole("button", { name: "Open Temperature today" })).toBeInTheDocument();
    expect(within(card).getByRole("heading", { name: "Temperature today" })).toHaveAttribute("data-widget-head");
  });

  it("reads as its title and summary when asked about", () => {
    expect(widgetText(chart)).toBe(`Temperature today: ${chart.summary}`);
  });

  it("labels a plain-label axis as given", () => {
    expect(axisLabel("Mon")).toBe("Mon");
    expect(axisLabel("2026-11-07T09:30:00+01:00")).toBe("09:30");
  });
});

describe("Contribution toggles", () => {
  it("shows a switch per slot on the module's settings page, and a click writes the choice", async () => {
    const list = [
      {
        id: "org:meeting",
        module: "org",
        kind: "status",
        title: "Meeting",
        slots: { footer: true, sidebar: false },
        defaults: { footer: true, sidebar: false },
      },
    ];
    const { calls } = mockApi({ ...answers, "/api/system/ui/list": list, "/api/system/ui/show": list });
    const user = userEvent.setup();
    renderAt("/doctor?settings=org");
    const sidebar = await screen.findByRole("switch", { name: "Show in sidebar: Meeting" });
    expect(sidebar).toHaveAttribute("aria-checked", "false");
    expect(screen.getByRole("switch", { name: "Show in footer: Meeting" })).toHaveAttribute("aria-checked", "true");
    await user.click(sidebar);
    await waitFor(() => {
      const show = calls.find((call) => new URL(call.url).pathname === "/api/system/ui/show");
      expect(show?.method).toBe("POST");
      expect(new URL(show?.url ?? "http://x").searchParams.get("item")).toBe("org:meeting");
      expect(new URL(show?.url ?? "http://x").searchParams.get("slot")).toBe("sidebar");
    });
  });
});

describe("Contribution data", () => {
  it("maps every icon and renders live values", () => {
    expect(Object.keys(ICONS)).toHaveLength(42);
    expect(ICONS["cloud-sun"]).toBeDefined();
    const now = new Date("2026-10-26T10:00:00Z");
    expect(liveText({ kind: "until", at: "2026-10-26T10:12:00Z" }, now)).toBe("in 12 min");
    expect(liveText({ kind: "until", at: "2026-10-26T09:59:59Z" }, now)).toBe("now");
    expect(liveText({ kind: "clock", zone: "UTC" }, now)).toBe("10:00:00");
    expect(liveText({ kind: "clock", zone: "America/New_York" }, new Date("2026-10-26T20:45:00Z"))).toBe("16:45:00");
    expect(liveText({ kind: "time", at: "2026-10-26T20:45:00Z" }, now)).toMatch(/^\d{2}:\d{2}$/);
    expect(
      widgetText({
        kind: "list",
        title: "Reviews",
        items: [
          { text: "a", tone: "neutral" },
          { text: "b", tone: "ok" },
        ],
      }),
    ).toBe("Reviews: a; b");
    expect(widgetText({ kind: "progress", label: "Release", done: 2, total: 5, tone: "neutral" })).toBe(
      "Release: 2 of 5",
    );
  });
});

it("exposes generic meter labels and readings without provider-specific details", async () => {
  mockApi({
    ...answers,
    "/api/system/ui/status": [
      {
        ...entry,
        id: "arbitrary:capacity",
        slots: { footer: true },
        item: {
          text: "Capacity",
          tone: "ok",
          meters: [
            { label: "Queue", value: 25, tone: "ok" },
            { label: "Workers", value: null, tone: "neutral" },
          ],
        },
      },
    ],
  });
  renderAt("/doctor");
  expect(await screen.findByRole("button", { name: /Capacity; Queue: 25%; Workers: unavailable/ })).toBeInTheDocument();
});
