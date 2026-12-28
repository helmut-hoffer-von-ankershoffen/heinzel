import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { queryClient } from "@/app/providers";
import { releaseTime } from "@/lib/releaseTime";
import { zoneDateTime } from "@/lib/zoneTime";
import { shell } from "@/test/fixtures";
import { expectPane } from "@/test/pane";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { CALENDAR_WRITE_ACTIONS, calendarActions } from "./CalendarSummary";

const answers = {
  ...shell,
  "/api/system/info": { version: "0.4.0", modules: [{ qualname: "clock" }] },
  "/api/clock": [
    { zone: "Europe/Berlin", time: "Fri 17:04", hours: [9, 18], working: true },
    { zone: "America/New_York", time: "Fri 11:04", hours: [9, 18], working: true },
  ],
};

describe("Mounted footer measurements", () => {
  afterEach(() => vi.restoreAllMocks());
  it("places the last contributed status after native controls and overflow in DOM and keyboard order", async () => {
    mockApi({
      ...answers,
      "/api/system/ui/status": [
        {
          id: "external:first",
          module: "external",
          plugin: "example-provider",
          order: 10,
          refresh: 60,
          problem: null,
          slots: { footer: true },
          item: {
            text: "First generic status",
            tone: "neutral",
            icon: "bot",
            detail: [{ text: "First", tone: "neutral" }],
          },
        },
        {
          id: "external:last",
          module: "external",
          plugin: "example-provider",
          order: 900,
          refresh: 60,
          problem: null,
          slots: { footer: true },
          item: {
            text: "Last generic status",
            tone: "neutral",
            icon: "clock",
            detail: [{ text: "Last", tone: "neutral" }],
          },
        },
      ],
      "/api/heinzel/sessions": { sessions: [] },
    });
    renderAt("/doctor");
    const footer = await screen.findByRole("contentinfo");
    const last = await within(footer).findByRole("button", { name: "Last generic status, off" });
    const buttons = within(footer).getAllByRole("button");
    expect(buttons.at(-1)).toBe(last);
    expect(buttons.indexOf(last)).toBeGreaterThan(
      buttons.indexOf(within(footer).getByRole("button", { name: /System health/ })),
    );
  });
  it("shows generic meter details without repeating their summary above the pane bullets", async () => {
    mockApi({
      ...answers,
      "/api/system/ui/status": [
        {
          id: "external:resources",
          module: "external",
          plugin: "example-provider",
          order: 10,
          refresh: 60,
          problem: null,
          slots: { footer: true },
          item: {
            text: "Computer resources (CPU 12%, Memory 35%, Load scaled 8%)",
            tone: "neutral",
            meters: [
              { label: "CPU", value: 12, tone: "ok" },
              { label: "Memory", value: 35, tone: "ok" },
              { label: "Load scaled", value: 8, tone: "ok" },
            ],
            detail: [
              { text: "CPU: 12%", tone: "ok" },
              { text: "Memory: 35%", tone: "ok" },
              { text: "Load scaled: 8%", tone: "ok" },
            ],
          },
        },
      ],
    });
    const user = userEvent.setup();
    renderAt("/doctor");
    const footer = await screen.findByRole("contentinfo");
    const trigger = await within(footer).findByRole("button", {
      name: "Computer resources (CPU 12%, Memory 35%, Load scaled 8%); CPU: 12%; Memory: 35%; Load scaled: 8%, off",
    });
    await user.click(trigger);
    const pane = await screen.findByRole("region", {
      name: "Computer resources (CPU 12%, Memory 35%, Load scaled 8%)",
    });
    expect(
      within(pane).queryByText("Computer resources (CPU 12%, Memory 35%, Load scaled 8%)", { selector: "p" }),
    ).not.toBeInTheDocument();
    expect(within(pane).getByText("CPU: 12%")).toBeInTheDocument();
    expect(within(pane).getByText("Memory: 35%")).toBeInTheDocument();
    expect(within(pane).getByText("Load scaled: 8%")).toBeInTheDocument();
    await expectPane(pane);
  });
  it("keeps the mounted durable Heinzel control visible alongside resources and health at 375px", async () => {
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
      const id = this.getAttribute("data-footer-content");
      const widths: Record<string, number> = {
        "@version": 56,
        "@resources": 120,
        "@heinzels": 24,
        "@health": 24,
        "@clock": 80,
        "@meeting": 24,
        "@more": 24,
      };
      const width = this.tagName === "FOOTER" ? 375 : id ? (widths[id] ?? 24) : 0;
      return new DOMRect(0, 0, width, 24);
    });
    mockApi({
      ...answers,
      "/api/system/ui/status": [
        {
          id: "system:daemon",
          module: "system",
          plugin: null,
          order: 1,
          refresh: 60,
          problem: null,
          slots: { footer: true },
          item: { text: "Background service running", tone: "ok", icon: "bot" },
        },
      ],
      "/api/heinzel/sessions": { sessions: [] },
    });
    renderAt("/doctor");
    const footer = await screen.findByRole("contentinfo");
    expect(await within(footer).findByRole("button", { name: "Background service running, OK" })).toBeInTheDocument();
    expect(within(footer).getByRole("button", { name: /System health/ })).toBeInTheDocument();
    expect(within(footer).getByRole("button", { name: "0 Heinzelmännchen, off" })).toBeInTheDocument();
    expect(footer.textContent).not.toContain("🐻");
    expect(footer.querySelector('[data-footer-part="@version"]')).toBe(footer.firstElementChild);
  });
  it("shows only icons in a wide bar", async () => {
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
      const width = this.tagName === "FOOTER" ? 1600 : this.hasAttribute("data-footer-content") ? 32 : 0;
      return new DOMRect(0, 0, width, 32);
    });
    mockApi({ ...answers, "/api/heinzel/sessions": { sessions: [] } });
    renderAt("/doctor");
    const footer = await screen.findByRole("contentinfo");
    await within(footer).findByRole("button", { name: /System health/ });
    await within(footer).findByRole("button", { name: "0 Heinzelmännchen, off" });
    // Whatever letters stand in a button with an icon are for a screen reader.
    const icons = within(footer)
      .getAllByRole("button")
      .filter((button) => button.querySelector("svg"));
    expect(icons.length).toBeGreaterThan(1);
    for (const button of icons) {
      const seen = button.cloneNode(true) as HTMLElement;
      for (const unseen of seen.querySelectorAll("svg, .sr-only")) unseen.remove();
      expect(seen.textContent).not.toMatch(/\p{L}/u);
    }
  });
});

