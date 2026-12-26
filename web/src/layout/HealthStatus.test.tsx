import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { doctor } from "@/test/fixtures";
import { expectPane, expectReadmeRow } from "@/test/pane";
import { expectAccessible, mockApi } from "@/test/render";
import { HealthStatus } from "./HealthStatus";

function show(report: unknown = doctor) {
  mockApi({ "/api/system/doctor": report });
  const client = queryClient();
  return {
    client,
    ...render(
      <Providers client={client}>
        <MemoryRouter>
          <HealthStatus />
        </MemoryRouter>
      </Providers>,
    ),
  };
}
describe("footer system health", () => {
  it("matches its README row: check summary; divider; [Open Doctor] [refresh] (43q.3)", async () => {
    show();
    fireEvent.focus(await screen.findByRole("button", { name: "System health, warning" }));
    expectReadmeRow(screen.getByRole("region"), "Open Doctor", ["Refresh health checks"]);
  });

  it("signs in with one press where the finding stands, and says so once the checks were read again", async () => {
    sessionStorage.setItem("hz.token", "fictional-session"); // a sign-in belongs to a signed-in browser
    const signIn = { signed_in: false, account: "", site: "", command: "hz setup google" };
    const report = (status: string) => ({
      status,
      checks: {
        google: [{ name: "gws", status, detail: "Google no longer accepts it", fix: "hz setup google", login: signIn }],
      },
    });
    const grants = ["docs-read", "calendar-read", "mail-read", "calendar-write", "docs-write", "mail-write"];
    const access = {
      name: "google",
      title: "Google",
      computer: "Kitchen Mac",
      status: {
        signed_in: false,
        grants: grants.map((id) => ({ grant: { id, title: id, explanation: id }, state: "unknown", needed: false })),
        tool: "ready",
      },
    };
    const health = vi.fn(() => report("degraded"));
    const { calls } = mockApi({
      "/api/system/doctor": () => health(),
      "/api/system/connector/list": {
        connectors: [{ name: "google", title: "Google", sign_in: true, capabilities: [] }],
      },
      "/api/system/connector/access": access,
      "/api/system/connector/connect": { id: "from-the-bar", state: "starting" },
      "/api/system/connector/flow": () => {
        health.mockReturnValue(report("up"));
        return { id: "from-the-bar", state: "succeeded", message: "Signed in to Google.", account: "mira@example.com" };
      },
    });
    render(
      <Providers client={queryClient()}>
        <MemoryRouter>
          <HealthStatus />
        </MemoryRouter>
      </Providers>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "System health, warning" }));
    const pane = await screen.findByRole("region");
    expect(pane).not.toHaveTextContent("gws");
    expect(pane).toHaveTextContent("hz setup google"); // whoever wants the command still reads it
    const button = await screen.findByRole("button", { name: "Sign in to Google" });
    await waitFor(() => expect(button).toBeEnabled());
    fireEvent.click(button);
    expect(await screen.findByText("Signed in to Google as mira@example.com. It is read again now.")).toBeVisible();
    expect(await screen.findByRole("button", { name: "System health, OK" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Sign in to Google" })).not.toBeInTheDocument();
    expect(calls.filter((call) => call.method === "POST")).toHaveLength(1);
  });

  it("clears resolved configuration warnings on the next successful refresh", async () => {
    const report = (configured: boolean) => ({
      status: configured ? "up" : "degraded",
      checks: {
        slack: ["owner", "workspace"].map((name) => ({
          name,
          status: configured ? "up" : "degraded",
          detail: configured ? "configured" : "missing",
          fix: "",
        })),
      },
    });
    show(report(false));
    fireEvent.click(await screen.findByRole("button", { name: "System health, warning" }));
    expect(await screen.findByText(/2 need attention/)).toBeVisible();
    mockApi({ "/api/system/doctor": report(true) });
    fireEvent.click(screen.getByRole("button", { name: "Refresh health checks" }));
    expect(await screen.findByRole("button", { name: "System health, OK" })).toBeVisible();
    expect(screen.queryByText(/2 need attention/)).not.toBeInTheDocument();
  });

  it("spins for the scheduled 30-second refresh without a click", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      show();
      fireEvent.click(await screen.findByRole("button", { name: "System health, warning" }));
      let finish!: (value: unknown) => void;
      mockApi({
        "/api/system/doctor": () =>
          new Promise((resolve) => {
            finish = resolve;
          }),
      });
      await act(async () => {
        await vi.advanceTimersByTimeAsync(30_100);
      });
      const refresh = screen.getByRole("button", { name: "Refresh health checks" });
      expect(refresh).toHaveAttribute("aria-busy", "true");
      expect(refresh.querySelector("svg")).toHaveClass("motion-safe:animate-spin");
      await act(async () => {
        finish(doctor);
        await vi.advanceTimersByTimeAsync(50);
      });
      expect(refresh).not.toHaveAttribute("aria-busy", "true");
    } finally {
      vi.useRealTimers();
    }
  });
  it("shows automatic and manual refresh, a failed read, and recovery without treating degraded health as a failed read", async () => {
    const { client } = show();
    fireEvent.click(await screen.findByRole("button", { name: "System health, warning" }));
    let finish!: (value: unknown) => void;
    mockApi({
      "/api/system/doctor": () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    });
    void client.refetchQueries({ queryKey: ["system", "doctor"] });
    const refresh = screen.getByRole("button", { name: "Refresh health checks" });
    await waitFor(() => expect(refresh).toHaveAttribute("aria-busy", "true"));
    expect(refresh.querySelector("svg")).toHaveClass("motion-safe:animate-spin");
    act(() => finish({ status: 500, body: { error: "unavailable" } }));
    const failed = await screen.findByRole("button", { name: "Refresh health checks — Refresh failed" });
    expect(failed.querySelector("svg")).toHaveClass("text-bad");
    mockApi({ "/api/system/doctor": doctor });
    fireEvent.click(failed);
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Refresh health checks" })).not.toHaveAttribute("aria-busy", "true"),
    );
    expect(screen.getByRole("button", { name: "Refresh health checks" }).querySelector("svg")).not.toHaveClass(
      "text-bad",
    );
  });
  it("shows actionable degraded checks and a keyboard-accessible Doctor link", async () => {
    const { container } = show();
    const trigger = await screen.findByRole("button", { name: "System health, warning" });
    fireEvent.focus(trigger);
    expect(screen.getByRole("region")).toHaveTextContent("1 healthy · 2 need attention · 0 unavailable");
    expect(screen.getByRole("region")).toHaveTextContent("missing org.handle");
    expect(screen.getByRole("region")).toHaveTextContent("Run hz setup");
    const doctor = screen.getByRole("link", { name: "Open Doctor" });
    expect(doctor).toHaveAttribute("href", "/doctor");
    // Both actions are buttons of one style in the one bottom row under the divider.
    const row = doctor.closest("[data-pane-actions]");
    expect(row).toHaveClass("border-t");
    await expectPane(screen.getByRole("region"));
    const refresh = screen.getByRole("button", { name: "Refresh health checks" });
    expect(refresh.closest("[data-pane-actions]")).toBe(row);
    expect(doctor).not.toHaveClass("underline");
    expect(doctor.className.split(" ")).toEqual(expect.arrayContaining(["border", "h-8"]));
    expect(refresh.className.split(" ")).toEqual(expect.arrayContaining(["border", "h-8"]));
    await expectAccessible(container);
  });
  it("words a single degraded check in the singular", async () => {
    show({
      status: "degraded",
      checks: { demo: [{ name: "network", status: "degraded", detail: "Slow", fix: "" }] },
    });
    fireEvent.click(await screen.findByRole("button", { name: "System health, warning" }));
    expect(screen.getByText("0 healthy · 1 needs attention · 0 unavailable")).toBeInTheDocument();
  });
  it("words one more check in the singular", async () => {
    const checks = Array.from({ length: 4 }, (_, index) => ({
      name: `check-${index}`,
      status: "degraded",
      detail: `problem-${index}`,
      fix: "",
    }));
    show({ status: "degraded", checks: { demo: checks } });
    fireEvent.click(await screen.findByRole("button", { name: /System health, warning/ }));
    expect(screen.getByText("1 more check needs attention.")).toBeInTheDocument();
  });
  it("keeps a typed DOWN result returned as HTTP 503", async () => {
    show({ status: 503, body: { ...doctor, status: "down" } });
    const trigger = await screen.findByRole("button", { name: "System health, error" });
    expect(trigger.closest("[data-state]")).toHaveAttribute("data-state", "bad");
  });
  it("keeps empty and failed reports unknown instead of green", async () => {
    const { client } = show({ status: "up", checks: {} });
    const trigger = await screen.findByRole("button", { name: "System health, off" });
    fireEvent.click(trigger);
    expect(await screen.findByText("No health checks are available.")).toBeInTheDocument();
    mockApi({ "/api/system/doctor": { status: 500, body: { error: "unavailable" } } });
    await act(() => client.refetchQueries({ queryKey: ["system", "doctor"] }));
    expect(await screen.findByRole("status")).toHaveTextContent("could not be refreshed");
    expect(trigger.closest("[data-state]")).toHaveAttribute("data-state", "off");
  });
  it("hides an old healthy sample after a failed refresh", async () => {
    const { client } = show({
      status: "up",
      checks: { demo: [{ name: "network", status: "up", detail: "Available", fix: "" }] },
    });
    fireEvent.click(await screen.findByRole("button", { name: "System health, OK" }));
    mockApi({ "/api/system/doctor": { status: 500, body: { error: "unavailable" } } });
    await act(() => client.refetchQueries({ queryKey: ["system", "doctor"] }));
    expect(await screen.findByRole("status")).toHaveTextContent("could not be refreshed");
    expect(screen.getByRole("button", { name: "System health, off" })).toBeInTheDocument();
    expect(screen.queryByText("1 healthy · 0 need attention · 0 unavailable")).not.toBeInTheDocument();
  });
  it("puts unavailable checks before warnings in the short pane", async () => {
    show({
      status: "down",
      checks: {
        demo: [
          ...Array.from({ length: 4 }, (_, index) => ({
            name: `warning-${index}`,
            status: "degraded",
            detail: `warning ${index}`,
            fix: "",
          })),
          { name: "critical", status: "down", detail: "Needs repair now", fix: "Run hz system doctor" },
        ],
      },
    });
    fireEvent.click(await screen.findByRole("button", { name: "System health, error" }));
    expect(screen.getByText("Needs repair now")).toBeInTheDocument();
    expect(screen.queryByText("warning 2")).not.toBeInTheDocument();
  });
  it("shows a health detail once when the remedy repeats the same text", async () => {
    const detail = "Apple's /usr/bin/git launcher is not verified yet.";
    show({
      status: "degraded",
      checks: { "system.prerequisite": [{ name: "system: git", status: "degraded", detail, fix: detail }] },
    });
    fireEvent.click(await screen.findByRole("button", { name: "System health, warning" }));
    expect(screen.getAllByText(detail)).toHaveLength(1);
  });
  it("limits the summary to three problems and directs remaining detail to Doctor", async () => {
    show({
      status: "degraded",
      checks: {
        demo: Array.from({ length: 5 }, (_, index) => ({
          name: `check-${index}`,
          status: "degraded",
          detail: `problem-${index}`,
          fix: "",
        })),
      },
    });
    fireEvent.click(await screen.findByRole("button", { name: /System health, warning/ }));
    expect(screen.getByText("problem-2")).toBeInTheDocument();
    expect(screen.queryByText("problem-3")).not.toBeInTheDocument();
    expect(screen.getByText("2 more checks need attention.")).toBeInTheDocument();
  });
});
