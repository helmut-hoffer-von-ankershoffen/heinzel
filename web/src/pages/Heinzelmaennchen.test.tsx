import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { everyday, heinzelmaennchen, shell } from "@/test/fixtures";
import { heinzelJobs, view } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

describe("Heinzelmännchen", () => {
  const row = async (name: RegExp) =>
    within(await screen.findByRole("region", { name: "Your Heinzels" })).findByRole("link", { name });
  const stopped = "since 2026-12-17 10:00: exited with 1";

  it("lists those that keep to a file with what each does next, as rows that open their page", async () => {
    const [first] = heinzelmaennchen.heinzelmaennchen;
    const away = { ...first, name: "away", title: "Stopped digest", next_run: null, quarantine: stopped };
    const list = [...heinzelmaennchen.heinzelmaennchen, away];
    mockApi({ ...shell, "/api/heinzel/list": { ...heinzelmaennchen, heinzelmaennchen: list } });
    const { container } = renderAt("/heinzel");
    const digest = await row(/^Weekly digest/);
    expect(digest).toHaveTextContent(/Next: (on|today|tomorrow|yesterday) /);
    expect(digest).toHaveAttribute("href", "/contracts/me%3Aweekly-digest");
    expect(digest).toHaveAttribute("data-nav-row");
    expect(digest.querySelectorAll("svg[aria-hidden]").length).toBeGreaterThan(0);
    expect(await row(/^Team report/)).toHaveTextContent("Your team's · Can't run yet");
    expect(await row(/^Stopped digest/)).toHaveTextContent(`Stopped, ${stopped}`);
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    await expectAccessible(container);
  });

  it("says of each Heinzel what it does next", async () => {
    const id = (last: string) => `hz-01ARZ3NDEKTSV4RRFFQ69G5FA${last}`;
    const one = (last: string, name: string, more: object = {}) => ({
      session_id: id(last),
      name,
      state: "awake",
      activity: "idle",
      ...more,
    });
    const at = (time: string) => `2026-12-25T${time}:00+01:00`;
    const answers: Record<string, object> = {
      [id("A")]: { jobs: [view({ next_run: at("15:00") }), view({ next_run: at("13:00") })] },
      [id("B")]: { jobs: [view({ state: "paused", next_run: null })] },
      [id("C")]: { jobs: [] },
      [id("D")]: { jobs: [view({ next_run: at("13:00") })], service: false },
      [id("E")]: { jobs: [view({ next_run: at("13:00") })] },
      [id("F")]: { jobs: [] },
      [id("G")]: { jobs: [] },
      [id("H")]: { jobs: [] },
    };
    const reminder = {
      entry_id: "own-1",
      line: "Reminds you to water the plants",
      prompt: "",
      state: "on",
      next_at: at("14:00"),
      done: 0,
      by_person: false,
      after_reading: false,
      standing: false,
    };
    const night = { ...reminder, entry_id: "own-hz-dream", next_at: at("13:10"), standing: true };
    mockApi({
      ...shell,
      "/api/heinzel/list": { ...heinzelmaennchen, heinzelmaennchen: [] },
      "/api/heinzel/sessions": {
        sessions: [
          one("A", "Kuno"),
          one("B", "Berta"),
          one("C", "Carl"),
          one("D", "Dora"),
          one("E", "Emil", { activity: "waiting_for_you" }),
          one("F", "Fee", { activity: "waiting_for_you" }),
          one("G", "Gerd"),
          one("H", "Hanna"),
        ],
      },
      "/api/heinzel/jobs": (request: Request) => {
        const session = new URL(request.url).searchParams.get("session_id") ?? "";
        return heinzelJobs({ session_id: session, zone: "Europe/Berlin", ...answers[session] });
      },
      "/api/heinzel/own-schedule": (request: Request) => {
        const session = new URL(request.url).searchParams.get("session_id") ?? "";
        if (session === id("H")) return { status: 503, body: { error: "away" } };
        const entries = session === id("G") ? [night, reminder] : session === id("C") ? [night] : [];
        return { session_id: session, entries, today: 0, a_day: 48, last_run: "", works: false };
      },
    });
    vi.useFakeTimers({ now: new Date(at("12:30")), toFake: ["Date"] });
    try {
      renderAt("/heinzel");
      expect(await screen.findByRole("link", { name: "Kuno Next: today at 13:00" })).toHaveAttribute(
        "href",
        `/heinzel/${id("A")}`,
      );
      expect(await screen.findByRole("link", { name: "Berta Paused" })).toBeInTheDocument();
      expect(await screen.findByRole("link", { name: "Carl Has no job yet" })).toBeInTheDocument();
      expect(await screen.findByRole("link", { name: "Dora Doesn't start by itself yet" })).toBeInTheDocument();
      expect(
        await screen.findByRole("link", { name: "Emil Waiting for you · Next: today at 13:00" }),
      ).toBeInTheDocument();
      expect(await screen.findByRole("link", { name: "Fee Waiting for you" })).toBeInTheDocument();
      // A reminder is no job, and it counts all the same; what every Heinzel does at night does not.
      expect(await screen.findByRole("link", { name: "Gerd Next: today at 14:00" })).toBeInTheDocument();
      expect(screen.queryByRole("link", { name: "Hanna Has no job yet" })).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  describe("those of your other workspaces", () => {
    const helmi = {
      id: "hz-01ARZ3NDEKTSV4RRFFQ69G5FAH",
      name: "Helmi",
      workspace: "larch",
      connection: `ws-${"0".repeat(32)}`,
      role: "",
      jobs: [{ title: "Noon job", runs: "daily at 12:00" }],
      look: null,
      mood: "",
      because: "",
      tags: [],
      follows: [],
      page: "",
      home: "https://larch.example.ts.net",
      path: "/heinzel/hz-01ARZ3NDEKTSV4RRFFQ69G5FAH",
      as_of: "2026-12-25T10:00:00Z",
      there: true,
      heard: "2026-12-25T10:00:00Z",
    };
    const nele = { ...helmi, id: "hz-01ARZ3NDEKTSV4RRFFQ69G5FAJ", name: "Nele", there: false };
    const shown = () => {
      mockApi({ ...shell, "/api/heinzel/neighbours": { heinzels: [helmi, nele] } });
      return renderAt("/heinzel");
    };

    it("stand in the list with the name of their home, and lead there", async () => {
      const { container } = shown();
      const there = await row(/^Helmi/);
      expect(there).toHaveTextContent("On larch · Noon job, daily at 12:00");
      expect(there).toHaveAttribute("href", `${helmi.home}${helmi.path}`);
      expect(await row(/^Nele/)).toHaveTextContent(/On larch, which is not there now, last heard .*2026/);
      await expectAccessible(container);
    });

    it.each([
      ["go there in the app's window", true, 0],
      ["show its workspaces in an app that isn't signed in there", false, 1],
      ["show its workspaces in an older app", undefined, 1],
    ])("%s", async (_, goes, chooser) => {
      const chat = vi.fn().mockResolvedValue(goes);
      const open = vi.fn().mockResolvedValue(true);
      vi.stubGlobal("heinzelDesktop", {
        workspaces: { currentName: vi.fn(), open, ...(goes === undefined ? {} : { chat }) },
      });
      try {
        shown();
        await userEvent.click(await row(/^Helmi/));
        if (goes !== undefined) expect(chat).toHaveBeenCalledWith(helmi.home, helmi.id);
        await waitFor(() => expect(open).toHaveBeenCalledTimes(chooser));
      } finally {
        vi.unstubAllGlobals();
      }
    });
  });

  const none = {
    ...shell,
    "/api/heinzel/list": {
      ...heinzelmaennchen,
      heinzelmaennchen: [],
      next: [{ command: "hz heinzel new my-first-heinzel", why: "a starter contract" }],
    },
    "/api/heinzel/sessions": { sessions: [] },
  };
  const box = { name: /^(Say what you want done\.|What should Helmi do for you\?)$/ };
  const alpha = { session_id: "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV", name: "Alpha", state: "proposed" };

  it("shows a message box when there is nobody to talk to, and nothing else to choose", async () => {
    mockApi(none);
    const { container } = renderAt("/heinzel");
    expect(await screen.findByRole("textbox", box)).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Your Heinzels" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "New Heinzel" })).not.toBeInTheDocument();
    const page = container.querySelector("main") as HTMLElement;
    expect(page.textContent).not.toMatch(/contract|hz heinzel|personal Heinzel/i);
    await expectAccessible(container);
  });

  it("keeps the message box above the list, for the one you talk to, and offers a new one", async () => {
    mockApi({ ...none, "/api/heinzel/sessions": { sessions: [alpha] } });
    renderAt("/heinzel");
    expect(await row(/^Alpha/)).toBeInTheDocument();
    expect(screen.getByRole("textbox", box)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send to Alpha" })).toBeDisabled();
    expect(screen.queryByText(/^Or press one/)).not.toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: "New Heinzel" }));
    expect(screen.getByRole("region", { name: "New Heinzel" })).toBeInTheDocument();
  });

  it("shows the message box above the retired Heinzels", async () => {
    mockApi({ ...none, "/api/heinzel/sessions": { sessions: [{ ...alpha, state: "retired" }] } });
    renderAt("/heinzel");
    expect(await screen.findByRole("link", { name: "Alpha Retired" })).toBeInTheDocument();
    expect(screen.getByText(/^Or press one/)).toBeInTheDocument();
  });

  it("doesn't flash the message box while the personal Heinzels are still loading", async () => {
    const { calls } = mockApi({ ...none, "/api/heinzel/sessions": () => new Promise<never>(() => {}) });
    renderAt("/heinzel");
    await waitFor(() => expect(calls.some((call) => new URL(call.url).pathname === "/api/heinzel/list")).toBe(true));
    await expect(screen.findByRole("textbox", box, { timeout: 500 })).rejects.toThrow();
  });

  it("is in the navigation for everyone, the rail included", async () => {
    mockApi({ ...shell, "/api/system/expert": everyday });
    renderAt("/");
    const links = await screen.findAllByRole("link", { name: "Heinzelmännchen" });
    expect(links.every((link) => link.getAttribute("href") === "/heinzel")).toBe(true);
  });
});
