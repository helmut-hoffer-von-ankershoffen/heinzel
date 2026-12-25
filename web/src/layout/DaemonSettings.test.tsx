import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SchemaDaemonStatus } from "@/api/client";
import { Providers, queryClient } from "@/app/providers";
import { resetOperationRun } from "@/lib/operationRun";
import { config, shell } from "@/test/fixtures";
import { eventStream, expectAccessible, mockApi } from "@/test/render";
import { DaemonSettings } from "./DaemonSettings";
import { SettingsDialog } from "./SettingsDialog";

const running: SchemaDaemonStatus = {
  platform: "darwin",
  installed: true,
  owned: true,
  loaded: true,
  paused: false,
  version: "1.2.3",
  installed_version: "1.2.3",
  version_mismatch: false,
  stalled: false,
  jobs: 3,
  failing: [],
  interval_minutes: 5,
  executable: "/home/mira/.local/bin/hz",
  last_tick: null,
};

function show(
  initial: Partial<SchemaDaemonStatus> = {},
  failed = false,
  restartFails = false,
  restarted = true,
  expert = false,
  restartResponse: unknown = undefined,
) {
  let status = { ...running, ...initial };
  const { calls } = mockApi({
    "/api/system/expert": { expert },
    "/api/system/daemon/status": () => status,
    "/api/system/daemon/install": () => {
      status = { ...status, installed: true, loaded: true, version: "1.2.3" };
      return {
        platform: "darwin",
        executable: "/usr/bin/hz",
        interval_minutes: 5,
        files: {},
        commands: [],
        dry_run: false,
      };
    },
    "/api/system/daemon/uninstall": () => {
      status = { ...status, installed: false, loaded: false, version: null };
      return { removed: [], commands: [] };
    },
    "/api/system/daemon/pause": () => {
      if (failed) return { status: 400, body: { error: "Pause refused fixture" } };
      status = { ...status, paused: true };
      return { paused: true };
    },
    "/api/system/daemon/resume": () => {
      status = { ...status, paused: false };
      return { paused: false };
    },
    "/api/stream/system/daemon/restart": () => {
      const phase = {
        id: "verify",
        label: "Checking the service",
        state: restartFails ? "failed" : "done",
        ...(restartFails ? { detail: "previous handover cannot be verified" } : {}),
      };
      if (restartFails)
        return new Response(
          `event: phase\ndata: ${JSON.stringify(phase)}\n\nevent: error\ndata: ${JSON.stringify({ error: "previous handover cannot be verified" })}\n\n`,
          { headers: { "Content-Type": "text/event-stream" } },
        );
      if (restarted) status = { ...status, loaded: true, installed_version: "2.0.0", version_mismatch: false };
      const result =
        restartResponse !== undefined
          ? restartResponse
          : { restarted, version: "2.0.0", interval_minutes: restarted ? 5 : null };
      return new Response(
        `event: phase\ndata: ${JSON.stringify(phase)}\n\nevent: result\ndata: ${JSON.stringify({ data: result })}\n\n`,
        { headers: { "Content-Type": "text/event-stream" } },
      );
    },
  });
  const view = render(
    <Providers client={queryClient()}>
      <DaemonSettings />
    </Providers>,
  );
  return { ...view, calls, user: userEvent.setup() };
}

async function startStreamingRestart(body: ReadableStream<Uint8Array>) {
  const { calls } = mockApi({
    "/api/system/daemon/status": { ...running, loaded: false },
    "/api/stream/system/daemon/restart": new Response(body, { headers: { "Content-Type": "text/event-stream" } }),
  });
  render(
    <Providers client={queryClient()}>
      <DaemonSettings />
    </Providers>,
  );
  await userEvent.setup().click(await screen.findByRole("button", { name: "Restart" }));
  await screen.findByText("Restarting the background service…", { selector: "output" });
  return calls;
}

beforeEach(() => {
  sessionStorage.setItem("hz.token", "test-token");
});
afterEach(() => {
  resetOperationRun();
  vi.unstubAllGlobals();
});

