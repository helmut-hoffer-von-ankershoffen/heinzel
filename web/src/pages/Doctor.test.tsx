import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import * as browser from "@/lib/browser";
import { doctor, shell } from "@/test/fixtures";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

describe("Doctor", () => {
  it("shows every check with its status and the fix as a command to copy", async () => {
    mockApi({ ...shell, "/api/system/doctor": doctor });
    const { container } = renderAt("/doctor");
    const row = (await screen.findByText("profile")).closest("tr") as HTMLElement;
    expect(within(row).getByText("degraded")).toBeInTheDocument();
    // In the sentence and again as the command to copy.
    expect(within(row).getAllByText("hz setup")).toHaveLength(2);
    expect(within(row).getByRole("button", { name: "Copy the command hz setup" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Doctor" })).toBeInTheDocument();
    await expectAccessible(container);
  });

  it("keeps the last report when one refresh fails, and says since when", async () => {
    let up = true;
    mockApi({ ...shell, "/api/system/doctor": () => (up ? doctor : new Response("busy", { status: 503 })) });
    renderAt("/doctor");
    expect(await screen.findByText("profile")).toBeInTheDocument();
    up = false;
    await userEvent.click(screen.getByRole("button", { name: /^Refresh/ }));
    expect(await screen.findByText(/^Not up to date · as of \d\d:\d\d$/, undefined, { timeout: 5000 })).toBeVisible();
    expect(screen.getByText("profile")).toBeInTheDocument();
  });

  it("lists problems first and stacks each check in a narrow column", async () => {
    const up = { name: "tick", status: "up", detail: "fine", fix: "" };
    const down = { name: "runner", status: "down", detail: "gone", fix: "" };
    const warn = { name: "profile", status: "degraded", detail: "missing", fix: "hz setup" };
    mockApi({
      ...shell,
      "/api/system/doctor": { status: "down", checks: { clock: [up], org: [warn], system: [down] } },
    });
    renderAt("/doctor");
    const rows = (await screen.findAllByRole("row")).slice(1);
    expect(rows.map((row) => within(row).getAllByRole("cell")[1]?.textContent)).toEqual(["runner", "profile", "tick"]);
    const table = screen.getByRole("table");
    expect(table).toHaveClass("@max-3xl:block");
    expect(table.parentElement).toHaveClass("@container");
    expect(rows[0]).toHaveClass("@max-3xl:flex-wrap");
    // Side by side the columns share the frame, so no name or command makes the table wider than it.
    expect(table).toHaveClass("table-fixed");
    for (const cell of within(rows[0] as HTMLElement).getAllByRole("cell"))
      expect(cell.className, cell.textContent ?? "").not.toMatch(/(?:^|\s)min-w-(?!0)/);
  });

  it("sets quoted commands in health texts as code, without the backticks", async () => {
    const check = {
      name: "installation",
      status: "degraded",
      detail: "`hz system update` is off",
      fix: "Run `hz setup`",
    };
    mockApi({ ...shell, "/api/system/doctor": { status: "degraded", checks: { system: [check] } } });
    renderAt("/doctor");
    const row = (await screen.findByText("installation")).closest("tr") as HTMLElement;
    expect(within(row).getByText("hz system update").tagName).toBe("CODE");
    expect(row.textContent).toContain("hz system update is off");
    expect(row.textContent).not.toContain("`");
  });

  it("copies a fix command to the clipboard", async () => {
    mockApi({ ...shell, "/api/system/doctor": doctor });
    const user = userEvent.setup();
    const writeText = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue();
    renderAt("/doctor");
    await user.click(await screen.findByRole("button", { name: "Copy the command hz setup" }));
    expect(writeText).toHaveBeenCalledWith("hz setup");
  });

  it("reads a DOWN report from the 503 the API answers with", async () => {
    mockApi({ ...shell, "/api/system/doctor": { status: 503, body: { ...doctor, status: "down" } } });
    renderAt("/doctor");
    expect(await screen.findByText("down")).toBeInTheDocument();
  });

  it("sends the session token as a bearer header, never a cookie", async () => {
    const { calls } = mockApi({ ...shell, "/api/system/doctor": doctor });
    renderAt("/doctor");
    await screen.findByText("profile");
    const call = calls.find((request) => request.url.endsWith("/api/system/doctor"));
    expect(call?.headers.get("Authorization")).toBe("Bearer test-token");
    expect(call?.credentials).not.toBe("include");
  });

  it("shows the API's own words when a call fails", async () => {
    mockApi({ ...shell, "/api/system/doctor": { status: 400, body: { error: "Refused: something specific" } } });
    renderAt("/doctor");
    expect(await screen.findByRole("alert")).toHaveTextContent("Refused: something specific");
  });

  it("says why the sign-in ended, and the command for a new link, when the token is stale", async () => {
    mockApi({ ...shell, "/api/system/doctor": { status: 401, body: { error: "Refused: send the session token" } } });
    renderAt("/doctor");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("This page's sign-in ended");
    expect(alert).toHaveTextContent("hz ui open");
  });

  it("offers a connector's own Sign in for its expired sign-in, and only that connector's (79dm)", async () => {
    vi.spyOn(browser, "isLocalServer").mockReturnValue(true);
    const expired = {
      name: "sign-in",
      status: "down",
      detail: "Example Mail is not signed in, or its sign-in expired (invalid_grant).",
      fix: "Sign in again: hz setup fictional-mail.",
    };
    const terminal = {
      name: "wiki-sign-in",
      status: "down",
      detail: "Example Wiki sign-in expired.",
      fix: "Run hz setup wiki.",
    };
    const { calls } = mockApi({
      ...shell,
      "/api/system/doctor": { status: "down", checks: { "fictional-mail": [expired], wiki: [terminal] } },
      "/api/system/connector/list": {
        connectors: [
          { name: "fictional-mail", title: "Example Mail", sign_in: true, capabilities: [] },
          // Serves the calendar, but no check names it: it never stands in for another connector.
          {
            name: "fictional-cal",
            title: "Example Calendar",
            sign_in: true,
            capabilities: [{ capability: "calendar", used: true }],
          },
          { name: "wiki", title: "Example Wiki", sign_in: false, capabilities: [] },
        ],
      },
    });
    renderAt("/doctor");
    const row = (await screen.findByText("sign-in")).closest("tr") as HTMLElement;
    expect(await within(row).findByRole("button", { name: "Sign in to Example Mail" })).toBeInTheDocument();
    const wiki = screen.getByText("wiki-sign-in").closest("tr") as HTMLElement;
    expect(within(wiki).getByText(terminal.fix)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Sign in to Example (Calendar|Wiki)/ })).not.toBeInTheDocument();
    expect(calls.some((call) => call.method === "POST")).toBe(false);
  });
});