describe("Footer items are icons with a state and a pane", () => {
  const entry = { module: "system", plugin: null, order: 1, refresh: 60, problem: null };
  const item = (id: string, tone: "ok" | "warn" | "bad" | "neutral") => ({
    ...entry,
    id,
    slots: { footer: true },
    item: {
      text: `Thing ${tone}`,
      tone,
      icon: "bot",
      detail: [{ text: "Jobs: 3", tone: "neutral" }],
      actions: [{ label: "Logs", icon: "file-text", effect: { kind: "command", command: "hz system daemon logs" } }],
    },
  });
  const states = {
    ...answers,
    "/api/system/ui/status": [
      item("a:ok", "ok"),
      item("a:warn", "warn"),
      item("a:bad", "bad"),
      item("a:off", "neutral"),
    ],
    "/api/org/agenda": { current: null, next: null, problem: "no calendar", fix: null },
    "/api/org/meeting": null,
    "/api/system/changelog/released": {
      version: "0.4.0",
      published_at: "2026-10-25T07:41:00Z",
      day: "2026-10-25",
      source: "github",
    },
    "/api/system/changelog/news": [
      {
        version: "0.4.0",
        day: "2026-10-24",
        sentences: ["Something new"],
        changes: [
          {
            kind: "Bug fixes",
            place: "chat",
            title: "Replies that were lost",
            number: 1596,
            url: "https://github.com/o/r/pull/1596",
          },
        ],
      },
      { version: "0.3.0", day: "2026-10-20", sentences: ["Something older"], changes: [] },
    ],
  };
  const widthBefore = window.innerWidth;
  afterEach(() => {
    window.innerWidth = widthBefore;
    vi.useRealTimers();
  });

  // The calendar lists events of the current day, and these meetings sit up to 15 minutes ahead: pin the
  // clock (the date only, so waits stay real) to local noon, or the test fails when it runs near midnight.
  function noon(): number {
    const at = new Date();
    at.setHours(12, 0, 0, 0);
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(at);
    return at.getTime();
  }

  it("gives each state its own colour and accessible state, and passes axe", async () => {
    mockApi(states);
    window.innerWidth = 1280;
    const { container } = renderAt("/doctor");
    const bar = (await screen.findByRole("contentinfo")) as HTMLElement;
    expect(within(bar).queryByText("Durable agents accelerating product teams")).not.toBeInTheDocument();
    expect(within(bar).queryByText("built with AI in Berlin")).not.toBeInTheDocument();
    for (const [tone, word, colour] of [
      ["ok", "OK", "text-ok"],
      ["warn", "warning", "text-warn"],
      ["bad", "error", "text-bad"],
      ["off", "off", "text-muted-foreground"],
    ] as const) {
      const button = await within(bar).findByRole("button", {
        name: `Thing ${tone === "off" ? "neutral" : tone}, ${word}`,
      });
      expect(button).toHaveClass(colour);
      expect(button.parentElement).toHaveAttribute("data-state", tone);
      expect(button.querySelectorAll("svg")).toHaveLength(1); // no secondary state glyph beside the footer icon
    }
    expect(bar.textContent).not.toContain("_"); // no literal underscore badges beside footer icons
    await expectAccessible(container);
  });

  it("offers the safe terminal install action only while the daemon is not installed", async () => {
    const notInstalled = {
      ...answers,
      "/api/system/ui/status": [
        {
          id: "system:daemon",
          module: "system",
          plugin: null,
          order: 700,
          refresh: 60,
          problem: null,
          slots: { footer: true },
          item: {
            text: "Background service not installed",
            tone: "neutral",
            icon: "bot",
            actions: [
              { label: "Install", icon: "play", effect: { kind: "command", command: "hz system daemon install" } },
            ],
          },
        },
      ],
    };
    mockApi(notInstalled);
    const user = userEvent.setup();
    const notInstalledView = renderAt("/doctor");
    const footer = await screen.findByRole("contentinfo");
    const daemon = await within(footer).findByRole("button", { name: "Background service not installed, off" });
    await user.click(daemon);
    expect(await screen.findByRole("button", { name: "Install" })).toBeInTheDocument();
    notInstalledView.unmount();

    const installed = {
      ...notInstalled,
      "/api/system/ui/status": [
        {
          ...notInstalled["/api/system/ui/status"][0],
          item: { text: "Background service running", tone: "ok", icon: "bot", actions: [] },
        },
      ],
    };
    mockApi(installed);
    renderAt("/doctor");
    const installedDaemon = await within(await screen.findByRole("contentinfo")).findByRole("button", {
      name: "Background service running, OK",
    });
    await user.click(installedDaemon);
    expect(screen.queryByRole("button", { name: "Install" })).not.toBeInTheDocument();
  });

  it("opens the pane on hover and focus, closes it on Escape and on blur, and pins it on click, by keyboard too", async () => {
    mockApi(states);
    window.innerWidth = 1280;
    const user = userEvent.setup();
    const { container } = renderAt("/doctor");
    const bar = (await screen.findByRole("contentinfo")) as HTMLElement;
    const button = await within(bar).findByRole("button", { name: "Thing ok, OK" });
    expect(screen.queryByRole("region", { name: "Thing ok" })).not.toBeInTheDocument();
    fireEvent.pointerMove(button.parentElement as HTMLElement, { pointerType: "mouse" });
    const pane = await screen.findByRole("region", { name: "Thing ok" });
    expect(within(pane).getByText("Jobs: 3")).toBeInTheDocument();
    expect(within(pane).getByRole("button", { name: "Logs" })).toBeInTheDocument();
    expect(pane.querySelector("section > p svg")).toBeNull(); // the trigger color and accessible state already convey status
    await expectAccessible(container);
    fireEvent.mouseLeave(button.parentElement as HTMLElement);
    // The pane closes on a 200 ms timer. Wait 250 ms inside act, so the close that timer renders is committed before
    // the check: on a loaded runner both timers are overdue together and the bare check ran before React rendered.
    await act(() => new Promise((resolve) => setTimeout(resolve, 250)));
    expect(screen.queryByRole("region", { name: "Thing ok" })).not.toBeInTheDocument();
    button.focus(); // keyboard: tabbing onto the button is the same focus
    expect(await screen.findByRole("region", { name: "Thing ok" })).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("region", { name: "Thing ok" })).not.toBeInTheDocument();
    await user.click(button);
    expect(button).toHaveAttribute("aria-expanded", "true");
    await user.unhover(button);
    await user.click(document.body);
    await act(() => new Promise((resolve) => setTimeout(resolve, 250)));
    expect(screen.queryByRole("region", { name: "Thing ok" })).not.toBeInTheDocument();
  });

  it("opens the calendar panel and explains an unavailable connection", async () => {
    mockApi({
      ...states,
      "/api/org/calendar": {
        since: "2026-11-02T00:00:00Z",
        until: "2026-11-09T00:00:00Z",
        events: [],
        problem: "No calendar connected.",
        fix: "hz setup",
      },
      "/api/org/calendar-reminders-status": { enabled: true, service: "not installed" },
    });
    const user = userEvent.setup();
    renderAt("/doctor");
    const bar = await screen.findByRole("contentinfo");
    const calendar = await within(bar).findByRole("button", { name: /^Calendar: .*, error$/ });
    expect(calendar.closest("[data-state]")).toHaveAttribute("data-state", "bad");
    expect(calendar.querySelector("[data-glyph=unknown]")).not.toBeNull();
    await user.click(calendar);
    const summary = await screen.findByRole("region", { name: "Calendar summary" });
    await expectPane(summary);
    await user.click(
      within(within(summary).getByRole("group", { name: "Actions" })).getByRole("button", { name: "Open calendar" }),
    );
    const panel = await screen.findByRole("region", { name: "Calendar" });
    expect(screen.queryByRole("region", { name: "Calendar summary" })).not.toBeInTheDocument();
    expect(await within(panel).findByText("No calendar connected.")).toBeInTheDocument();
    // The panel is on screen: the footer item floats no pane over it (and over its bottom bar).
    await user.hover(calendar);
    await user.click(calendar);
    expect(screen.queryByRole("region", { name: "Calendar summary" })).not.toBeInTheDocument();
    // Without a calendar there is nothing to be reminded of: that sentence stands alone.
    expect(within(panel).queryByText(/reminders/)).not.toBeInTheDocument();
    await user.click(within(panel).getByRole("button", { name: "Connect a calendar…" }));
    expect(await screen.findByRole("dialog", { name: "Settings" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Calendar write permissions" })).not.toBeInTheDocument();
    await user.click(
      within(screen.getByRole("dialog", { name: "Settings" })).getByRole("button", { name: "Close settings" }),
    );
    expect(screen.queryByRole("dialog", { name: "Settings" })).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Calendar" })).not.toBeInTheDocument();
  });

  it("shows current and next meeting together and opens the week", async () => {
    const now = noon();
    const current = {
      title: "Standup",
      start: new Date(now - 60_000).toISOString(),
      end: new Date(now + 300_000).toISOString(),
    };
    const next = {
      title: "Review",
      start: new Date(now + 600_000).toISOString(),
      end: new Date(now + 900_000).toISOString(),
    };
    mockApi({
      ...states,
      "/api/org/agenda": { current, next, problem: null },
      "/api/org/meetings": {
        v: 1,
        now: new Date(now).toISOString(),
        timezone: null,
        first: { kind: "now", event: { ...current, id: "1", all_day: false }, late: false, guests: {}, can: [] },
        // biome-ignore lint/suspicious/noThenProperty: `then` is the answer's own field
        then: { kind: "then", event: { ...next, id: "2", all_day: false }, guests: {}, can: [] },
        web_label: "Google Calendar",
        web_today: "https://calendar.example.com/day",
      },
      "/api/org/calendar": {
        since: new Date(now).toISOString(),
        until: new Date(now + 604800000).toISOString(),
        events: [{ ...next, id: "2", all_day: false }],
        problem: null,
        fix: null,
      },
    });
    const user = userEvent.setup();
    const { router } = renderAt("/doctor");
    const footer = await screen.findByRole("contentinfo");
    const calendar = await within(footer).findByRole("button", { name: /^Calendar: In Standup, \d+ min left.*, off$/ });
    expect(calendar).not.toHaveTextContent(/Standup|Review/);
    expect(calendar.querySelector('[data-glyph="meeting"] [data-label]')).toHaveTextContent(/^[1-9]$/);
    await user.hover(calendar);
    const summary = await screen.findByRole("region", { name: "Calendar summary" });
    expect(await within(summary).findByRole("heading", { name: "Standup" })).toBeInTheDocument();
    expect(within(summary).getByRole("region", { name: /^Now · / })).toBeInTheDocument();
    expect(within(summary).getByRole("region", { name: /^Then · / })).toHaveTextContent("Review");
    // Read-only, and no calendar write action exists: no write buttons and no permission link (rx0d).
    for (const name of [/^Decline/, /^Extend/, /^Tell the next meeting/])
      expect(within(summary).queryByRole("button", { name })).not.toBeInTheDocument();
    expect(within(summary).queryByRole("link", { name: "Calendar permissions" })).not.toBeInTheDocument();
    await user.click(within(summary).getByRole("button", { name: "Open calendar" }));
    const panel = await screen.findByRole("region", { name: "Calendar" });
    expect((await within(panel).findAllByRole("button", { name: /Review/ })).length).toBeGreaterThan(0);
    await act(async () => {
      await router.navigate("/doctor?settings=connectors");
    });
    await screen.findByRole("dialog", { name: "Settings" });
    await act(async () => {
      await router.navigate(-1);
    });
    expect(screen.queryByRole("dialog", { name: "Settings" })).not.toBeInTheDocument();
    expect(await screen.findByRole("region", { name: "Calendar" })).toBeVisible();
    // The pane that opened the panel closes, so its bottom row never covers the panel's own.
    expect(screen.queryByRole("region", { name: "Calendar summary" })).not.toBeInTheDocument();
  });

  it("draws no permission link for a read-only calendar while no write action exists", async () => {
    const now = noon();
    const current = {
      title: "Standup",
      start: new Date(now - 60_000).toISOString(),
      end: new Date(now + 300_000).toISOString(),
    };
    mockApi({ ...states, "/api/org/agenda": { current, next: null, problem: null, writable: false } });
    const user = userEvent.setup();
    renderAt("/doctor");
    const footer = await screen.findByRole("contentinfo");
    await user.hover(await within(footer).findByRole("button", { name: /^Calendar: In Standup/ }));
    const summary = await screen.findByRole("region", { name: "Calendar summary" });
    expect(within(summary).queryByRole("link", { name: "Calendar permissions" })).not.toBeInTheDocument();
    expect(
      within(summary)
        .getAllByRole("button")
        .map((button) => button.textContent),
    ).toContain("Open calendar");
  });

  it("draws no dead Decline, Extend or running-late button once the calendar is writable", async () => {
    const now = noon();
    const current = {
      title: "Standup",
      start: new Date(now - 60_000).toISOString(),
      end: new Date(now + 300_000).toISOString(),
    };
    mockApi({
      ...states,
      "/api/org/agenda": { current, next: null, problem: null, writable: true },
    });
    const user = userEvent.setup();
    renderAt("/doctor");
    const footer = await screen.findByRole("contentinfo");
    await user.hover(await within(footer).findByRole("button", { name: /^Calendar: In Standup/ }));
    const summary = await screen.findByRole("region", { name: "Calendar summary" });
    // No calendar write operation exists, so no button may promise one.
    for (const name of [/^Decline/, /^Extend/, /^Tell the next meeting/])
      expect(within(summary).queryByRole("button", { name })).not.toBeInTheDocument();
    expect(within(summary).queryByRole("link", { name: "Calendar permissions" })).not.toBeInTheDocument();
    expect(within(summary).getByRole("button", { name: "Open calendar" })).toBeEnabled();
  });

  it("only renders safe conference links in the calendar", async () => {
    const now = noon();
    const base = {
      start: new Date(now - 60_000).toISOString(),
      end: new Date(now + 300_000).toISOString(),
      all_day: false,
    };
    mockApi({
      ...states,
      "/api/org/calendar": {
        since: new Date(now).toISOString(),
        until: new Date(now + 604800000).toISOString(),
        problem: null,
        fix: null,
        events: [
          { ...base, id: "1", title: "Safe", conference_url: "https://meet.example/test" },
          { ...base, id: "2", title: "HTTP", conference_url: "http://meet.example/test" },
          { ...base, id: "3", title: "Missing" },
          { ...base, id: "4", title: "Script", conference_url: "javascript:alert(1)" },
          { ...base, id: "5", title: "Credentials", conference_url: "https://user:pass@meet.example/test" },
          { ...base, id: "6", title: "Backslash", conference_url: "https://meet.example\\evil.test" },
        ],
      },
    });
    const user = userEvent.setup();
    renderAt("/doctor");
    await user.click(
      await within(await screen.findByRole("contentinfo")).findByRole("button", {
        name: /^Calendar: .*, error$/,
      }),
    );
    const summary = await screen.findByRole("region", { name: "Calendar summary" });
    await user.click(within(summary).getByRole("button", { name: "Open calendar" }));
    const panel = await screen.findByRole("region", { name: "Calendar" });
    const links = await within(panel).findAllByRole("link", { name: "Join meeting" });
    expect(links).toHaveLength(2);
    expect(links[0]).toHaveAttribute("href", "https://meet.example/test");
    expect(links[1]).toHaveAttribute("href", "http://meet.example/test");
    for (const link of links) {
      expect(link).toHaveAttribute("target", "_blank");
      expect((link.getAttribute("rel") ?? "").split(" ").sort()).toEqual(["noopener", "noreferrer"]);
    }
  });

  it("shows the changelog, this version first, and both of its buttons say what they do", async () => {
    const { calls } = mockApi(states);
    window.innerWidth = 1280;
    const user = userEvent.setup();
    renderAt("/doctor");
    const bar = (await screen.findByRole("contentinfo")) as HTMLElement;
    const version = await within(bar).findByRole("button", { name: "v0.4.0" });
    const asked = () => calls.map((call) => new URL(call.url).pathname);
    expect(asked()).not.toContain("/api/system/changelog/news"); // nothing is read before it opens
    await user.click(version);
    const pane = await screen.findByRole("region", { name: "v0.4.0" });
    const about = within(pane).getByRole("region", { name: "About Heinzelmännchen" });
    expect(within(about).getByRole("img", { name: "Heinzelmännchen" })).toBeInTheDocument();
    expect(within(about).getByTestId("heinzel-swarm")).toBeInTheDocument();
    const tagline = within(about).getByText("Durable agents accelerating product teams,");
    expect(tagline.parentElement).toHaveClass("text-[10px]");
    expect(within(about).getByText("like the little elves from Cologne.")).toBeInTheDocument();
    expect(within(about).queryByText("built with AI in Berlin")).not.toBeInTheDocument();
    expect(await within(pane).findByText("Something new")).toBeInTheDocument();
    // Its own changes and the versions before it, in one part that scrolls and that the keyboard reaches.
    const list = within(pane).getByRole("region", { name: "What's new" });
    expect(list).toHaveAttribute("tabindex", "0");
    expect(list).toHaveClass("overflow-y-auto");
    expect(within(list).getAllByRole("heading", { level: 3 })[0]).toHaveTextContent(/^0\.4\.0/);
    expect(within(list).getByText("Replies that were lost", { exact: false })).toHaveTextContent(
      "chat: Replies that were lost #1596",
    );
    expect(within(list).getByRole("link", { name: "Pull request #1596" })).toHaveAttribute(
      "href",
      "https://github.com/o/r/pull/1596",
    );
    expect(within(list).getByText("Something older")).toBeVisible();
    expect(within(list).queryByText("Small repairs, nothing you need to know.")).not.toBeInTheDocument();
    const actions = within(within(pane).getByRole("group", { name: "Actions" }));
    expect(actions.getByRole("button", { name: "About Heinzelmännchen" })).toHaveTextContent("About Heinzelmännchen");
    const release = actions.getByRole("link", { name: "GitHub release" });
    expect(release).toHaveTextContent("GitHub release");
    expect(release).toHaveAttribute(
      "href",
      "https://github.com/helmut-hoffer-von-ankershoffen/heinzel/releases/tag/v0.4.0",
    );
    // The full list has hundreds of thousands of characters: the pane never asks for it.
    expect(asked()).not.toContain("/api/system/changelog");
  });

  it("shows the backend version, and the desktop app's only inside the desktop app", async () => {
    mockApi(states);
    window.innerWidth = 1280;
    const user = userEvent.setup();
    const { unmount } = renderAt("/doctor");
    await user.click(
      await within((await screen.findByRole("contentinfo")) as HTMLElement).findByRole("button", { name: "v0.4.0" }),
    );
    const pane = await screen.findByRole("region", { name: "v0.4.0" });
    expect(within(pane).getByText("Workspace v0.4.0")).toBeInTheDocument();
    expect(within(pane).queryByText(/Desktop app/)).not.toBeInTheDocument();
    const release = states["/api/system/changelog/released"];
    const released = releaseTime(release.published_at, release.day);
    expect(await within(pane).findByText(`Released ${released}`)).toBeInTheDocument();
    unmount();
    Object.defineProperty(window, "heinzelDesktop", {
      value: { about: async () => ({ version: "0.9.38", path: "/Applications/H.app" }) },
      configurable: true,
    });
    try {
      renderAt("/doctor");
      await user.click(
        await within((await screen.findByRole("contentinfo")) as HTMLElement).findByRole("button", { name: "v0.4.0" }),
      );
      expect(await screen.findByText("Desktop app v0.9.38")).toBeInTheDocument();
    } finally {
      Reflect.deleteProperty(window, "heinzelDesktop");
    }
  });

  it("shows the native app's version, build and first-seen time apart from the backend's install time", async () => {
    mockApi(states);
    window.innerWidth = 1280;
    const user = userEvent.setup();
    const open = async () => {
      await user.click(
        await within((await screen.findByRole("contentinfo")) as HTMLElement).findByRole("button", { name: "v0.4.0" }),
      );
      return screen.findByRole("region", { name: "v0.4.0" });
    };
    const first = renderAt("/doctor");
    let pane = await open();
    expect(within(pane).getByText("Workspace installed unknown")).toBeInTheDocument();
    expect(within(pane).queryByText(/^App v/)).not.toBeInTheDocument();
    first.unmount();
    const seen = "2026-11-27T08:15:00Z";
    mockApi({ ...states, "/api/system/info": { ...states["/api/system/info"], installed: "2026-11-20T10:00:00Z" } });
    Object.defineProperty(window, "heinzelDesktop", {
      value: { clientFlavor: "native", appBuild: { version: "0.1.0", build: "7", observedSince: seen } },
      configurable: true,
    });
    try {
      const second = renderAt("/doctor");
      pane = await open();
      expect(within(pane).getByText("App v0.1.0 (build 7)")).toBeInTheDocument();
      expect(within(pane).getByText(`App build first seen ${zoneDateTime(new Date(seen))}`)).toBeInTheDocument();
      expect(
        await within(pane).findByText(`Workspace installed ${zoneDateTime(new Date("2026-11-20T10:00:00Z"))}`),
      ).toBeInTheDocument();
      second.unmount();
      Object.defineProperty(window, "heinzelDesktop", {
        value: { clientFlavor: "native", appBuild: { version: "0.1.0", build: "7", observedSince: null } },
        configurable: true,
      });
      renderAt("/doctor");
      pane = await open();
      expect(within(pane).getByText("App build first seen unknown")).toBeInTheDocument();
    } finally {
      Reflect.deleteProperty(window, "heinzelDesktop");
    }
  });

  it.each([null, "2026-10-24T06:10:00Z"])("labels the fallback as a changelog date (%s)", async (published_at) => {
    mockApi({
      ...states,
      "/api/system/changelog/released": { version: "0.4.0", published_at, day: "2026-10-24", source: "changelog" },
    });
    window.innerWidth = 1280;
    renderAt("/doctor");
    await userEvent
      .setup()
      .click(await within(await screen.findByRole("contentinfo")).findByRole("button", { name: "v0.4.0" }));
    const pane = await screen.findByRole("region", { name: "v0.4.0" });
    expect(await within(pane).findByText("Changelog dated 24 Oct 2026")).toBeInTheDocument();
    expect(within(pane).queryByText(/^Released /)).not.toBeInTheDocument();
  });

  it("fetches release metadata for the shown version and hides a mismatched response", async () => {
    const current = states["/api/system/changelog/released"];
    const previous = { ...current, version: "0.3.9", published_at: "2026-10-20T07:41:00Z", day: "2026-10-20" };
    const client = queryClient();
    client.setQueryData(["system", "changelog", "released", previous.version], previous);
    mockApi(states);
    window.innerWidth = 1280;
    renderAt("/doctor", client);
    await userEvent
      .setup()
      .click(await within(await screen.findByRole("contentinfo")).findByRole("button", { name: "v0.4.0" }));
    const pane = await screen.findByRole("region", { name: "v0.4.0" });
    const when = releaseTime(current.published_at, current.day);
    expect(await within(pane).findByText(`Released ${when}`)).toBeInTheDocument();

    mockApi({ ...states, "/api/system/changelog/released": previous });
    await act(async () => {
      await client.refetchQueries({ queryKey: ["system", "changelog", "released", current.version], exact: true });
    });
    await waitFor(() => expect(within(pane).queryByText(/^Released /)).not.toBeInTheDocument());
  });
});

describe("calendarActions", () => {
  const draw = (writable: boolean | null | undefined, writeActions: readonly string[]) =>
    render(
      <MemoryRouter>
        {calendarActions({ active: null, upcoming: null, onOpen: () => {}, full: true, writable, writeActions })}
      </MemoryRouter>,
    );

  it("asks for calendar permissions only when a write action exists and the calendar is read-only", () => {
    draw(false, ["decline"]);
    expect(screen.getByRole("link", { name: "Calendar permissions" })).toBeInTheDocument();
  });

  it("asks nothing while the build has no calendar write action", () => {
    expect(CALENDAR_WRITE_ACTIONS).toEqual([]);
    draw(false, CALENDAR_WRITE_ACTIONS);
    expect(screen.queryByRole("link", { name: "Calendar permissions" })).not.toBeInTheDocument();
  });

  it("asks nothing when writing is allowed or unknown", () => {
    draw(true, ["decline"]);
    draw(null, ["decline"]);
    draw(undefined, ["decline"]);
    expect(screen.queryByRole("link", { name: "Calendar permissions" })).not.toBeInTheDocument();
  });
});