describe("Daemon Settings", () => {
  it.each([true, false])("mounts actual status and safe controls in Settings, installed=%s", async (installed) => {
    const { calls } = mockApi({
      ...shell,
      "/api/system/daemon/status": {
        ...running,
        installed,
        loaded: installed,
        installed_version: installed ? running.installed_version : null,
      },
      "/api/system/daemon/install": {
        platform: "darwin",
        executable: "/usr/bin/hz",
        interval_minutes: 5,
        files: {},
        commands: [],
        dry_run: false,
      },
      "/api/system/config/show": {
        ...config,
        settings: [
          {
            section: "system.daemon",
            key: "unit_dir",
            value: "/private/services",
            default: "/private/services",
            source: "default",
            env: "HZ_SYSTEM_DAEMON__UNIT_DIR",
            description: "Service configuration",
            json_schema: { type: "string", title: "Service folder", "x-expert": true },
          },
        ],
      },
      "/api/system/expert": { expert: false },
    });
    render(
      <Providers client={queryClient()}>
        <SettingsDialog section="daemon" initialQuery="" onSection={vi.fn()} onClose={vi.fn()} />
      </Providers>,
    );
    const controls = await screen.findByRole("region", { name: "Background service status and controls" });
    expect(await within(controls).findAllByText("1.2.3")).toHaveLength(installed ? 2 : 1);
    expect(within(controls).getByText("3")).toBeInTheDocument();
    expect(screen.queryByLabelText("Service folder")).not.toBeInTheDocument();
    expect(screen.queryByText("No settings here")).not.toBeInTheDocument();
    if (installed) expect(within(controls).getByRole("button", { name: "Pause" })).toBeInTheDocument();
    else {
      const user = userEvent.setup();
      await user.click(within(controls).getByRole("button", { name: "Install" }));
      expect(within(screen.getByRole("alertdialog")).getByText(/starts when you sign in/)).toBeInTheDocument();
      await user.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Install" }));
      await waitFor(() =>
        expect(calls.some((request) => new URL(request.url).pathname.endsWith("/install"))).toBe(true),
      );
    }
  });

  it("separates Service configuration from the daemon controls with a section gap", async () => {
    mockApi({
      ...shell,
      "/api/system/daemon/status": running,
      "/api/system/config/show": {
        ...config,
        settings: [
          {
            section: "system.daemon",
            key: "unit_dir",
            value: "/private/services",
            default: "/private/services",
            source: "default",
            env: "HZ_SYSTEM_DAEMON__UNIT_DIR",
            description: "Where the service files live",
            json_schema: { type: "string", title: "Service folder" },
          },
        ],
      },
      "/api/system/expert": { expert: false },
    });
    render(
      <Providers client={queryClient()}>
        <SettingsDialog section="daemon" initialQuery="" onSection={vi.fn()} onClose={vi.fn()} />
      </Providers>,
    );
    const controls = await screen.findByRole("region", { name: "Background service status and controls" });
    const heading = await screen.findByRole("heading", { name: "Service configuration" });
    expect(controls.compareDocumentPosition(heading) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(heading.closest(".mt-8")).not.toBeNull();
  });

  it("shows actual daemon version, job count and last tick without exposing service-folder configuration", async () => {
    const lastTick = "2026-10-27T08:00:00.000Z";
    const { container, calls } = show({ last_tick: lastTick });
    expect(await screen.findAllByText("1.2.3")).toHaveLength(2);
    expect(screen.getByText("3")).toBeInTheDocument();
    expect(screen.getByText("Last tick")).toBeInTheDocument();
    expect(screen.getByText(new Date(lastTick).toLocaleString())).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Running");
    expect(screen.queryByText("Service folder")).not.toBeInTheDocument();
    expect(calls.every((request) => request.method === "GET")).toBe(true);
    await expectAccessible(container);
  });

  it("confirms Pause and Resume and reconciles the status without replay or reload", async () => {
    const { calls, user } = show();
    await user.click(await screen.findByRole("button", { name: "Pause" }));
    const paused = screen.getByRole("alertdialog", { name: "Pause the background service?" });
    // Plain words; the raw command is for Expert mode only.
    expect(within(paused).getByText("Scheduled work and reminders wait until you resume it.")).toBeInTheDocument();
    expect(within(paused).queryByText("hz system daemon pause")).not.toBeInTheDocument();
    expect(within(paused).getByRole("button", { name: "Cancel" })).toHaveFocus();
    expect(calls.filter((request) => request.method === "POST")).toHaveLength(0);
    await user.click(within(paused).getByRole("button", { name: "Pause" }));
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Paused"));
    const resume = await screen.findByRole("button", { name: "Resume" });
    await waitFor(() => expect(resume).toBeEnabled());
    await user.click(resume);
    await user.click(
      within(screen.getByRole("alertdialog", { name: "Resume the background service?" })).getByRole("button", {
        name: "Resume",
      }),
    );
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Running"));
    expect(
      calls.filter((request) => request.method === "POST").map((request) => new URL(request.url).pathname),
    ).toEqual(["/api/system/daemon/pause", "/api/system/daemon/resume"]);
  });

  it.each(["install", "uninstall"] as const)(
    "runs confirmed %s in the web API and refreshes daemon status",
    async (action) => {
      const { user, calls } = show(
        action === "install" ? { installed: false, loaded: false, version: null, jobs: 0 } : {},
      );
      const label = action === "install" ? "Install" : "Uninstall";
      await user.click(await screen.findByRole("button", { name: label }));
      const dialog = screen.getByRole("alertdialog", { name: `${label} the background service?` });
      expect(dialog).not.toHaveTextContent(`hz system daemon ${action}`);
      expect(dialog).toHaveTextContent("starts when you sign in");
      expect(calls.filter((request) => request.method === "POST")).toHaveLength(0);
      await user.click(within(dialog).getByRole("button", { name: label }));
      await waitFor(() => expect(calls.filter((request) => request.method === "POST")).toHaveLength(1));
      await waitFor(() =>
        expect(screen.getByRole("status")).toHaveTextContent(action === "install" ? "Running" : "Not installed"),
      );
      const postRequest = calls.find((request) => request.method === "POST");
      expect(postRequest).toBeDefined();
      if (postRequest) expect(new URL(postRequest.url).pathname).toBe(`/api/system/daemon/${action}`);
      expect(
        calls.filter((request) => request.method === "GET" && new URL(request.url).pathname.endsWith("/status")).length,
      ).toBeGreaterThan(1);
    },
  );

  it("Escape cancels the confirmation without running or closing the host Settings dialog", async () => {
    const { user, calls } = show();
    await user.click(await screen.findByRole("button", { name: "Uninstall" }));
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(calls.every((request) => request.method === "GET")).toBe(true);
  });

  it("shows unknown recorded version and zero jobs honestly, and restarts at once when needed", async () => {
    const { user, calls } = show({ loaded: false, version: null, installed_version: null, jobs: 0 });
    expect(await screen.findAllByText("Unknown")).toHaveLength(2);
    expect(screen.getByText("0")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("not loaded");
    await user.click(screen.getByRole("button", { name: "Restart" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(await screen.findByText("2.0.0")).toBeInTheDocument();
    expect(screen.getByText("Checking the service")).toBeInTheDocument();
    expect(screen.getByText("Restart sent. Waiting for its next check-in.")).toBeInTheDocument();
    expect(calls.filter((request) => new URL(request.url).pathname.endsWith("/restart"))).toHaveLength(1);
  });

  it("shows the streamed restart step while it runs and retains it on success", async () => {
    let stream!: ReadableStreamDefaultController<Uint8Array>;
    const encoder = new TextEncoder();
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        stream = controller;
      },
    });
    const calls = await startStreamingRestart(body);
    expect(
      calls.filter((request) => new URL(request.url).pathname === "/api/stream/system/daemon/restart"),
    ).toHaveLength(1);
    expect(screen.queryByText("This changes something")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Pause" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Uninstall" })).toBeDisabled();
    await act(async () => {
      stream.enqueue(
        encoder.encode(
          `event: phase\ndata: ${JSON.stringify({ id: "verify", label: "Checking the service", state: "running" })}\n\n`,
        ),
      );
    });
    expect(await screen.findByText("Checking the service")).toBeInTheDocument();
    await act(async () => {
      stream.enqueue(
        encoder.encode(
          `event: phase\ndata: ${JSON.stringify({ id: "verify", label: "Checking the service", state: "done" })}\n\nevent: result\ndata: ${JSON.stringify({ data: { restarted: true } })}\n\n`,
        ),
      );
      stream.close();
    });
    expect(await screen.findByText("Restart sent. Waiting for its next check-in.")).toBeInTheDocument();
    expect(screen.getByText("Checking the service")).toBeInTheDocument();
    expect(calls.filter((request) => new URL(request.url).pathname.endsWith("/restart"))).toHaveLength(1);
  });

  it("marks a timed out restart as unknown without offering an immediate retry", async () => {
    const timeout = new AbortController();
    const originalTimeout = AbortSignal.timeout;
    const timer = vi
      .spyOn(AbortSignal, "timeout")
      .mockImplementation((ms) => (ms === 30_000 ? timeout.signal : originalTimeout(ms)));
    const body = new ReadableStream<Uint8Array>({ start() {} });
    const calls = await startStreamingRestart(body);
    expect(timer).toHaveBeenCalledWith(30_000);
    await act(async () => timeout.abort(new DOMException("Timed out", "TimeoutError")));
    expect(await screen.findByRole("alert")).toHaveTextContent("Restart unconfirmed");
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
    const restart = screen.getByRole("button", { name: "Restart" });
    expect(restart).toBeDisabled();
    await userEvent.setup().click(restart);
    expect(calls.filter((request) => new URL(request.url).pathname.endsWith("/restart"))).toHaveLength(1);
    expect(screen.queryByText("The daemon restarted.")).not.toBeInTheDocument();
    expect(calls.filter((request) => new URL(request.url).pathname.endsWith("/restart"))).toHaveLength(1);
    timer.mockRestore();
  });

  it("marks a disconnected restart as unconfirmed and does not offer a retry", async () => {
    let controller!: ReadableStreamDefaultController<Uint8Array>;
    const body = new ReadableStream<Uint8Array>({
      start(c) {
        controller = c;
      },
    });
    const calls = await startStreamingRestart(body);
    await act(async () => {
      controller.enqueue(
        new TextEncoder().encode(
          `event: phase\ndata: ${JSON.stringify({ id: "verify", label: "Checking the service", state: "running" })}\n\n`,
        ),
      );
    });
    expect(await screen.findByText("Checking the service")).toBeInTheDocument();
    await act(async () => controller.close());
    expect(await screen.findByRole("alert")).toHaveTextContent("Restart unconfirmed");
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
    const restart = screen.getByRole("button", { name: "Restart" });
    expect(restart).toBeDisabled();
    await userEvent.setup().click(restart);
    expect(calls.filter((request) => new URL(request.url).pathname.endsWith("/restart"))).toHaveLength(1);
    const steps = screen.getByRole("list", { name: "Steps" });
    expect(within(steps).getByText("Last reported: in progress")).toBeVisible();
    expect(steps.querySelector(".motion-safe\\:animate-spin")).toBeNull();
    expect(screen.getByRole("progressbar", { name: "Steps" })).toHaveAttribute(
      "aria-valuetext",
      "Last reported steps; outcome unconfirmed",
    );
    expect(screen.queryByText("The daemon restarted.")).not.toBeInTheDocument();
    expect(calls.filter((request) => new URL(request.url).pathname.endsWith("/restart"))).toHaveLength(1);
    await userEvent.setup().click(screen.getByRole("button", { name: "Close" }));
    expect(screen.getByRole("button", { name: "Restart" })).toBeEnabled();
  });

  it("does not claim a restart when the operation reports no service was restarted", async () => {
    mockApi({
      "/api/system/daemon/status": { ...running, loaded: false },
      "/api/stream/system/daemon/restart": eventStream([], {
        restarted: false,
        version: "2.0.0",
        interval_minutes: null,
      }),
    });
    render(
      <Providers client={queryClient()}>
        <DaemonSettings />
      </Providers>,
    );
    await userEvent.setup().click(await screen.findByRole("button", { name: "Restart" }));
    expect(await screen.findByText("Not restarted. Install the service and try again.")).toBeInTheDocument();
    expect(screen.queryByText("The daemon restarted.")).not.toBeInTheDocument();
  });

  it("explains a daemon version mismatch and restarts without a confirmation", async () => {
    const { user } = show({ version: "1.0.0", installed_version: "2.0.0", version_mismatch: true });
    expect(await screen.findByText("Runs 1.0.0; 2.0.0 is installed. Restart.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Restart" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(await screen.findByText("Restart sent. Waiting for its next check-in.")).toBeInTheDocument();
  });

  it.each([
    [{ version: null, installed_version: "2.0.0" }, "Running version unknown. Restart to use 2.0.0."],
    [{ version: "2.0.0", installed_version: "2.0.0" }, "Not on 2.0.0 yet. Restart to switch."],
  ])("names the versions it knows in a mismatch: %o", async (versions, words) => {
    show({ ...versions, version_mismatch: true });
    expect(await screen.findByText(words)).toBeInTheDocument();
  });

  it("names the exact pause command in its confirmation only in Expert mode", async () => {
    const { user } = show({}, false, false, true, true);
    await user.click(await screen.findByRole("button", { name: "Pause" }));
    const paused = screen.getByRole("alertdialog", { name: "Pause the background service?" });
    expect(within(paused).getByText("hz system daemon pause")).toBeInTheDocument();
  });

  it.each([false, true])("shows the restart command only in expert mode=%s", async (expert) => {
    show({}, false, false, true, expert);
    await screen.findByText("Last service tick version");
    if (expert) expect(await screen.findByText("hz system daemon restart")).toBeInTheDocument();
    else {
      await waitFor(() => expect(screen.queryByText("hz system daemon restart")).not.toBeInTheDocument());
    }
  });

  it("does not claim a restart when the daemon is no longer installed", async () => {
    const { user } = show(
      { version: "1.0.0", installed_version: "2.0.0", version_mismatch: true },
      false,
      false,
      false,
    );
    await user.click(await screen.findByRole("button", { name: "Restart" }));
    expect(await screen.findByText("Not restarted. Install the service and try again.")).toBeInTheDocument();
    expect(screen.queryByText("Restart sent. Waiting for its next check-in.")).not.toBeInTheDocument();
  });

  it.each([null, false, 0, "unexpected"])("reports an unknown restart result for %s", async (response) => {
    const { user, calls } = show({ loaded: false }, false, false, true, false, response);
    await user.click(await screen.findByRole("button", { name: "Restart" }));
    expect(await screen.findByText("Restart result unavailable. Check the service status.")).toBeInTheDocument();
    const restart = screen.queryByRole("button", { name: "Restart" });
    if (restart) {
      expect(restart).toBeDisabled();
      await user.click(restart);
    }
    expect(calls.filter((request) => new URL(request.url).pathname.endsWith("/restart"))).toHaveLength(1);
    expect(screen.queryByText("Restart sent. Waiting for its next check-in.")).not.toBeInTheDocument();
  });

  it("shows the failed step and its detail alongside the plain failure message", async () => {
    const { user } = show({ version: "1.0.0", installed_version: "2.0.0", version_mismatch: true }, false, true);
    await user.click(await screen.findByRole("button", { name: "Restart" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Background service could not restart. Try again soon.");
    expect(alert).not.toHaveTextContent("handover");
    expect(screen.getByText("Checking the service")).toBeInTheDocument();
    expect(screen.getByText("previous handover cannot be verified")).toBeInTheDocument();
  });

  it("keeps state and reports a refused pause instead of claiming success or retrying", async () => {
    const { calls, user } = show({}, true);
    await user.click(await screen.findByRole("button", { name: "Pause" }));
    await user.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Pause" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Pause refused fixture");
    expect(screen.getByRole("status")).toHaveTextContent("Running");
    expect(calls.filter((request) => request.method === "POST")).toHaveLength(1);
  });

  it("offers no install action on unsupported platforms", async () => {
    show({ platform: "unsupported", installed: false, loaded: false });
    expect(await screen.findByText(/needs launchd or systemd/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Install" })).not.toBeInTheDocument();
  });

  it.each([{ stalled: true }, { idle: "no job has run for 4 minutes: the service is there but starts none" }])(
    "offers the restart Doctor sends people here for, and doesn't claim that it runs: %o",
    async (found) => {
      const { user } = show(found);
      await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Needs attention"));
      const restart = screen.getByRole("button", { name: "Restart" });
      const pause = screen.getByRole("button", { name: "Pause" });
      expect(restart.compareDocumentPosition(pause)).toBe(Node.DOCUMENT_POSITION_FOLLOWING); // the first keeps its word
      await user.click(restart);
      expect(await screen.findByText("Restart sent. Waiting for its next check-in.")).toBeInTheDocument();
    },
  );

  it("offers no restart while the service works", async () => {
    show();
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Running"));
    expect(screen.queryByRole("button", { name: "Restart" })).toBeNull();
  });

  it("reports failing jobs as needing attention instead of claiming healthy operation", async () => {
    show({ failing: ["reports:daily"] });
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Needs attention"));
  });
});
