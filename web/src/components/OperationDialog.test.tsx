import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { daemonStatusKey } from "@/api/daemon";
import { NeedsAttention } from "@/features/runtime/lifecycle/applySteps";
import { DAEMON_INSTALL, DAEMON_PAUSE, DAEMON_RESTART, DAEMON_RESUME, DAEMON_UNINSTALL } from "@/lib/operationCalls";
import {
  dismissOperation,
  getRun,
  LONG_FORM_VALUE,
  OperationRecoveryRequired,
  type Phase,
  plainCall,
  recoverOperation,
  requestDrivenOperation,
  requestOperation,
  resumeDrivenOperation,
  saveOnClickChosen,
  startOperation,
  trackOperation,
} from "@/lib/operationRun";
import { expectAccessible } from "@/test/render";
import { useEffectRunner } from "./Contributions";
import { OperationDialog } from "./OperationDialog";

afterEach(() => vi.unstubAllGlobals());

/** A server-sent stream the test writes to as the "server" does its steps. */
function liveStream() {
  const encoder = new TextEncoder();
  let controller!: ReadableStreamDefaultController<Uint8Array>;
  const body = new ReadableStream<Uint8Array>({
    start(c) {
      controller = c;
    },
  });
  const fetchMock = vi.fn(async () => new Response(body, { headers: { "Content-Type": "text/event-stream" } }));
  vi.stubGlobal("fetch", fetchMock);
  const send = (kind: string, data: object) =>
    act(async () => {
      controller.enqueue(encoder.encode(`event: ${kind}\ndata: ${JSON.stringify(data)}\n\n`));
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
  const phase = (id: string, state: string, detail?: string) =>
    send("phase", { id, label: LABELS[id], state, ...(detail ? { detail } : {}) });
  const end = (kind: "result" | "error", data: object) =>
    act(async () => {
      controller.enqueue(encoder.encode(`event: ${kind}\ndata: ${JSON.stringify(data)}\n\n`));
      controller.close();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
  const close = () =>
    act(async () => {
      controller.close();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
  return { fetchMock, send, phase, end, close };
}

const LABELS: Record<string, string> = {
  session: "Checking this is your Mac's desktop session",
  unit: "Writing the service definition",
  load: "Loading it into launchd",
  verify: "Checking that it is loaded",
};

function mount({ expert = false }: { expert?: boolean } = {}) {
  sessionStorage.setItem("hz.token", "test-token");
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  // Expert mode as another view already loaded it: the dialog reads only the cache.
  if (expert) client.setQueryData(["system", "expert"], { expert: true });
  const invalidate = vi.spyOn(client, "invalidateQueries");
  const view = render(
    <QueryClientProvider client={client}>
      <OperationDialog />
    </QueryClientProvider>,
  );
  return { ...view, invalidate };
}

/** The same effect runner used by footer contributions. */
function FooterRestart() {
  const { run, dialog } = useEffectRunner();
  return (
    <>
      <button type="button" onClick={() => run({ kind: "command", command: "hz system daemon restart", runs: true })}>
        Footer restart
      </button>
      {dialog}
    </>
  );
}

const plan = async (phase: ReturnType<typeof liveStream>["phase"]) => {
  for (const id of Object.keys(LABELS)) await phase(id, "pending");
};

describe("OperationDialog", () => {
  it.each([
    [DAEMON_UNINSTALL, "Uninstall", true],
    [{ ...DAEMON_UNINSTALL, path: "/org/calendar-reminders-uninstall" }, "Turn off reminders", true],
    [DAEMON_INSTALL, "Install background service", false],
  ])("marks destructive confirmations for $path", async (call, label, destructive) => {
    const { fetchMock } = liveStream();
    mount();
    act(() => requestOperation(call));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("button", { name: label }).classList.contains("bg-bad")).toBe(destructive);
    expect(fetchMock).not.toHaveBeenCalled();
    act(() => dismissOperation());
  });

  it.each([
    [DAEMON_PAUSE, "Pause", "lucide-pause"],
    [DAEMON_RESUME, "Resume", "lucide-undo-2"],
    [DAEMON_INSTALL, "Install background service", "lucide-play"],
  ])("shows the action icon on the confirmation for $path", async (call, label, icon) => {
    liveStream();
    mount();
    act(() => requestOperation(call));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("button", { name: label }).querySelector(`svg.${icon}`)).toBeInTheDocument();
    act(() => dismissOperation());
  });

  it("asks first, names the service it registers and runs nothing until the person confirms", async () => {
    const { fetchMock } = liveStream();
    const { container } = mount();
    act(() => requestOperation(DAEMON_INSTALL));
    const dialog = await screen.findByRole("dialog", {
      name: "Keep my Heinzelmännchen working while the app is closed.",
    });
    expect(dialog).toHaveTextContent("Starts at sign-in and runs each task on time, reminders too.");
    // The raw command is for Expert mode only.
    expect(dialog).not.toHaveTextContent("hz system daemon install");
    expect(within(dialog).getByRole("button", { name: "Cancel" })).toHaveFocus();
    expect(fetchMock).not.toHaveBeenCalled();
    await expectAccessible(container);
    await userEvent.setup().click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("shows the exact daemon call in Expert mode, and still runs nothing until the person confirms", async () => {
    const { fetchMock } = liveStream();
    mount({ expert: true });
    act(() => requestOperation(DAEMON_INSTALL));
    const dialog = await screen.findByRole("dialog", {
      name: "Keep my Heinzelmännchen working while the app is closed.",
    });
    expect(dialog).toHaveTextContent("hz system daemon install");
    expect(fetchMock).not.toHaveBeenCalled();
    await userEvent.setup().click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("asks about a daemon pause in plain words, without the technical call", async () => {
    const { fetchMock } = liveStream();
    mount();
    act(() => requestOperation(DAEMON_PAUSE));
    const dialog = await screen.findByRole("dialog", { name: "Pause the background service?" });
    expect(within(dialog).getByRole("button", { name: "Pause" })).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Run it" })).not.toBeInTheDocument();
    expect(dialog).toHaveTextContent("Scheduled work and meeting reminders wait until you resume it.");
    expect(dialog).not.toHaveTextContent("This changes something");
    expect(dialog).not.toHaveTextContent("hz system daemon pause");
    expect(fetchMock).not.toHaveBeenCalledWith(expect.stringContaining("/daemon/pause"), expect.anything());
  });

  it("restarts the daemon at once, without the exact call, and says plainly how it ended", async () => {
    const live = liveStream();
    mount();
    act(() => requestOperation(DAEMON_RESTART));
    expect(await screen.findByText("Restarting the background service…", { selector: "output" })).toBeInTheDocument();
    expect(live.fetchMock).toHaveBeenCalledOnce();
    expect(screen.queryByText(/This changes something/)).not.toBeInTheDocument();
    expect(screen.queryByText("hz system daemon restart")).not.toBeInTheDocument();
    await plan(live.phase);
    await live.phase("session", "done");
    await live.phase("unit", "failed");
    await live.end("error", { error: "previous handover cannot be verified" });
    const failed = await screen.findByRole("alert");
    expect(failed).toHaveTextContent("Background service could not restart. Try again soon.");
    expect(failed).not.toHaveTextContent("handover");
    const steps = within(screen.getByRole("list", { name: "Steps" }));
    expect(steps.getByText(/Checking this is your Mac.s desktop session/)).toHaveTextContent("done");
    expect(steps.getByText(/Writing the service definition/)).toHaveTextContent("failed");
  });

  it.each([
    [true, "Restart sent. Waiting for its next check-in."],
    [false, "Not restarted. Install the service and try again."],
    [null, "Restart result unavailable. Check the service status."],
  ])("reports the streamed restart outcome %s accurately", async (restarted, message) => {
    const live = liveStream();
    mount();
    act(() => requestOperation(DAEMON_RESTART));
    expect(await screen.findByText("Restarting the background service…", { selector: "output" })).toBeInTheDocument();
    await live.end("result", { data: restarted === null ? {} : { restarted } });
    expect(await screen.findByRole("status")).toHaveTextContent(message);
    expect(screen.queryByText("The daemon restarted.")).not.toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: "Done" }));
  });

  it("shows the real steps as they happen, starts once however often it is clicked, and cannot be cancelled", async () => {
    const live = liveStream();
    const { invalidate } = mount();
    const user = userEvent.setup();
    act(() => requestOperation(DAEMON_INSTALL));
    await user.click(await screen.findByRole("button", { name: "Install background service" }));
    expect(live.fetchMock).toHaveBeenCalledOnce();
    const request = live.fetchMock.mock.calls[0] as unknown as [Request];
    expect(new URL(request[0].url).pathname).toBe("/api/stream/system/daemon/install");
    expect(request[0].method).toBe("POST");

    const dialog = screen.getByRole("dialog");
    await plan(live.phase);
    await live.phase("session", "running");
    expect(within(dialog).getByRole("progressbar", { name: "Steps" })).toHaveAttribute("value", "0");
    expect(within(dialog).getByRole("progressbar")).toHaveAttribute("aria-valuetext", "Step 1 of 4");
    await live.phase("session", "done");
    await live.phase("unit", "running");
    expect(within(dialog).getByRole("progressbar")).toHaveAttribute("value", "1");
    expect(within(dialog).getByRole("progressbar")).toHaveAttribute("aria-valuetext", "Step 2 of 4");
    const steps = within(dialog).getByRole("list", { name: "Steps" });
    expect(
      within(steps)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual([
      "Checking this is your Mac's desktop session: done",
      "Writing the service definition: in progress",
      "Loading it into launchd: waiting",
      "Checking that it is loaded: waiting",
    ]);
    // Running: no way to double-start or to stop halfway, and Escape does not close it.
    const working = within(dialog).getByRole("button", { name: "Installing the background service" });
    expect(working).toBeDisabled();
    expect(within(dialog).queryByRole("button", { name: /Cancel|Close/ })).not.toBeInTheDocument();
    expect(dialog).toHaveTextContent("can't be stopped halfway");
    await user.keyboard("{Escape}");
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(live.fetchMock).toHaveBeenCalledOnce();

    for (const id of ["unit", "load", "verify"]) {
      await live.phase(id, "running");
      await live.phase(id, "done");
    }
    await live.end("result", { data: { dry_run: false } });
    expect(await screen.findByText("Installed. It starts within a few seconds.")).toBeInTheDocument();
    expect(within(dialog).getByRole("progressbar")).toHaveAttribute("value", "4");
    // The footer and the daemon controls ask again for the state, which is what they show.
    await waitFor(() => {
      const keys = invalidate.mock.calls.map(([filters]) => JSON.stringify(filters?.queryKey));
      expect(keys).toContain(JSON.stringify(["ui"]));
      expect(keys).toContain(JSON.stringify(daemonStatusKey));
    });
    await user.click(within(dialog).getByRole("button", { name: "Done" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("says specifically what failed and what it did not change, and can try again", async () => {
    const first = liveStream();
    mount();
    const user = userEvent.setup();
    act(() => requestOperation(DAEMON_INSTALL));
    await user.click(await screen.findByRole("button", { name: "Install background service" }));
    await plan(first.phase);
    await first.phase("session", "running");
    await first.phase("session", "failed", "SSH is not the desktop");
    await first.end("error", {
      error: "macOS only lets a login service be registered from your Mac's desktop session. Nothing was changed.",
    });
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Nothing was changed.");
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText(/Checking this is your Mac's desktop session/)).toHaveTextContent("failed");
    expect(within(dialog).getByText("SSH is not the desktop")).toBeInTheDocument();
    expect(dialog).toHaveFocus();

    const second = liveStream();
    await user.click(within(dialog).getByRole("button", { name: "Try again" }));
    expect(second.fetchMock).toHaveBeenCalledOnce();
    await second.end("result", { data: {} });
    expect(await screen.findByText(/Installed\./)).toBeInTheDocument();
  });

  it("says the outcome is uncertain when the connection ends without an answer", async () => {
    const live = liveStream();
    mount();
    act(() => requestOperation(DAEMON_UNINSTALL));
    const dialog = await screen.findByRole("dialog", { name: "Stop the background service?" });
    expect(dialog).toHaveTextContent("Scheduled work stops; receipts and logs stay.");
    await userEvent.setup().click(within(dialog).getByRole("button", { name: "Uninstall" }));
    await live.close();
    expect(await screen.findByRole("alert")).toHaveTextContent("The stream ended without a result.");
    expect(dialog).toHaveTextContent("the outcome is uncertain");
  });

  it("ignores a second request while one is being asked about or runs", async () => {
    liveStream();
    mount();
    act(() => requestOperation(DAEMON_INSTALL));
    act(() => requestOperation(DAEMON_UNINSTALL));
    expect(await screen.findByRole("dialog")).toHaveAttribute("data-operation", "/system/daemon/install");
  });

  it.each(["disconnect", "timeout"])(
    "keeps the footer from starting another restart after an unconfirmed %s until Close",
    async (failure) => {
      const timeout = new AbortController();
      const originalTimeout = AbortSignal.timeout;
      const timer = vi
        .spyOn(AbortSignal, "timeout")
        .mockImplementation((ms) => (ms === 30_000 ? timeout.signal : originalTimeout(ms)));
      const live = liveStream();
      sessionStorage.setItem("hz.token", "test-token");
      render(
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <MemoryRouter>
            <FooterRestart />
          </MemoryRouter>
        </QueryClientProvider>,
      );
      const user = userEvent.setup();
      await user.click(screen.getByRole("button", { name: "Footer restart" }));
      expect(await screen.findByText("Restarting the background service…", { selector: "output" })).toBeInTheDocument();
      if (failure === "disconnect") await live.close();
      else await act(async () => timeout.abort(new DOMException("Timed out", "TimeoutError")));
      expect(await screen.findByRole("alert")).toHaveTextContent("Restart unconfirmed");
      await user.click(screen.getByRole("button", { name: "Footer restart" }));
      await act(async () => startOperation(() => {}));
      const drive = {
        consent: [],
        runningTitle: "Running",
        doneTitle: "Done",
        running: "Running",
        action: "Run",
        run: vi.fn(async () => undefined),
      };
      act(() => requestDrivenOperation(DAEMON_INSTALL, drive));
      await act(async () => resumeDrivenOperation(DAEMON_INSTALL, drive));
      await expect(trackOperation(DAEMON_INSTALL, drive.run)).rejects.toThrow("outcome is unconfirmed");
      expect(drive.run).not.toHaveBeenCalled();
      expect(live.fetchMock).toHaveBeenCalledOnce();
      expect(screen.getByRole("alert")).toHaveTextContent("Restart unconfirmed");
      await user.click(screen.getByRole("button", { name: "Close" }));
      timer.mockRestore();
      const next = liveStream();
      await user.click(screen.getByRole("button", { name: "Footer restart" }));
      await screen.findByText("Restarting the background service…", { selector: "output" });
      expect(next.fetchMock).toHaveBeenCalledOnce();
      await next.end("result", { data: { restarted: true } });
      await user.click(await screen.findByRole("button", { name: "Done" }));
    },
  );

  it.each([null, 7, "unknown"])("keeps the footer from repeating a restart with unknown result %s", async (result) => {
    const live = liveStream();
    sessionStorage.setItem("hz.token", "test-token");
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter>
          <FooterRestart />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Footer restart" }));
    await live.end("result", { data: result });
    expect(await screen.findByText("Restart result unavailable. Check the service status.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Footer restart" }));
    expect(live.fetchMock).toHaveBeenCalledOnce();
    await user.click(screen.getByRole("button", { name: "Done" }));
  });

  it("shows a write the app drives with the steps it reports, and never retries it here", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    mount();
    const call = {
      path: "/system/update",
      method: "POST" as const,
      query: {},
      command: "hz system update",
      summary: "Updating",
      read_only: false,
      show_command: true,
    };
    let report!: (phases: { id: string; label: string; state: "running" | "warn" | "done" }[]) => void;
    let fail!: (error: Error) => void;
    let run!: Promise<unknown>;
    await act(async () => {
      run = trackOperation(
        call,
        (tell) =>
          new Promise<never>((_resolve, reject) => {
            report = tell;
            fail = reject;
          }),
      ).catch(() => undefined);
    });
    const dialog = await screen.findByRole("dialog", { name: "Updating" });
    expect(dialog).toHaveAttribute("data-tracked");
    act(() =>
      report([
        { id: "install", label: "Installing the update", state: "done" },
        { id: "plugin:acme", label: "Plugin acme", state: "warn" },
        { id: "restart", label: "Restarting hz", state: "running" },
      ]),
    );
    expect(within(dialog).getByRole("progressbar")).toHaveAttribute("aria-valuetext", "Step 3 of 3");
    expect(within(dialog).getByText("Plugin acme")).toBeInTheDocument();
    await act(async () => {
      fail(new Error("Restart failed."));
      await run;
    });
    expect(within(dialog).getByRole("alert")).toHaveTextContent("Restart failed.");
    expect(within(dialog).queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
    act(() => dismissOperation());
  });

  describe("a write the app drives", () => {
    const call = {
      path: "/system/plugin/add",
      method: "POST" as const,
      query: {},
      command: "hz system plugin add heinzel-crm --confirm",
      summary: "Install heinzel-crm",
      read_only: false,
      show_command: true,
    };
    const drive = (run: (report: (phases: Phase[]) => void) => Promise<unknown>) => ({
      consent: ["Runs as code on this computer with your permissions.", "hz restarts and this page reloads itself."],
      runningTitle: "Installing heinzel-crm",
      doneTitle: "Installed heinzel-crm",
      running: "Installing…",
      action: "Install",
      run,
    });
    const plan = (states: Phase["state"][]): Phase[] =>
      ["preserve", "write", "restart", "wait", "reload", "check"].map((id, index) => ({
        id,
        label: `Step ${id}`,
        state: states[index] ?? "pending",
      }));

    it("asks once in the dialog, then shows the same dialog's progress in place and ends with Done", async () => {
      mount();
      const user = userEvent.setup();
      let report!: (phases: Phase[]) => void;
      let finish!: () => void;
      const run = vi.fn(
        (tell: (phases: Phase[]) => void) =>
          new Promise<void>((resolve) => {
            report = tell;
            finish = resolve;
          }),
      );
      act(() => requestDrivenOperation(call, drive(run)));
      const dialog = await screen.findByRole("dialog", { name: "Install heinzel-crm" });
      expect(dialog).toHaveTextContent("Runs as code on this computer with your permissions.");
      expect(within(dialog).getByRole("button", { name: "Cancel" })).toHaveFocus();
      const row = within(dialog)
        .getAllByRole("button")
        .map((button) => button.textContent?.trim() || button.getAttribute("aria-label"));
      expect(row).toEqual(["Close", "Cancel", "Install"]);
      expect(run).not.toHaveBeenCalled();
      await user.click(within(dialog).getByRole("button", { name: "Install" }));
      expect(run).toHaveBeenCalledOnce();
      act(() => report(plan(["done", "running"])));
      const running = screen.getByRole("dialog", { name: "Installing heinzel-crm" });
      expect(running).toBe(dialog);
      expect(within(dialog).queryByRole("button", { name: "Cancel" })).not.toBeInTheDocument();
      expect(within(dialog).queryByRole("button", { name: "Close" })).not.toBeInTheDocument();
      expect(within(dialog).getByRole("button", { name: "Installing…" })).toBeDisabled();
      expect(within(dialog).getByText("Step 2 of 6: Step write")).toBeInTheDocument();
      expect(within(dialog).getByRole("progressbar")).toHaveAttribute("aria-valuetext", "Step 2 of 6");
      await user.keyboard("{Escape}");
      expect(screen.getByRole("dialog")).toBeInTheDocument();
      await act(async () => {
        report(plan(["done", "done", "done", "done", "done", "done"]));
        finish();
      });
      const done = await screen.findByRole("dialog", { name: "Installed heinzel-crm" });
      expect(within(done).getByRole("button", { name: "Done" })).toHaveFocus();
      await user.click(within(done).getByRole("button", { name: "Done" }));
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });

    it("needs the person's attention when hz has not come back, and keeps waiting on their word", async () => {
      mount();
      const user = userEvent.setup();
      const run = vi
        .fn<(report: (phases: Phase[]) => void) => Promise<unknown>>()
        .mockImplementationOnce(async (report) => {
          report(plan(["done", "done", "done", "warn"]));
          throw new NeedsAttention("hz has not come back yet.");
        })
        .mockImplementationOnce(async (report) => {
          report(plan(["done", "done", "done", "done", "done", "done"]));
        });
      act(() => requestDrivenOperation(call, drive(run)));
      await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Install" }));
      const dialog = await screen.findByRole("dialog");
      await within(dialog).findByText("hz has not come back yet.");
      expect(
        within(dialog)
          .getAllByRole("status")
          .some((status) => status.textContent?.includes("hz has not come back yet.")),
      ).toBe(true);
      expect(within(dialog).queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
      expect(within(dialog).getByRole("button", { name: "Keep waiting" })).toHaveFocus();
      await user.click(within(dialog).getByRole("button", { name: "Keep waiting" }));
      expect(await screen.findByRole("dialog", { name: "Installed heinzel-crm" })).toBeInTheDocument();
      expect(run).toHaveBeenCalledTimes(2);
    });

    it("names the failed step and offers Try again, which runs the same write again", async () => {
      mount();
      const user = userEvent.setup();
      const run = vi.fn(async (report: (phases: Phase[]) => void) => {
        report(plan(["done", "failed"]));
        throw new Error("Could not download heinzel-crm.");
      });
      act(() => requestDrivenOperation(call, drive(run)));
      await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Install" }));
      const dialog = await screen.findByRole("dialog");
      expect(await within(dialog).findByRole("alert")).toHaveTextContent("Could not download heinzel-crm.");
      expect(within(dialog).getByText(/Step write/)).toHaveTextContent("failed");
      await user.click(within(dialog).getByRole("button", { name: "Try again" }));
      expect(run).toHaveBeenCalledTimes(2);
      act(() => dismissOperation());
    });

    it("keeps recovery bound to its visible outcome and requires confirmation before running", async () => {
      const run = vi.fn(async () => undefined);
      const clear = vi.fn();
      const blocked = new OperationRecoveryRequired("Installation outcome unknown", {
        message: "Installation outcome unknown",
        help: "Check whether the operation finished.",
        action: "Resolve",
        confirm: "I checked",
        clear,
      });
      requestDrivenOperation(call, drive(run), blocked);
      const outcome = getRun();
      if (outcome.stage !== "failed") throw new Error("Expected a blocked installation");
      await startOperation(vi.fn());
      expect(run).not.toHaveBeenCalled();
      dismissOperation();
      requestDrivenOperation(call, drive(run), blocked);
      recoverOperation(outcome);
      expect(clear).not.toHaveBeenCalled();
      const current = getRun();
      if (current.stage !== "failed") throw new Error("Expected a blocked installation");
      recoverOperation(current);
      expect(clear).toHaveBeenCalledOnce();
      expect(getRun().stage).toBe("confirm");
      expect(run).not.toHaveBeenCalled();
    });
  });
});

describe("Show all for a shortened value", () => {
  it("reveals the full value, equal to the body that is sent", async () => {
    const value = `${"A".repeat(LONG_FORM_VALUE)}END`;
    const body = { text: "x", file_data: value };
    const call = {
      path: "/org/report",
      method: "POST",
      summary: "Send report",
      command: `hz report --text 'x' --file-data '${"A".repeat(200)}…' (2,004 characters)`,
      body,
    } as unknown as Parameters<typeof requestOperation>[0];
    const client = new QueryClient();
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <OperationDialog />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    act(() => void requestOperation(call));
    const dialog = await screen.findByRole("dialog");
    const summary = within(dialog).getByText("Show all");
    expect(summary.closest("details")).not.toHaveAttribute("open");
    await userEvent.click(summary);
    expect(summary.closest("details")).toHaveAttribute("open");
    const boxes = within(dialog).getAllByRole("textbox");
    expect(boxes).toHaveLength(1);
    const box = boxes[0] as HTMLTextAreaElement;
    expect(box).toHaveAttribute("readonly");
    // The sent body is the object the call carries; the shown value must equal it.
    expect(box.value).toBe(body.file_data);
    expect(box.value).toBe(value);
    dismissOperation();
  });
});

describe("A plugin's write asked in words", () => {
  const verdicts = {
    path: "/hm/approve-save",
    method: "POST",
    query: {},
    body: { batch: '[{"id":"a","verdict":"approve"}]' },
    command: `hz hm approve-save --batch '[{"id":"a","verdict":"approve"}]'`,
    summary: "Save the verdicts of the Approve view.",
    read_only: false,
    show_command: false,
    confirm: "Save your verdicts",
  } as const;

  it("asks its own question, says what it does and folds the command behind Show details", async () => {
    const { fetchMock } = liveStream();
    const { container } = mount();
    act(() => void requestOperation(verdicts));
    const dialog = await screen.findByRole("dialog", { name: "Save your verdicts" });
    expect(dialog).toHaveTextContent("Save the verdicts of the Approve view.");
    expect(dialog).not.toHaveTextContent("This changes something");
    expect(within(dialog).getByRole("button", { name: "Cancel" })).toHaveFocus();
    // The declared words name the committing button too.
    expect(within(dialog).getByRole("button", { name: "Save your verdicts" })).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Run it" })).not.toBeInTheDocument();
    const reveal = within(dialog).getByText("Show details");
    const details = reveal.closest("details");
    expect(details).not.toHaveAttribute("open");
    // Folded: in the page for a power user to open, but not shown.
    expect(within(dialog).getByText(verdicts.command)).not.toBeVisible();
    await userEvent.click(reveal);
    expect(details).toHaveAttribute("open");
    expect(within(dialog).getByText(verdicts.command)).toBeVisible();
    expect(fetchMock).not.toHaveBeenCalled();
    await expectAccessible(container);
    act(() => dismissOperation());
  });

  it("keeps today's dialog for an action that declares nothing", async () => {
    liveStream();
    mount();
    const { confirm: _confirm, ...plain } = { ...verdicts, show_command: true };
    act(() => void requestOperation(plain));
    const dialog = await screen.findByRole("dialog", { name: "Save the verdicts of the Approve view." });
    expect(dialog).toHaveTextContent("This changes something. It runs exactly this:");
    expect(within(dialog).getByText(verdicts.command)).toBeVisible();
    expect(within(dialog).queryByText("Show details")).not.toBeInTheDocument();
    act(() => dismissOperation());
  });

  it("titles a shown command with the declared question", async () => {
    liveStream();
    mount();
    act(() => void requestOperation({ ...verdicts, show_command: true }));
    const dialog = await screen.findByRole("dialog", { name: "Save your verdicts" });
    expect(within(dialog).getByText(verdicts.command)).toBeVisible();
    act(() => dismissOperation());
  });
});

describe("A page's summary for a write", () => {
  it("is shown as plain text under the headline, never as markup", async () => {
    liveStream();
    mount();
    const call = {
      path: "/hm/verdicts-save",
      method: "POST",
      query: {},
      body: { batch: "[]" },
      command: "hz hm verdicts-save --batch '[]'",
      summary: "Save the verdicts.",
      read_only: false,
      show_command: false,
      confirm: "Save 10 verdicts",
      confirm_detail: '<img src=x onerror="alert(1)"><b>7 approved</b>, 2 rejected',
    } as const;
    act(() => void requestOperation(call));
    const dialog = await screen.findByRole("dialog", { name: "Save 10 verdicts" });
    expect(within(dialog).getByText(call.confirm_detail)).toBeInTheDocument();
    expect(dialog.querySelector("img")).toBeNull();
    expect(dialog.querySelector("b")).toBeNull();
    act(() => dismissOperation());
  });
});

describe("A plugin view's write (ADR 0186)", () => {
  const verdicts = {
    path: "/example/verdicts-save",
    method: "POST",
    query: {},
    body: { batch: '[{"id":"a","verdict":"approve"},{"id":"b","verdict":"reject"}]', note: "Looks fine", urgent: true },
    command: `hz example verdicts-save --batch '[{"id":"a","verdict":"approve"},{"id":"b","verdict":"reject"}]'`,
    summary: "Save the verdicts.",
    read_only: false,
    show_command: true,
    confirm: "Save 2 verdicts",
  } as const;

  it("asks in plain words, labels what it sends and keeps the exact command behind a closed disclosure", async () => {
    const { fetchMock } = liveStream();
    const { container } = mount();
    act(() => void requestOperation(plainCall({ ...verdicts })));
    const dialog = await screen.findByRole("dialog", { name: "Save 2 verdicts" });
    expect(dialog).not.toHaveTextContent("This changes something");
    const values = within(dialog).getByTestId("operation-values");
    expect(values).toHaveTextContent("Batch2 items");
    expect(values).toHaveTextContent("NoteLooks fine");
    expect(values).toHaveTextContent("UrgentYes");
    expect(values).not.toHaveTextContent("verdict");
    const reveal = within(dialog).getByText("Show the exact command");
    const details = reveal.closest("details");
    expect(details).not.toHaveAttribute("open");
    expect(within(dialog).getByText(verdicts.command)).not.toBeVisible();
    await userEvent.click(reveal);
    expect(within(dialog).getByText(verdicts.command)).toBeVisible();
    expect(within(dialog).queryByRole("checkbox")).not.toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
    await expectAccessible(container);
    act(() => dismissOperation());
  });

  it("offers once to save on click from now on, checked, and remembers what the person chose", async () => {
    liveStream();
    const { container } = mount();
    const call = plainCall({ ...verdicts, consent: "offer" as const, consent_operation: "example:verdicts-save" });
    act(() => void requestOperation(call));
    const dialog = await screen.findByRole("dialog", { name: "Save 2 verdicts" });
    const box = within(dialog).getByRole("checkbox", { name: "Save on click from now on" });
    expect(box).toBeChecked();
    expect(box).toHaveAccessibleDescription(/without asking/);
    expect(saveOnClickChosen(call)).toBe(true);
    await userEvent.click(box);
    expect(saveOnClickChosen(call)).toBe(false);
    await expectAccessible(container);
    act(() => dismissOperation());
  });

  it("leaves every other write's dialog as it was", async () => {
    liveStream();
    mount();
    act(() => void requestOperation({ ...verdicts, consent: "offer" as const }));
    const dialog = await screen.findByRole("dialog", { name: "Save 2 verdicts" });
    expect(within(dialog).getByText(verdicts.command)).toBeVisible();
    expect(within(dialog).queryByText("Show the exact command")).not.toBeInTheDocument();
    expect(within(dialog).queryByRole("checkbox")).not.toBeInTheDocument();
    act(() => dismissOperation());
  });
});
