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
    expect(digest).toHaveTextContent(/Next (on|tomorrow|yesterday|at)/);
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
    };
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
        ],
      },
      "/api/heinzel/jobs": (request: Request) => {
        const session = new URL(request.url).searchParams.get("session_id") ?? "";
        return heinzelJobs({ session_id: session, zone: "Europe/Berlin", ...answers[session] });
      },
    });
    vi.useFakeTimers({ now: new Date(at("12:30")), toFake: ["Date"] });
    try {
      renderAt("/heinzel");
      expect(await screen.findByRole("link", { name: "Kuno Next at 13:00" })).toHaveAttribute(
        "href",
        `/heinzel/${id("A")}`,
      );
      expect(await screen.findByRole("link", { name: "Berta Paused" })).toBeInTheDocument();
      expect(await screen.findByRole("link", { name: "Carl Has no job yet" })).toBeInTheDocument();
      expect(await screen.findByRole("link", { name: "Dora Doesn't start by itself yet" })).toBeInTheDocument();
      expect(await screen.findByRole("link", { name: "Emil Waiting for you · Next at 13:00" })).toBeInTheDocument();
      expect(await screen.findByRole("link", { name: "Fee Waiting for you" })).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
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
  const box = { name: /Say what you want done\.$/ };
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
    expect(screen.queryByText(/^For example/)).not.toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: "New Heinzel" }));
    expect(screen.getByRole("form", { name: "Your new Heinzel" })).toBeInTheDocument();
  });

  it("shows the message box above the retired Heinzels", async () => {
    mockApi({ ...none, "/api/heinzel/sessions": { sessions: [{ ...alpha, state: "retired" }] } });
    renderAt("/heinzel");
    expect(await screen.findByRole("link", { name: "Alpha Retired" })).toBeInTheDocument();
    expect(screen.getByText(/^For example/)).toBeInTheDocument();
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
