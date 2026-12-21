import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { everyday, heinzelmaennchen, shell } from "@/test/fixtures";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

describe("Heinzelmännchen", () => {
  it("lists each Heinzelmännchen with its contract, owner, state and runs", async () => {
    mockApi(shell);
    renderAt("/heinzel");
    const table = within(await screen.findByRole("table"));
    const row = table.getByRole("link", { name: "Weekly digest" }).closest("tr") as HTMLElement;
    expect(within(row).getByText("weekly-digest.prose.md")).toBeInTheDocument();
    expect(within(row).getByText("You")).toBeInTheDocument();
    expect(within(row).getByText("scheduled")).toBeInTheDocument();
    expect(within(row).getByText("hz heinzel drafts --name me:weekly-digest")).toBeInTheDocument();
    const team = table.getByRole("link", { name: "Team report" }).closest("tr") as HTMLElement;
    expect(within(team).getByText("Team")).toBeInTheDocument();
    expect(within(team).getByText("blocked")).toBeInTheDocument();
    expect(within(team).getByText("never")).toBeInTheDocument();
    expect(within(team).getByText("when you wake it")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Heinzelmännchen" })).toBeInTheDocument();
  });

  it("says why a quarantined Heinzelmännchen has no next run", async () => {
    const [first] = heinzelmaennchen.heinzelmaennchen;
    const quarantine = "quarantined since 2026-12-17 10:00: exited with 1";
    const stopped = { ...first, next_run: null, quarantine };
    mockApi({ ...shell, "/api/heinzel/list": { ...heinzelmaennchen, heinzelmaennchen: [stopped] } });
    renderAt("/heinzel");
    expect(await screen.findByText(`none, ${quarantine}`)).toBeInTheDocument();
    expect(screen.queryByText("when you wake it")).not.toBeInTheDocument();
  });

  it("is accessible", async () => {
    mockApi(shell);
    const { container } = renderAt("/heinzel");
    await screen.findByRole("table");
    await expectAccessible(container);
  });

  it("links a Heinzelmännchen to its contract's page", async () => {
    mockApi(shell);
    renderAt("/heinzel");
    const link = within(await screen.findByRole("table")).getByRole("link", { name: "Weekly digest" });
    expect(link.getAttribute("href")).toBe("/contracts/me%3Aweekly-digest");
    // A navigation row with a chevron, never the look of a text link.
    expect(link).toHaveAttribute("data-nav-row");
    expect(link.className).not.toMatch(/underline/);
    expect(link.querySelector("svg[aria-hidden]")).not.toBeNull();
  });

  it("says how to start one when there is none", async () => {
    mockApi({
      ...shell,
      "/api/heinzel/list": {
        ...heinzelmaennchen,
        heinzelmaennchen: [],
        next: [{ command: "hz heinzel new my-first-heinzel", why: "a starter contract" }],
      },
    });
    renderAt("/heinzel");
    expect(await screen.findByText("hz heinzel new my-first-heinzel")).toBeInTheDocument();
  });

  it("doesn't say there is none while personal Heinzels are listed", async () => {
    mockApi({
      ...shell,
      "/api/heinzel/list": {
        ...heinzelmaennchen,
        heinzelmaennchen: [],
        next: [{ command: "hz heinzel new my-first-heinzel", why: "a starter contract" }],
      },
      "/api/heinzel/sessions": {
        sessions: [{ session_id: "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV", name: "Alpha", state: "proposed" }],
      },
    });
    renderAt("/heinzel");
    expect(await screen.findByRole("radio", { name: /^Alpha/ })).toBeInTheDocument();
    expect(screen.queryByText("No Heinzelmännchen yet. Start one:")).not.toBeInTheDocument();
    expect(screen.queryByText("hz heinzel new my-first-heinzel")).not.toBeInTheDocument();
  });

  it("says how to start one while keeping retired personal Heinzels visible", async () => {
    mockApi({
      ...shell,
      "/api/heinzel/list": {
        ...heinzelmaennchen,
        heinzelmaennchen: [],
        next: [{ command: "hz heinzel new my-first-heinzel", why: "a starter contract" }],
      },
      "/api/heinzel/sessions": {
        sessions: [{ session_id: "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV", name: "Alpha", state: "retired" }],
      },
    });
    renderAt("/heinzel");
    const retired = within(await screen.findByRole("radio", { name: /^Alpha/ }));
    expect(retired.getByText("Retired")).toBeInTheDocument();
    expect(await screen.findByText("No Heinzelmännchen yet. Start one:")).toBeInTheDocument();
    expect(screen.getByText("hz heinzel new my-first-heinzel")).toBeInTheDocument();
  });

  it("doesn't flash the empty line while the personal Heinzels are still loading", async () => {
    const { calls } = mockApi({
      ...shell,
      "/api/heinzel/list": {
        ...heinzelmaennchen,
        heinzelmaennchen: [],
        next: [{ command: "hz heinzel new my-first-heinzel", why: "a starter contract" }],
      },
      "/api/heinzel/sessions": () => new Promise<never>(() => {}),
    });
    renderAt("/heinzel");
    await waitFor(() => expect(calls.some((call) => new URL(call.url).pathname === "/api/heinzel/list")).toBe(true));
    await expect(screen.findByText("hz heinzel new my-first-heinzel", {}, { timeout: 500 })).rejects.toThrow();
  });

  it("is in the navigation for everyone, the rail included", async () => {
    mockApi({ ...shell, "/api/system/expert": everyday });
    renderAt("/");
    const links = await screen.findAllByRole("link", { name: "Heinzelmännchen" });
    expect(links.every((link) => link.getAttribute("href") === "/heinzel")).toBe(true);
  });
});
