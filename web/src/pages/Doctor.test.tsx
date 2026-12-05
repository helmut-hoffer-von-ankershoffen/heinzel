import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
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

  it("says to open the link again when the token is stale", async () => {
    mockApi({ ...shell, "/api/system/doctor": { status: 401, body: { error: "Refused: send the session token" } } });
    renderAt("/doctor");
    expect(await screen.findByRole("alert")).toHaveTextContent("Open the link the running `hz ui serve` printed");
  });
});
