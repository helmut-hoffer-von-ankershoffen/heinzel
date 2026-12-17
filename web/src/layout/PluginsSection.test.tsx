import { execFileSync } from "node:child_process";
import { resolve } from "node:path";
import { onlineManager } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { OperationDialog } from "@/components/OperationDialog";
import { NeedsAttention } from "@/features/runtime/lifecycle/applySteps";
import { DAEMON_INSTALL, DAEMON_RESTART } from "@/lib/operationCalls";
import {
  getRun,
  requestDrivenOperation,
  requestOperation,
  resetOperationRun,
  startOperation,
  trackOperation,
} from "@/lib/operationRun";
import { expectAccessible } from "@/test/render";
import {
  CandidateDetails,
  installedGallerySpec,
  ModuleHeader,
  PluginGallery,
  PluginsSection,
  sourceLabel,
} from "./PluginsSection";

const PINNED = `heinzel-crm @ git+https://github.com/acme-example/heinzel-crm@${"b".repeat(40)}`;

// Use the acceptance harness's actual selectors against the real React dialogs, never hand-built dialog HTML.
const acceptanceDialogs: Record<string, Record<string, string>> = JSON.parse(
  execFileSync(
    "python3",
    [
      "-I",
      "-c",
      "import json,runpy,sys; h=runpy.run_path(sys.argv[1]); print(json.dumps({a:{s:h['plugin_dialog'](a,s) for s in ['confirm','running','done','failed']} for a in ['add','remove']}))",
      resolve("../scripts/acceptance/run_acceptance.py"),
    ],
    { encoding: "utf8", timeout: 5_000 },
  ),
);

const installed = {
  distribution: "heinzel-clock",
  version: "0.3.0",
  modules: ["clock"],
  name: "clock",
  summary: "What time it is for everyone on the team.",
  source_kind: "git" as const,
  source_url: "https://github.com/helmut-hoffer-von-ankershoffen/heinzel/tree/v0.3.0/plugins/heinzel-clock",
  revision: "abc",
  homepage: null,
  first_party: true,
  enabled: true,
  error: null,
  layers: [],
  capabilities: [],
  playbooks: [],
};

const candidate = {
  spec: "git+https://github.com/acme-example/heinzel-crm@v1.2.0",
  requirement: PINNED,
  distribution: "heinzel-crm",
  version: "1.2.0",
  summary: "CRM notes.",
  source: "git",
  url: "https://github.com/acme-example/heinzel-crm",
  publisher: "acme-example (Ada Example)",
  first_party: false,
  private: true,
  revision: "b".repeat(40),
  installed_version: null as string | null,
  warnings: ["It is named crm-tools, not heinzel-<name> as plugins are (ADR 0025)."],
  also: "",
};
let receiptCount = 0;
let confirmedStreamDelay = 0;
let restartDelay = 0;
let phaseEvents = "";

describe("plugin source labels", () => {
  it.each([
    ["https://github.com/helmut-hoffer-von-ankershoffen/heinzel/tree/main/plugins/heinzel-clock", null, "First-party"],
    ["https://github.com/HELMUT-HOFFER-VON-ANKERSHOFFEN/HEINZEL.git", null, "First-party"],
    [
      "https://github.com/helmut-hoffer-von-ankershoffen/heinzel-plugins/tree/main/plugins/heinzel-clock",
      null,
      "First-party",
    ],
    ["https://github.com/helmut-hoffer-von-ankershoffen/heinzel-plugins-fork", true, "Private"],
    ["https://github.com/helmut-hoffer-von-ankershoffen/heinzel-contrib", null, "Community"],
    ["https://github.com/helmut-hoffer-von-ankershoffen/heinzel-fork", true, "Private"],
    ["https://github.com/helmut-hoffer-von-ankershoffen/heinzel-acme", false, "Custom"],
    ["https://github.com/another-owner/heinzel", false, "Custom"],
    ["https://github.com.evil.example/helmut-hoffer-von-ankershoffen/heinzel", false, "Custom"],
    ["https://github.com:8443/helmut-hoffer-von-ankershoffen/heinzel", null, "source not reported yet"],
    [null, null, "source not reported yet"],
  ])("uses repository identity despite a stale legacy first-party flag: %s", (url, visibility, expected) => {
    expect(sourceLabel({ ...installed, source_url: url }, visibility)).toBe(expected);
  });

  it("labels the actual installed repository instead of a catalog match", () => {
    const plugin = {};
    expect(sourceLabel(plugin, true, "https://github.com/acme-example/private-fork")).toBe("Private");
    expect(sourceLabel(plugin, false, "https://github.com/acme-example/public-plugin")).toBe("Custom");
    expect(
      sourceLabel(
        plugin,
        true,
        "https://github.com/helmut-hoffer-von-ankershoffen/heinzel-contrib/tree/main/plugins/heinzel-weather",
      ),
    ).toBe("Community");
  });

  it("shows a local or fork install as what it is, not as the homepage in its metadata", () => {
    const homepage = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel-plugins";
    const installed_from = "/srv/example#subdirectory=plugins/heinzel-clock (commit 0123456)";
    const local = { ...installed, source_url: null, installed_from, homepage, first_party: false };
    render(<ModuleHeader title="Clock" plugin={local} version="0.3.0" onOpen={() => {}} />);
    expect(screen.getByRole("button", { name: "Local repository" })).toBeInTheDocument();
    expect(screen.getByText(/…\/example#subdirectory=plugins\/heinzel-clock \(commit 0123456\)/)).toBeInTheDocument();
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.queryByText("First-party")).toBeNull();
    expect(installedGallerySpec(local)).toBeNull();
    const fork = "ssh://example.test/acme-example/fork (commit 0123456)";
    expect(sourceLabel({ source_url: null, installed_from: fork, homepage }, null)).toBe("source not reported yet");
  });

  it("offers no link to open for a plugin installed from this machine", async () => {
    const local = { ...installed, source_url: null, installed_from: "/srv/example (commit 0123456)" };
    serve((url) => (url.pathname === "/api/system/plugin/list" ? { body: [local] } : base(url)));
    show();
    expect(await screen.findByText(/…\/example \(commit 0123456\)/)).toBeInTheDocument();
    expect(document.body.textContent).not.toContain("/srv/");
    expect(document.querySelector("a[href^='/srv']")).toBeNull();
    expect(screen.queryByRole("link", { name: /heinzel-clock/ })).toBeNull();
  });

  it("labels a repository on this machine as local, whatever its remote", () => {
    expect(sourceLabel({}, null, "/Users/ada/Code/heinzel-crm")).toBe("Local repository");
    expect(sourceLabel({}, null, "file:///Users/ada/Code/heinzel-crm")).toBe("Local repository");
    expect(sourceLabel({ source_url: "https://github.com/helmut-hoffer-von-ankershoffen/heinzel" }, null, "~/x")).toBe(
      "Local repository",
    );
  });

  it("does not infer community provenance from an unknown or missing source", () => {
    const plugin = {};
    expect(sourceLabel(plugin, null, null)).toBe("source not reported yet");
    expect(sourceLabel(plugin, null, "https://github.com/acme-example/heinzel-contrib")).toBe(
      "source not reported yet",
    );
  });

  it("uses the repository in a Settings header even when legacy metadata calls the plugin first-party", () => {
    render(
      <ModuleHeader
        title="Conditions"
        plugin={{
          ...installed,
          source_url:
            "https://github.com/helmut-hoffer-von-ankershoffen/heinzel-contrib/tree/main/plugins/heinzel-clock",
        }}
        version="0.3.0"
        onOpen={() => {}}
      />,
    );
    expect(screen.getByRole("button", { name: "Community" })).toBeInTheDocument();
    expect(screen.queryByText("First-party")).not.toBeInTheDocument();
  });
});

function change(action: string, done: boolean, extra: Record<string, unknown> = {}) {
  return {
    action,
    done,
    distribution: "heinzel-crm",
    candidate: action === "add" ? candidate : null,
    plugins: [installed],
    restart_required: done,
    next: [],
    ...extra,
  };
}

type Answer = (url: URL, request: Request) => { status?: number; body: unknown } | undefined;
let lifecycleReads = 0;

/** Answer the API by path and query, recording every request. */
function serve(answer: Answer) {
  const calls: Request[] = [];
  const receipts = new Map<string, typeof candidate>();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (request: Request) => {
      calls.push(request);
      const url = new URL(request.url);
      let found = answer(url, request);
      if (
        (url.pathname === "/api/system/plugin/add" || url.pathname === "/api/stream/system/plugin/add") &&
        !url.searchParams.has("confirm")
      ) {
        receiptCount += 1;
      }
      const receiptId = String(receiptCount).padStart(43, "0");
      if (url.pathname === "/api/system/plugin/operation" && !found) {
        const id = url.searchParams.get("operation_id") ?? receiptId;
        found = {
          body: {
            operation_id: id,
            status: "previewed",
            candidate: receipts.get(id) ?? candidate,
            result: null,
          },
        };
      }
      if (
        found &&
        (url.pathname === "/api/system/plugin/add" || url.pathname === "/api/stream/system/plugin/add") &&
        typeof found.body === "object" &&
        found.body !== null
      ) {
        const body = found.body as Record<string, unknown>;
        const id =
          url.searchParams.get("confirm") === "true" ? (url.searchParams.get("operation_id") ?? receiptId) : receiptId;
        const proposed = body.candidate;
        if (typeof proposed === "object" && proposed !== null && !url.searchParams.has("confirm"))
          receipts.set(id, proposed as typeof candidate);
        found = {
          ...found,
          body: {
            ...body,
            ...(!url.searchParams.has("confirm") ? { operation_id: id } : {}),
            ...(url.searchParams.get("confirm") === "true"
              ? { operation_id: url.searchParams.get("operation_id") }
              : {}),
          },
        };
      }
      if (!found) return Response.json({ error: `no answer for ${url.pathname}` }, { status: 404 });
      if (url.pathname === "/api/restart" && restartDelay > 0)
        await new Promise((resolve, reject) => {
          const timer = setTimeout(resolve, restartDelay);
          request.signal.addEventListener("abort", () => {
            clearTimeout(timer);
            reject(new DOMException("aborted", "AbortError"));
          });
        });
      if (url.pathname.startsWith("/api/stream/")) {
        const text = url.pathname.endsWith("/remove") ? "Removing heinzel-clock" : "Adding plugin heinzel-crm";
        const task = `event: task\ndata: ${JSON.stringify({ text })}\n\n`;
        const result = `event: result\ndata: ${JSON.stringify({ data: found.body })}\n\n`;
        if (
          confirmedStreamDelay > 0 &&
          (url.searchParams.get("confirm") === "true" || url.pathname === "/api/stream/system/plugin/remove")
        ) {
          let timer: ReturnType<typeof setTimeout> | undefined;
          return new Response(
            new ReadableStream<Uint8Array>({
              start(controller) {
                const encoder = new TextEncoder();
                controller.enqueue(encoder.encode(task));
                if (url.searchParams.get("confirm") === "true") controller.enqueue(encoder.encode(phaseEvents));
                timer = setTimeout(() => {
                  controller.enqueue(encoder.encode(result));
                  controller.close();
                }, confirmedStreamDelay);
              },
              cancel() {
                clearTimeout(timer);
              },
            }),
            { status: found.status ?? 200, headers: { "Content-Type": "text/event-stream" } },
          );
        }
        const events = [task, url.searchParams.get("confirm") === "true" ? phaseEvents : "", result].join("");
        return new Response(events, { status: found.status ?? 200, headers: { "Content-Type": "text/event-stream" } });
      }
      return Response.json(found.body, { status: found.status ?? 200 });
    }),
  );
  return calls;
}

function base(url: URL): { status?: number; body: unknown } | undefined {
  switch (url.pathname) {
    case "/api/lifecycle":
      lifecycleReads += 1;
      return { body: { instance: lifecycleReads === 1 ? "old" : "new", version: "0.3.0", restartable: true } };
    case "/api/lifecycle/verify":
      return { body: { instance: "new", version: "0.3.0", matches: true, mismatched: [] } };
    case "/api/system/plugin/list":
      return { body: [installed] };
    case "/api/system/plugin/search":
      return { body: { plugins: [], warnings: [] } };
    case "/api/system/plugin/showcase":
      return { body: { screenshots: [], soundscapes: [] } };
    case "/api/restart":
      return { status: 202, body: { restarting: true, instance: "old", message: "Restarting" } };
    case "/api/system/info":
      return { body: { version: "0.3.0" } };
    default:
      return undefined;
  }
}

function seedAcknowledgedRestart(operationId: string) {
  sessionStorage.setItem("hz.plugin-add-operation.v1", operationId);
  sessionStorage.setItem(
    "hz.plugin-add-restart.v1",
    JSON.stringify({
      operation_id: operationId,
      acknowledged: true,
      observation: { retired: ["old"], version: "0.9.23", settings: [] },
    }),
  );
}

function serveFailedVerification(operationId: string) {
  let verifies = 0;
  const calls = serve((url) => {
    if (url.pathname === "/api/system/plugin/operation")
      return { body: { operation_id: operationId, status: "completed", candidate, result: change("add", true) } };
    if (url.pathname === "/api/lifecycle")
      return { body: { instance: "replacement", version: "0.9.23", restartable: true } };
    if (url.pathname === "/api/lifecycle/verify")
      return ++verifies === 1
        ? { status: 403, body: { error: "verification failed" } }
        : { body: { instance: "replacement", version: "0.9.23", matches: true, mismatched: [] } };
    return base(url);
  });
  return { calls, verifies: () => verifies };
}

function serveDiscoverInstall(withOther: boolean, needsRestart: boolean) {
  let done = false;
  const crm = { ...installed, distribution: "heinzel-crm", name: "crm", version: "1.2.0", summary: "CRM notes." };
  const discovered = {
    name: "heinzel-crm",
    short_name: "crm",
    description: "CRM notes.",
    source: "github",
    install_spec: candidate.spec,
    installed: false,
    community: true,
  };
  const other = {
    name: "heinzel-other",
    short_name: "other",
    description: "Another plugin.",
    source: "github",
    install_spec: "heinzel-other",
    installed: false,
    community: true,
  };
  return serve((url) => {
    if (url.pathname === "/api/system/plugin/list") return { body: done ? [installed, crm] : [installed] };
    if (url.pathname === "/api/system/plugin/search")
      return { body: { plugins: withOther ? [discovered, other] : [discovered], warnings: [] } };
    if (url.pathname === "/api/system/plugin/add" || url.pathname === "/api/stream/system/plugin/add") {
      done = url.searchParams.get("confirm") === "true";
      const extra = { plugins: done ? [installed, crm] : [installed] };
      return { body: change("add", done, needsRestart ? extra : { ...extra, restart_required: false }) };
    }
    return base(url);
  });
}

function show(props: Parameters<typeof PluginsSection>[0] = {}) {
  sessionStorage.setItem("hz.token", "test-token");
  return render(
    <Providers client={queryClient()}>
      <PluginsSection {...props} />
      <OperationDialog />
    </Providers>,
  );
}

/** The one operation dialog, by its title. */
const dialog = (name: RegExp) => screen.findByRole("dialog", { name });

/** Choose `action` in the dialog titled `name`: the one confirmation a plugin change asks. */
async function choose(user: ReturnType<typeof userEvent.setup>, name: RegExp, action: string) {
  await user.click(within(await dialog(name)).getByRole("button", { name: action }));
}

/** No inline confirmation and no second restart question ever renders. */
function expectNoOldConfirmation() {
  expect(screen.queryByRole("group", { name: /Install this plugin/ })).toBeNull();
  expect(document.querySelector("[data-plugin-confirm]")).toBeNull();
  expect(screen.queryByText(/Restart and apply/)).toBeNull();
  expect(screen.queryByText(/Restart the server to apply/)).toBeNull();
}

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  sessionStorage.clear();
  receiptCount = 0;
  confirmedStreamDelay = 0;
  restartDelay = 0;
  phaseEvents = "";
  lifecycleReads = 0;
});
afterEach(() => vi.unstubAllGlobals());

describe("PluginsSection", () => {
  it("recovers an acknowledged restart on remount after closing failed verification", async () => {
    const operationId = "acknowledged-restart";
    const key = "hz.plugin-add-restart.v1";
    seedAcknowledgedRestart(operationId);
    const { calls, verifies } = serveFailedVerification(operationId);
    const reload = vi.fn();
    const first = show({ reload, restartInterval: 1 });
    const failed = await dialog(/Installing heinzel-crm/);
    const user = userEvent.setup();
    await within(failed).findByRole("button", { name: "Try again" });
    const close = within(failed).getAllByRole("button", { name: "Close" }).at(-1);
    if (!close) throw new Error("Missing Close button");
    await user.click(close);
    expect(getRun().stage).toBe("idle");
    expect(sessionStorage.getItem(key)).not.toBeNull();
    first.unmount();

    show({ reload, restartInterval: 1 });
    await waitFor(() =>
      expect(calls.filter((request) => new URL(request.url).pathname === "/api/system/plugin/operation")).toHaveLength(
        2,
      ),
    );
    await waitFor(() => expect(verifies()).toBe(2), {
      timeout: 1000,
      onTimeout: (error) => error,
    });
    expect(reload).toHaveBeenCalledOnce();
    expect(calls.filter((request) => new URL(request.url).pathname === "/api/restart")).toHaveLength(0);
  });
  it("does not reopen an admitted restored receipt when Settings remounts and it is cancelled", async () => {
    const operationId = "previous-operation";
    sessionStorage.setItem("hz.token", "test-token");
    sessionStorage.setItem("hz.plugin-add-operation.v1", operationId);
    const calls = serve((url) => {
      if (url.pathname === "/api/system/plugin/operation")
        return { body: { operation_id: operationId, status: "completed", candidate, result: change("add", true) } };
      return base(url);
    });
    const first = show();
    await dialog(/Install heinzel-crm/);
    const originalRun = getRun();
    first.unmount();
    show();
    await waitFor(() =>
      expect(calls.filter((request) => new URL(request.url).pathname === "/api/system/plugin/operation")).toHaveLength(
        2,
      ),
    );
    expect(getRun()).toBe(originalRun);
    const user = userEvent.setup();
    await user.click(within(await dialog(/Install heinzel-crm/)).getByRole("button", { name: "Cancel" }));
    expect(getRun().stage).toBe("idle");
    expect(screen.queryByRole("dialog", { name: /Install heinzel-crm/ })).not.toBeInTheDocument();
    expect(sessionStorage.getItem("hz.plugin-add-operation.v1")).toBe(operationId);
  });
  it("does not reopen when cancellation precedes the remounted receipt response", async () => {
    const operationId = "previous-operation";
    sessionStorage.setItem("hz.plugin-add-operation.v1", operationId);
    const calls = serve((url) => {
      if (url.pathname === "/api/system/plugin/operation")
        return { body: { operation_id: operationId, status: "completed", candidate, result: change("add", true) } };
      return base(url);
    });
    const first = show();
    await dialog(/Install heinzel-crm/);
    first.unmount();
    const fetchReceipt = globalThis.fetch;
    let releaseReceipt!: () => void;
    const receiptReady = new Promise<void>((resolve) => {
      releaseReceipt = resolve;
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(async (request: Request) => {
        if (new URL(request.url).pathname === "/api/system/plugin/operation") await receiptReady;
        return fetchReceipt(request);
      }),
    );
    show();
    const user = userEvent.setup();
    await user.click(within(await dialog(/Install heinzel-crm/)).getByRole("button", { name: "Cancel" }));
    releaseReceipt();
    await waitFor(() =>
      expect(calls.filter((request) => new URL(request.url).pathname === "/api/system/plugin/operation")).toHaveLength(
        2,
      ),
    );
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.queryByRole("dialog", { name: /Install heinzel-crm/ })).not.toBeInTheDocument();
    expect(sessionStorage.getItem("hz.plugin-add-operation.v1")).toBe(operationId);
  });
  it.each(["done", "attention"])("keeps a saved check until an unrelated %s result is closed", async (stage) => {
    const calls = serve((url) => {
      if (url.pathname === "/api/system/plugin/list") return { body: [] };
      return base(url);
    });
    sessionStorage.setItem("hz.token", "test-token");
    if (stage === "done") {
      await act(async () => {
        await trackOperation(DAEMON_INSTALL, async () => ({ installed: true }));
      });
    } else {
      act(() =>
        requestDrivenOperation(DAEMON_INSTALL, {
          consent: [],
          runningTitle: "Installing",
          doneTitle: "Installed",
          running: "Installing",
          action: "Install",
          run: async () => {
            throw new NeedsAttention("Still waiting");
          },
        }),
      );
      await act(async () => {
        await startOperation(() => {});
      });
    }
    expect(getRun().stage).toBe(stage);
    const key = "hz.plugin-operation.v1";
    const saved = JSON.stringify({ pending: { action: "remove", name: "heinzel-clock" }, phases: [] });
    sessionStorage.setItem(key, saved);
    show();
    expect(sessionStorage.getItem(key)).toBe(saved);
    expect(getRun().stage).toBe(stage);
    if (stage === "attention") {
      await userEvent.setup().click(await screen.findByRole("button", { name: "Keep waiting" }));
      await waitFor(() => expect(getRun().stage).toBe("attention"));
      expect(sessionStorage.getItem(key)).toBe(saved);
    }
    await waitFor(() =>
      expect(calls.filter((request) => new URL(request.url).pathname === "/api/system/plugin/list")).toHaveLength(1),
    );
    const beforeClose = 1;
    const closeButtons = await screen.findAllByRole("button", { name: stage === "done" ? "Done" : "Close" });
    const closeButton = closeButtons[closeButtons.length - 1];
    if (!closeButton) throw new Error("Missing close button");
    await userEvent.setup().click(closeButton);
    await waitFor(() => expect(sessionStorage.getItem(key)).toBeNull());
    expect(await screen.findByRole("dialog", { name: /Removed heinzel-clock/ })).toBeInTheDocument();
    expect(calls.filter((request) => new URL(request.url).pathname === "/api/system/plugin/list")).toHaveLength(
      beforeClose + 1,
    );
  });
  it("preserves a saved final check until an unconfirmed restart is closed", async () => {
    const calls = serve((url) => {
      if (url.pathname === "/api/stream/system/daemon/restart") throw new Error("connection lost");
      if (url.pathname === "/api/system/plugin/list") return { body: [] };
      return base(url);
    });
    sessionStorage.setItem("hz.token", "test-token");
    await act(async () => {
      requestOperation(DAEMON_RESTART);
      await startOperation(() => {});
    });
    expect(getRun()).toMatchObject({ stage: "failed", outcomeUnknown: true });
    const key = "hz.plugin-operation.v1";
    const saved = JSON.stringify({ pending: { action: "remove", name: "heinzel-clock" }, phases: [] });
    sessionStorage.setItem(key, saved);
    show();
    expect(await screen.findByRole("alert")).toHaveTextContent("Restart unconfirmed");
    expect(sessionStorage.getItem(key)).toBe(saved);

    await userEvent.setup().click(screen.getByRole("button", { name: "Close" }));
    await waitFor(() => expect(sessionStorage.getItem(key)).toBeNull());
    expect(await screen.findByRole("dialog", { name: /Removed heinzel-clock/ })).toBeInTheDocument();
    expect(
      calls.filter((request) => new URL(request.url).pathname === "/api/stream/system/daemon/restart"),
    ).toHaveLength(1);
  });
  it.each(["/Users/ada/Code/heinzel-crm", "file:///Users/ada/Code/heinzel-crm"])(
    "shows a local repository %s as plain text, with no link and no crash",
    (url) => {
      render(<CandidateDetails candidate={{ ...candidate, source: "git", url, private: null }} />);
      expect(screen.getByText(/Users\/ada\/Code\/heinzel-crm/)).toBeInTheDocument();
      expect(screen.getAllByText(/Local repository/).length).toBeGreaterThan(0);
      expect(screen.queryByText(/source not reported yet/)).toBeNull();
      expect(screen.queryByRole("link", { name: /heinzel-crm/ })).toBeNull();
      expect(document.querySelector("a[href^='file:']")).toBeNull();
    },
  );

  it("says outright which installed version a plugin replaces, without opening the details", () => {
    render(<CandidateDetails candidate={{ ...candidate, source: "git", installed_version: "0.9.3" }} />);
    const line = screen.getByText(/Replaces 0\.9\.3/);
    expect(line.closest("details")).toBeNull();
  });

  it("says before it starts which plugins it installs with this one", () => {
    const also = "heinzel-crm also needs heinzel-github; installing it too.";
    render(<CandidateDetails candidate={{ ...candidate, source: "git", also }} />);
    expect(screen.getByTestId("plugin-also").textContent).toBe(also);
    expect(screen.getByText(also).closest("details")).toBeNull();
  });

  it("lists the plugins it also installs, with versions, and nothing for a plugin alone", () => {
    const need = { required: true, needed_by: "x", install: "acme", detail: "", with_it: true };
    const needs = [
      {
        ...need,
        distribution: "heinzel-acme",
        requirement: "heinzel-acme @ git+x",
        state: "install" as const,
        version: "0.2.0",
      },
      {
        ...need,
        distribution: "heinzel-acme-payments",
        requirement: "p @ git+x",
        state: "install" as const,
        version: null,
      },
      {
        ...need,
        distribution: "heinzel-google",
        requirement: "heinzel-google",
        state: "offered" as const,
        required: false,
      },
    ];
    const { unmount } = render(
      <CandidateDetails
        candidate={{ ...candidate, source: "git", needs, also: "x also needs heinzel-acme; installing it too." }}
      />,
    );
    const list = screen.getByTestId("plugin-also-installs");
    expect(screen.getByTestId("plugin-also")).toHaveTextContent("also needs heinzel-acme; installing it too.");
    expect(list).toHaveTextContent("heinzel-acme 0.2.0");
    expect(list).toHaveTextContent("heinzel-acme-payments");
    expect(list).not.toHaveTextContent("heinzel-google");
    unmount();
    render(<CandidateDetails candidate={{ ...candidate, source: "git", needs: [] }} />);
    expect(screen.queryByTestId("plugin-also")).toBeNull();
  });

  it("does not call an uncompleted backend reply an installed plugin or restart the server", async () => {
    const calls = serve((url) =>
      url.pathname === "/api/system/plugin/add" || url.pathname === "/api/stream/system/plugin/add"
        ? { body: change("add", false) }
        : base(url),
    );
    const user = userEvent.setup();
    const reload = vi.fn();
    show({ reload, restartInterval: 1 });
    await user.click(screen.getByRole("button", { name: "Add" }));
    await user.type(screen.getByLabelText(/A plugin's name/), candidate.spec);
    await user.click(screen.getByRole("button", { name: "Install" }));
    await choose(user, /Install heinzel-crm/, "Install");
    expect(
      (await screen.findAllByRole("alert")).some((alert) =>
        alert.textContent?.includes("cannot confirm how this installation ended"),
      ),
    ).toBe(true);
    expect(screen.queryByRole("button", { name: "Remove heinzel-crm" })).not.toBeInTheDocument();
    expect(calls.filter((request) => new URL(request.url).pathname === "/api/restart")).toHaveLength(0);
    expect(await screen.findByRole("button", { name: "Resolve after checking" })).toBeInTheDocument();
    expect(calls.filter((request) => new URL(request.url).searchParams.get("confirm") === "true")).toHaveLength(1);
  });

  it("reconciles a completed server receipt after reload without replaying the install", async () => {
    const operationId = "z".repeat(43);
    const result = change("add", true, { operation_id: operationId });
    const calls = serve((url) =>
      url.pathname === "/api/system/plugin/operation"
        ? { body: { operation_id: operationId, status: "completed", candidate, result } }
        : base(url),
    );
    sessionStorage.setItem("hz.plugin-add-operation.v1", operationId);
    const reload = vi.fn();
    const user = userEvent.setup();
    show({ reload, restartInterval: 1 });

    await choose(user, /Install heinzel-crm/, "Install");
    await waitFor(() => expect(reload).toHaveBeenCalledOnce());

    expect(calls.filter((request) => new URL(request.url).pathname === "/api/stream/system/plugin/add")).toHaveLength(
      0,
    );
    expect(sessionStorage.getItem("hz.plugin-add-operation.v1")).toBeNull();
    expect(
      calls.filter((request) => new URL(request.url).pathname === "/api/system/plugin/operation").length,
    ).toBeGreaterThan(0);
  });

  it.each([false, true])("waits for the daemon before sending the same install receipt (cancel=%s)", async (cancel) => {
    const operationId = "1".padStart(43, "0");
    let busy = true;
    const calls = serve((url) => {
      if (url.pathname === "/api/system/plugin/operation") {
        return { body: { operation_id: operationId, status: "previewed", candidate, lifecycle_busy: busy } };
      }
      if (url.pathname === "/api/system/plugin/add") return { body: change("add", false) };
      if (url.pathname === "/api/stream/system/plugin/add") return { body: change("add", true) };
      return base(url);
    });
    const writes = () => calls.filter((request) => new URL(request.url).pathname === "/api/stream/system/plugin/add");
    const reload = vi.fn();
    const user = userEvent.setup();
    show({ reload, restartInterval: 1 });
    await user.click(screen.getByRole("button", { name: "Add" }));
    await user.type(screen.getByLabelText(/A plugin's name/), candidate.spec);
    await user.click(screen.getByRole("button", { name: "Install" }));
    await choose(user, /Install heinzel-crm/, "Install");

    const running = await dialog(/Installing heinzel-crm/);
    expect(running).toHaveAttribute("open");
    await within(running).findByText("Waiting for the background service or another change to finish");
    expect(writes()).toHaveLength(0);
    if (cancel) {
      await user.click(within(running).getByRole("button", { name: "Cancel" }));
      busy = false;
      await waitFor(() => expect(getRun().stage).toBe("idle"), { timeout: 2000 });
      expect(writes()).toHaveLength(0);
      expect(sessionStorage.getItem("hz.plugin-add-operation.v1")).toBeNull();
      return;
    }
    busy = false;
    await waitFor(() => expect(reload).toHaveBeenCalledOnce(), { timeout: 2000 });
    expect(writes().map((request) => new URL(request.url).searchParams.get("operation_id"))).toEqual([operationId]);
  });

  it("checks the server receipt after losing the stream result and restarts without posting the install again", async () => {
    let writes = 0;
    const calls = serve((url) => {
      if (url.pathname === "/api/system/plugin/add") return { body: change("add", false) };
      if (url.pathname === "/api/stream/system/plugin/add") {
        writes += 1;
        throw new Error("stream lost");
      }
      if (url.pathname === "/api/system/plugin/operation" && writes) {
        const operation_id = url.searchParams.get("operation_id");
        return {
          body: { operation_id, status: "completed", candidate, result: change("add", true, { operation_id }) },
        };
      }
      return base(url);
    });
    const reload = vi.fn();
    const user = userEvent.setup();
    show({ reload, restartInterval: 1 });
    await user.click(screen.getByRole("button", { name: "Add" }));
    await user.type(screen.getByLabelText(/A plugin's name/), candidate.spec);
    await user.click(screen.getByRole("button", { name: "Install" }));
    await choose(user, /Install heinzel-crm/, "Install");
    await waitFor(() => expect(reload).toHaveBeenCalledOnce());
    expect(writes).toBe(1);
    expect(calls.filter((request) => new URL(request.url).pathname === "/api/restart")).toHaveLength(1);
  });

  it.each(["unknown", "unavailable"])("never repeats a lost install when its receipt is %s", async (outcome) => {
    let writes = 0;
    const calls = serve((url) => {
      if (url.pathname === "/api/system/plugin/add") return { body: change("add", false) };
      if (url.pathname === "/api/stream/system/plugin/add") {
        writes += 1;
        throw new Error("stream lost");
      }
      if (url.pathname === "/api/system/plugin/operation" && writes) {
        if (outcome === "unavailable") return { status: 503, body: { error: "receipt unavailable" } };
        return { body: { operation_id: url.searchParams.get("operation_id"), status: "unknown", candidate } };
      }
      return base(url);
    });
    const user = userEvent.setup();
    show({ reload: vi.fn(), restartInterval: 1 });
    await user.click(screen.getByRole("button", { name: "Add" }));
    await user.type(screen.getByLabelText(/A plugin's name/), candidate.spec);
    await user.click(screen.getByRole("button", { name: "Install" }));
    await choose(user, /Install heinzel-crm/, "Install");
    expect(await screen.findAllByText("stream lost")).not.toHaveLength(0);
    await choose(user, /Installing heinzel-crm/, "Try again");
    expect(await screen.findAllByText(/The request result is unknown/)).not.toHaveLength(0);
    expect(writes).toBe(1);
    expect(calls.filter((request) => new URL(request.url).pathname === "/api/restart")).toHaveLength(0);
    await user.click(
      within(await dialog(/Installing heinzel-crm/))
        .getAllByRole("button", { name: "Close" })
        .at(-1) as HTMLElement,
    );
    expect(await screen.findAllByRole("button", { name: "Resolve after checking" })).not.toHaveLength(0);
  });

  it("shows a server-confirmed running receipt after reload without offering another install request", async () => {
    const operationId = "y".repeat(43);
    const calls = serve((url) =>
      url.pathname === "/api/system/plugin/operation"
        ? { body: { operation_id: operationId, status: "running", candidate, result: null } }
        : base(url),
    );
    sessionStorage.setItem("hz.plugin-add-operation.v1", operationId);
    show();

    expect(await screen.findByText(/server is still working on this installation/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Restart and apply" })).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Install" })).not.toBeInTheDocument();
    expect(calls.filter((request) => new URL(request.url).pathname === "/api/stream/system/plugin/add")).toHaveLength(
      0,
    );
  });

  it("moves a completed install to Installed and reconciles a stale Discover snapshot without restarting", async () => {
    const calls = serveDiscoverInstall(false, false);
    const reload = vi.fn();
    const user = userEvent.setup();
    show({ reload });
    await user.click(screen.getByRole("tab", { name: "Discover" }));
    await user.click(await screen.findByRole("button", { name: "Install" }));
    await choose(user, /Install heinzel-crm/, "Install");
    await choose(user, /Installed heinzel-crm/, "Done");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(await screen.findByText("CRM", { exact: true })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Installed" })).toHaveAttribute("aria-selected", "true");
    expect(
      within(screen.getByText("CRM", { exact: true }).closest("li") as HTMLElement).getByText("v1.2.0"),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "Discover" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Install" })).not.toBeInTheDocument());
    const inventory = calls.filter((call) => new URL(call.url).pathname === "/api/system/plugin/list");
    expect(inventory.every((call) => new URL(call.url).searchParams.get("fresh") === "true")).toBe(true);
    expect(calls.filter((call) => new URL(call.url).pathname === "/api/restart")).toHaveLength(0);
    expect(reload).not.toHaveBeenCalled();
  });

  it("shows a confirmed install's real steps, each plugin it needs among them, in the operation dialog", async () => {
    const phase = (id: string, label: string, state: string, detail?: string) =>
      `event: phase\ndata: ${JSON.stringify({ id, label, state, ...(detail ? { detail } : {}) })}\n\n`;
    phaseEvents = [
      phase("install", "Installing heinzel-crm", "pending"),
      phase("install", "Installing heinzel-crm", "done"),
      phase("verify", "Checking the plugin installation", "done"),
      phase("needs:heinzel-auth", "Plugin heinzel-auth, which heinzel-crm needs", "done", "Installed with it: 1.0.0"),
      phase("record", "Recording the add", "done"),
    ].join("");
    let done = false;
    const crm = { ...installed, distribution: "heinzel-crm", name: "crm", version: "1.2.0", summary: "CRM notes." };
    serve((url) => {
      // The final check reads the list fresh: the confirmed install is in it.
      if (url.pathname === "/api/system/plugin/list") return { body: done ? [installed, crm] : [installed] };
      if (url.pathname === "/api/system/plugin/add" || url.pathname === "/api/stream/system/plugin/add") {
        done = url.searchParams.get("confirm") === "true";
        return {
          body: change("add", done, { plugins: done ? [installed, crm] : [installed], restart_required: false }),
        };
      }
      return base(url);
    });
    const user = userEvent.setup();
    show();
    await user.click(screen.getByRole("button", { name: "Add" }));
    await user.type(screen.getByLabelText(/A plugin's name/), candidate.spec);
    await user.click(screen.getByRole("button", { name: "Install" }));
    await choose(user, /Install heinzel-crm/, "Install");
    await waitFor(() => expect(getRun().stage).toBe("done"));
    const run = getRun();
    if (run.stage !== "done") throw new Error("not done");
    expect(run.call.path).toBe("/system/plugin/add");
    // The plan is fixed before it starts; the server's own steps (its check, each plugin it needs) are the write's
    // detail. The install took effect without a restart, so restarting, waiting and reloading were not needed.
    expect(run.phases.map(({ id, state }) => [id, state])).toEqual([
      ["preserve", "done"],
      ["write", "done"],
      ["restart", "skipped"],
      ["wait", "skipped"],
      ["reload", "skipped"],
      ["check", "done"],
    ]);
    expect(run.phases[1]?.label).toBe("Installing heinzel-crm");
    expect(run.phases[1]?.detail).toBe(
      "Checked · Plugin heinzel-auth, which heinzel-crm needs: Installed with it: 1.0.0",
    );
    const shown = await dialog(/Installed heinzel-crm/);
    expect(
      within(shown).getByText(/Plugin heinzel-auth, which heinzel-crm needs: Installed with it: 1\.0\.0/),
    ).toBeInTheDocument();
  });

  it("restarts once and reloads after a Discover install whose row leaves the list", async () => {
    const calls = serveDiscoverInstall(true, true);
    // The restart request takes a moment, as over a real connection, while the installed row leaves Discover.
    restartDelay = 50;
    const reload = vi.fn();
    const user = userEvent.setup();
    show({ reload, restartInterval: 1 });
    await user.click(screen.getByRole("tab", { name: "Discover" }));
    await user.click((await screen.findAllByRole("button", { name: "Install" }))[0] as HTMLElement);
    await choose(user, /Install heinzel-crm/, "Install");
    await waitFor(() => expect(reload).toHaveBeenCalledOnce());
    expect(screen.queryByText(/may already be restarting/)).not.toBeInTheDocument();
    expect(calls.filter((call) => new URL(call.url).pathname === "/api/restart")).toHaveLength(1);
    expect(calls.filter((call) => new URL(call.url).searchParams.get("confirm") === "true")).toHaveLength(1);
  });

  it("keeps the installation result visible after a refused restart and never replays the confirmed add", async () => {
    let installedNow = false;
    const crm = { ...installed, distribution: "heinzel-crm", name: "crm", summary: "CRM notes." };
    const calls = serve((url) => {
      if (url.pathname === "/api/system/plugin/list") return { body: installedNow ? [installed, crm] : [installed] };
      if (url.pathname === "/api/restart") return { status: 400, body: { error: "Restart refused fixture" } };
      if (url.pathname === "/api/system/plugin/operation") {
        const operationId = url.searchParams.get("operation_id") ?? "";
        return {
          body: {
            operation_id: operationId,
            status: installedNow ? "completed" : "previewed",
            candidate,
            result: installedNow ? change("add", true, { operation_id: operationId }) : null,
          },
        };
      }
      if (url.pathname === "/api/system/plugin/add" || url.pathname === "/api/stream/system/plugin/add") {
        installedNow = url.searchParams.get("confirm") === "true";
        return { body: change("add", installedNow, { plugins: installedNow ? [installed, crm] : [installed] }) };
      }
      return base(url);
    });
    const user = userEvent.setup();
    const reload = vi.fn();
    const view = show({ reload, restartInterval: 1 });
    await user.click(screen.getByRole("button", { name: "Add" }));
    await user.type(screen.getByLabelText(/A plugin's name/), candidate.spec);
    await user.click(screen.getByRole("button", { name: "Install" }));
    await choose(user, /Install heinzel-crm/, "Install");
    const failed = await dialog(/Installing heinzel-crm/);
    expect(await within(failed).findByRole("alert")).toHaveTextContent("Restart refused fixture");
    expect(screen.getByText("CRM", { exact: true })).toBeInTheDocument();
    // Trying again observes the kept restart; it never offers the install itself again.
    expect(within(failed).getByRole("button", { name: "Try again" })).toBeInTheDocument();
    expect(within(failed).queryByRole("button", { name: "Install" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Restart and apply" })).not.toBeInTheDocument();
    expect(calls.filter((call) => new URL(call.url).searchParams.get("confirm") === "true")).toHaveLength(1);
    expect(calls.filter((call) => new URL(call.url).pathname === "/api/restart")).toHaveLength(1);

    const savedRestart = JSON.parse(sessionStorage.getItem("hz.plugin-add-restart.v1") ?? "null");
    expect(savedRestart.observation.retired).toContain("old");
    expect(savedRestart.acknowledged).toBe(false);
    view.unmount();
    // A reload starts with no run in memory; only what the tab stored survives it.
    resetOperationRun();
    show({ reload, restartInterval: 1 });
    expect(await screen.findByRole("alert")).toHaveTextContent("can’t verify the previous installation or restart");
    expect(screen.queryByRole("button", { name: "Restart and apply" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Check again" })).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(reload).not.toHaveBeenCalled();
    expect(calls.filter((call) => new URL(call.url).pathname === "/api/restart")).toHaveLength(1);
    expect(calls.filter((call) => new URL(call.url).searchParams.get("confirm") === "true")).toHaveLength(1);
  });

  it("retains an unobserved completed receipt while an unconfirmed restart is open", async () => {
    const operationId = "previous-operation";
    sessionStorage.setItem("hz.token", "test-token");
    await act(async () => {
      await trackOperation(DAEMON_RESTART, async () => null);
    });
    sessionStorage.setItem("hz.plugin-add-operation.v1", operationId);
    const calls = serve((url) => {
      if (url.pathname === "/api/system/plugin/operation")
        return { body: { operation_id: operationId, status: "completed", candidate, result: change("add", true) } };
      return base(url);
    });
    show();
    await waitFor(() =>
      expect(calls.some((request) => new URL(request.url).pathname === "/api/system/plugin/operation")).toBe(true),
    );
    const restart = getRun();
    expect(restart.stage).toBe("done");
    expect(restart.stage !== "idle" && restart.call).toEqual(DAEMON_RESTART);
    expect(screen.queryByRole("button", { name: "Install" })).not.toBeInTheDocument();
    const close = await screen.findAllByRole("button", { name: "Done" });
    await userEvent.setup().click(close[close.length - 1] as HTMLElement);
    const prompt = await dialog(/Install heinzel-crm/);
    expect(within(prompt).getByRole("button", { name: "Install" })).toBeInTheDocument();
    expect(calls.filter((request) => new URL(request.url).pathname === "/api/restart")).toHaveLength(0);
    expect(calls.filter((request) => new URL(request.url).searchParams.get("confirm") === "true")).toHaveLength(0);
    await userEvent.setup().click(within(prompt).getByRole("button", { name: "Cancel" }));
    sessionStorage.removeItem("hz.plugin-add-operation.v1");
    act(() => resetOperationRun());
  });

  it("restores a confirmed restart receipt and skips every retiring instance", async () => {
    const operationId = "previous-operation";
    sessionStorage.setItem("hz.plugin-add-operation.v1", operationId);
    sessionStorage.setItem(
      "hz.plugin-add-restart.v1",
      JSON.stringify({
        operation_id: operationId,
        acknowledged: true,
        observation: { retired: ["old", "intermediate"], version: "0.9.23", settings: [] },
      }),
    );
    let reads = 0;
    const calls = serve((url) => {
      if (url.pathname === "/api/system/plugin/operation")
        return { body: { operation_id: operationId, status: "completed", candidate, result: change("add", true) } };
      if (url.pathname === "/api/lifecycle")
        return {
          body: { instance: reads++ === 0 ? "intermediate" : "replacement", version: "0.9.23", restartable: true },
        };
      if (url.pathname === "/api/lifecycle/verify")
        return { body: { instance: "replacement", version: "0.9.23", matches: true, mismatched: [] } };
      return base(url);
    });
    const reload = vi.fn();
    show({ reload, restartInterval: 1 });
    // The dialog opens in its progress view at the restart it observes again: it never asks a second time.
    const resumed = await dialog(/Installing heinzel-crm/);
    expect(within(resumed).queryByRole("button", { name: "Install" })).not.toBeInTheDocument();
    expect(within(resumed).queryByRole("button", { name: "Cancel" })).not.toBeInTheDocument();
    await waitFor(() => expect(reload).toHaveBeenCalledOnce());
    const verifies = calls.filter((request) => new URL(request.url).pathname === "/api/lifecycle/verify");
    expect(verifies).toHaveLength(1);
    await expect(verifies[0]?.clone().json()).resolves.toMatchObject({ instance: "replacement" });
    expect(calls.filter((call) => new URL(call.url).pathname === "/api/restart")).toHaveLength(0);
    expect(calls.filter((call) => new URL(call.url).searchParams.get("confirm") === "true")).toHaveLength(0);
  });

  it.each(["done", "attention"])(
    "retains a restored restart receipt until an unrelated %s result closes",
    async (stage) => {
      const operationId = "previous-operation";
      sessionStorage.setItem("hz.token", "test-token");
      if (stage === "done") {
        await act(async () => {
          await trackOperation(DAEMON_INSTALL, async () => ({ installed: true }));
        });
      } else {
        act(() => {
          requestDrivenOperation(DAEMON_INSTALL, {
            consent: [],
            runningTitle: "Installing",
            doneTitle: "Installed",
            running: "Installing",
            action: "Install",
            run: async () => {
              throw new NeedsAttention("Still waiting");
            },
          });
        });
        await act(async () => {
          await startOperation(() => {});
        });
      }
      sessionStorage.setItem("hz.plugin-add-operation.v1", operationId);
      const key = "hz.plugin-add-restart.v1";
      const saved = JSON.stringify({
        operation_id: operationId,
        acknowledged: true,
        observation: { retired: ["old"], version: "0.9.23", settings: [] },
      });
      sessionStorage.setItem(key, saved);
      const calls = serve((url) => {
        if (url.pathname === "/api/system/plugin/operation")
          return { body: { operation_id: operationId, status: "completed", candidate, result: change("add", true) } };
        if (url.pathname === "/api/lifecycle")
          return { body: { instance: "replacement", version: "0.9.23", restartable: true } };
        if (url.pathname === "/api/lifecycle/verify")
          return { body: { instance: "replacement", version: "0.9.23", matches: true, mismatched: [] } };
        return base(url);
      });
      const reload = vi.fn();
      show({ reload, restartInterval: 1 });
      await waitFor(() =>
        expect(calls.some((request) => new URL(request.url).pathname === "/api/system/plugin/operation")).toBe(true),
      );
      expect(sessionStorage.getItem(key)).toBe(saved);
      expect(getRun().stage).toBe(stage);
      expect(calls.filter((request) => new URL(request.url).pathname === "/api/lifecycle/verify")).toHaveLength(0);
      if (stage === "attention") {
        await userEvent.setup().click(await screen.findByRole("button", { name: "Keep waiting" }));
        await waitFor(() => expect(getRun().stage).toBe("attention"));
        expect(sessionStorage.getItem(key)).toBe(saved);
      }
      const close = await screen.findAllByRole("button", { name: stage === "done" ? "Done" : "Close" });
      const closeButton = close[close.length - 1];
      if (!closeButton) throw new Error("Missing close button");
      await userEvent.setup().click(closeButton);
      await waitFor(() => expect(reload).toHaveBeenCalledOnce());
      expect(calls.filter((request) => new URL(request.url).pathname === "/api/lifecycle/verify")).toHaveLength(1);
      expect(calls.filter((request) => new URL(request.url).pathname === "/api/restart")).toHaveLength(0);
    },
  );

  it("keeps a deferred restart receipt through a failed verification and retry", async () => {
    const operationId = "previous-operation";
    sessionStorage.setItem("hz.token", "test-token");
    await act(async () => {
      await trackOperation(DAEMON_INSTALL, async () => ({ installed: true }));
    });
    seedAcknowledgedRestart(operationId);
    const { calls, verifies } = serveFailedVerification(operationId);
    const reload = vi.fn();
    show({ reload, restartInterval: 1 });
    await waitFor(() =>
      expect(calls.some((request) => new URL(request.url).pathname === "/api/system/plugin/operation")).toBe(true),
    );
    const close = await screen.findAllByRole("button", { name: "Done" });
    const closeButton = close[close.length - 1];
    if (!closeButton) throw new Error("Missing close button");
    const user = userEvent.setup();
    await user.click(closeButton);
    const failed = await dialog(/Installing heinzel-crm/);
    await user.click(await within(failed).findByRole("button", { name: "Try again" }));
    await waitFor(() => expect(reload).toHaveBeenCalledOnce());
    expect(verifies()).toBe(2);
    expect(calls.filter((request) => new URL(request.url).pathname === "/api/restart")).toHaveLength(0);
    expect(calls.filter((request) => new URL(request.url).searchParams.get("confirm") === "true")).toHaveLength(0);
  });

  it("shows what a spec would install first, and installs the pinned requirement only on confirm", async () => {
    let installedNow = false;
    const calls = serve((url) => {
      if (url.pathname === "/api/system/plugin/add" || url.pathname === "/api/stream/system/plugin/add") {
        if (url.searchParams.get("confirm") === "true") installedNow = true;
        return {
          body: change("add", url.searchParams.get("confirm") === "true"),
        };
      }
      if (url.pathname === "/api/system/plugin/list" && installedNow) {
        return { body: [installed, { ...installed, distribution: "heinzel-crm", name: "crm", version: "1.2.0" }] };
      }
      return base(url);
    });
    const user = userEvent.setup();
    const reload = vi.fn();
    // The confirmed install answers after a moment, so its running view can be read.
    confirmedStreamDelay = 300;
    const mounted = show({ reload, restartInterval: 1 });
    await user.click(screen.getByRole("button", { name: "Add" }));
    await user.type(screen.getByLabelText(/A plugin's name/), candidate.spec);
    await user.click(screen.getByRole("button", { name: "Install" }));

    const preview = await dialog(/Install heinzel-crm/);
    expect(document.querySelector(acceptanceDialogs.add?.confirm ?? "")).toBe(preview);
    expect(document.querySelector(acceptanceDialogs.remove?.confirm ?? "")).toBeNull();
    expect(document.querySelector(acceptanceDialogs.add?.done ?? "")).toBeNull();
    expectNoOldConfirmation();
    // One question: Cancel, then Install, beside the title row's Close; the dialog opens on Cancel.
    expect(
      within(preview)
        .getAllByRole("button")
        .map((button) => button.getAttribute("aria-label") ?? button.textContent?.trim()),
    ).toEqual(["Close", "Cancel", "Install"]);
    expect(within(preview).getByRole("button", { name: "Cancel" })).toHaveFocus();
    for (const line of [
      "Runs as code on this computer with your permissions.",
      // Saving on click is said before installing; each such action still asks once first (ADR 0186).
      "If it marks small changes you can undo as saving on click, each asks once first; its Settings turn that off.",
      "hz restarts and this page reloads itself.",
      "Your open work is preserved.",
    ]) {
      expect(within(preview).getByText(line)).toBeInTheDocument();
    }
    const adds = () =>
      calls.filter((request) => {
        const path = new URL(request.url).pathname;
        return path === "/api/system/plugin/add" || path === "/api/stream/system/plugin/add";
      });
    expect(adds()).toHaveLength(1);
    expect(new URL(adds()[0]?.url ?? "").searchParams.get("spec")).toBe(candidate.spec);
    expect(new URL(adds()[0]?.url ?? "").searchParams.get("confirm")).toBeNull();
    for (const text of ["heinzel-crm", "1.2.0", "acme-example (Ada Example)", PINNED, candidate.warnings[0] ?? ""]) {
      expect(within(preview).getByText(text)).toBeInTheDocument();
    }
    expect(within(preview).getByText(/private repository/)).toBeInTheDocument();
    expect(
      within(preview).getByRole("link", {
        name: "Open github.com/acme-example/heinzel-crm",
      }),
    ).toHaveAttribute("href", candidate.url);
    await expectAccessible(document.body);

    expect(adds()).toHaveLength(1);
    await user.click(within(preview).getByRole("button", { name: "Install" }));
    const running = await dialog(/Installing heinzel-crm/);
    expect(document.querySelector(acceptanceDialogs.add?.running ?? "")).toBe(running);
    expect(document.querySelector(acceptanceDialogs.add?.confirm ?? "")).toBeNull();
    expect(within(running).getByText(/Step \d of 6: /)).toBeInTheDocument();
    expect(within(running).getByRole("progressbar")).toBeInTheDocument();
    const steps = within(within(running).getByRole("list", { name: /steps/i })).getAllByRole("listitem");
    const plan = [
      "Preserving your open work",
      "Installing heinzel-crm",
      "Restarting Heinzelmännchen",
      "Waiting for Heinzelmännchen to come back",
      "Reloading the page",
      "Checking the plugin installation",
    ];
    expect(steps).toHaveLength(plan.length);
    expect(steps.map((step, index) => step.textContent?.startsWith(plan[index] ?? "-"))).toEqual(plan.map(() => true));
    expect(within(running).queryByRole("button", { name: "Cancel" })).not.toBeInTheDocument();
    expect(within(running).queryByRole("button", { name: "Close" })).not.toBeInTheDocument();
    expect(within(running).getByRole("button", { name: "Installing…" })).toBeDisabled();
    expectNoOldConfirmation();
    await waitFor(() => expect(reload).toHaveBeenCalledTimes(1));
    expect(calls.some((request) => new URL(request.url).pathname === "/api/restart")).toBe(true);
    const confirmed = new URL(adds()[1]?.url ?? "");
    expect(confirmed.pathname).toBe("/api/stream/system/plugin/add");
    expect(confirmed.searchParams.get("spec")).toBe(PINNED);
    expect(confirmed.searchParams.get("confirm")).toBe("true");
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    // The reloaded page opens the dialog again at its final check.
    const saved = JSON.parse(sessionStorage.getItem("hz.plugin-operation.v1") ?? "null");
    expect(saved?.pending?.action).toBe("add");
    expect(saved?.phases?.find((phase: { id: string }) => phase.id === "reload")?.state).toBe("running");
    // A fresh mount, as after the document reload, must finish the stored operation without another write.
    mounted.unmount();
    resetOperationRun();
    show({ reload, restartInterval: 1 });
    const completed = await dialog(/Installed heinzel-crm/);
    expect(document.querySelector(acceptanceDialogs.add?.done ?? "")).toBe(completed);
    expect(document.querySelector(acceptanceDialogs.add?.failed ?? "")).toBeNull();
    expect(adds()).toHaveLength(2);
    expect(calls.filter((request) => new URL(request.url).pathname === "/api/restart")).toHaveLength(1);
    await choose(user, /Installed heinzel-crm/, "Done");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expectNoOldConfirmation();
  });

  it.each(["add", "remove"])(
    "keeps streamed %s alive beyond the four-second request bound",
    { timeout: 15_000 },
    async (action) => {
      confirmedStreamDelay = 4_250;
      phaseEvents = [
        'event: phase\ndata: {"id":"verify","label":"Checking the plugin installation","state":"done"}\n\n',
        'event: phase\ndata: {"id":"record","label":"Recording the add","state":"running"}\n\n',
      ].join("");
      const calls = serve((url) => {
        if (url.pathname === "/api/system/plugin/add" || url.pathname === "/api/stream/system/plugin/add") {
          return { body: change("add", url.searchParams.get("confirm") === "true") };
        }
        if (url.pathname === "/api/stream/system/plugin/remove") {
          return { body: change("remove", true, { distribution: "heinzel-clock", plugins: [] }) };
        }
        return base(url);
      });
      const user = userEvent.setup();
      const reload = vi.fn();
      show({ reload, restartInterval: 1 });
      if (action === "add") {
        await user.click(screen.getByRole("button", { name: "Add" }));
        await user.type(screen.getByLabelText(/A plugin's name/), candidate.spec);
        await user.click(screen.getByRole("button", { name: "Install" }));
      } else {
        await user.click(await screen.findByRole("button", { name: "Remove heinzel-clock" }));
      }
      await choose(
        user,
        action === "add" ? /Install heinzel-crm/ : /Remove heinzel-clock\?/,
        action === "add" ? "Install" : "Remove",
      );

      // While the stream stays open past four seconds, the dialog shows its write step running.
      const running = await dialog(action === "add" ? /Installing heinzel-crm/ : /Removing heinzel-clock/);
      expect(
        await within(running).findByText(
          `Step 2 of 6: ${action === "add" ? "Installing heinzel-crm" : "Removing heinzel-clock"}`,
        ),
      ).toBeInTheDocument();
      if (action === "add") {
        await within(running).findByText("Recording the add");
        expect(within(running).queryByRole("button", { name: "Cancel" })).not.toBeInTheDocument();
        expect(calls.filter((request) => new URL(request.url).pathname === "/api/restart")).toHaveLength(0);
        await user.keyboard("{Escape}");
        expect(running).toHaveAttribute("open");
        await user.click(within(running).getByRole("button", { name: "Hide progress" }));
        expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
        await user.click(screen.getByRole("button", { name: "Show installation progress" }));
        const reopened = await dialog(/Installing heinzel-crm/);
        expect(reopened).toHaveAttribute("open");
        expect(within(reopened).getByText("Recording the add")).toBeInTheDocument();
      }
      await waitFor(() => expect(reload).toHaveBeenCalledOnce(), { timeout: 10_000 });
      const paths = calls.map((request) => new URL(request.url).pathname);
      expect(paths.filter((path) => path === `/api/stream/system/plugin/${action}`)).toHaveLength(1);
      expect(paths.filter((path) => path === "/api/system/plugin/remove")).toHaveLength(0);
      expect(paths.filter((path) => path === "/api/restart")).toHaveLength(1);
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    },
  );

  it("still restarts when the removed plugin's row has already left the refreshed list", async () => {
    let removed = false;
    const calls = serve((url) => {
      if (url.pathname === "/api/stream/system/plugin/remove") {
        removed = true;
        return { body: change("remove", true, { distribution: "heinzel-clock", plugins: [] }) };
      }
      if (url.pathname === "/api/system/plugin/list" && removed) return { body: [] };
      return base(url);
    });
    // The list answers first and the lifecycle read that precedes the restart later, as on a real server.
    const answer = vi.mocked(fetch).getMockImplementation();
    if (!answer) throw new Error("missing fetch fixture");
    vi.mocked(fetch).mockImplementation(async (request) => {
      if (removed && new URL((request as Request).url).pathname.startsWith("/api/lifecycle")) {
        await new Promise((resolve) => setTimeout(resolve, 200));
      }
      return answer(request);
    });
    const user = userEvent.setup();
    const reload = vi.fn();
    show({ reload, restartInterval: 1 });
    await user.click(await screen.findByRole("button", { name: "Remove heinzel-clock" }));
    await choose(user, /Remove heinzel-clock\?/, "Remove");
    await waitFor(() => expect(reload).toHaveBeenCalledOnce(), { timeout: 10_000 });
    expect(calls.filter((call) => new URL(call.url).pathname === "/api/restart")).toHaveLength(1);
  });

  it("does not install a previewed plugin when confirming a different action", async () => {
    let removed = false;
    const calls = serve((url) => {
      if (url.pathname.endsWith("/plugin/add")) return { body: change("add", url.searchParams.has("confirm")) };
      if (url.pathname === "/api/stream/system/plugin/remove") {
        removed = true;
        return { body: change("remove", true, { distribution: "heinzel-clock", restart_required: false }) };
      }
      if (url.pathname === "/api/system/plugin/list" && removed) return { body: [] };
      return base(url);
    });
    const answer = vi.mocked(fetch).getMockImplementation();
    if (!answer) throw new Error("missing fetch fixture");
    let markReceiptStarted!: () => void;
    let releaseReceipt!: () => void;
    const receiptStarted = new Promise<void>((resolve) => {
      markReceiptStarted = resolve;
    });
    const receiptReady = new Promise<void>((resolve) => {
      releaseReceipt = resolve;
    });
    vi.mocked(fetch).mockImplementation(async (request) => {
      const url = new URL((request as Request).url);
      if (url.pathname === "/api/system/plugin/operation") {
        markReceiptStarted();
        await receiptReady;
      }
      return answer(request);
    });
    show({ restartInterval: 1 });
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Add" }));
    await user.type(screen.getByLabelText(/A plugin's name/), candidate.spec);
    await user.click(screen.getByRole("button", { name: "Install" }));
    await receiptStarted;

    const remove = await screen.findByRole("button", { name: "Remove heinzel-clock" });
    expect(remove).toBeDisabled();
    releaseReceipt();
    await choose(user, /Install heinzel-crm/, "Cancel");
    await waitFor(() => expect(remove).toBeEnabled());
    await user.click(remove);
    const removal = await dialog(/Remove heinzel-clock\?/);
    expect(document.querySelector(acceptanceDialogs.remove?.confirm ?? "")).toBe(removal);
    expect(document.querySelector(acceptanceDialogs.add?.confirm ?? "")).toBeNull();
    expect(within(removal).getByText("Its modules stop and its files are deleted.")).toBeInTheDocument();
    expect(within(removal).getByText("hz restarts and this page reloads itself.")).toBeInTheDocument();
    await choose(user, /Remove heinzel-clock\?/, "Remove");
    const removalDone = await dialog(/Removed heinzel-clock/);
    expect(document.querySelector(acceptanceDialogs.remove?.done ?? "")).toBe(removalDone);
    expect(document.querySelector(acceptanceDialogs.remove?.failed ?? "")).toBeNull();

    const writes = () =>
      calls
        .map((call) => new URL(call.url))
        .filter((url) => url.pathname.endsWith("/plugin/remove") || url.searchParams.get("confirm") === "true")
        .map((url) => url.pathname);
    expect(writes()).toEqual(["/api/stream/system/plugin/remove"]);
  });

  it("does not repeat an uncertain removal in the same confirmation", async () => {
    const calls = serve((url) => {
      if (url.pathname === "/api/stream/system/plugin/remove") {
        return { body: change("remove", true, { distribution: "heinzel-clock", plugins: [] }) };
      }
      return base(url);
    });
    const originalFetch = vi.mocked(fetch).getMockImplementation();
    if (!originalFetch) throw new Error("missing fetch fixture");
    vi.mocked(fetch).mockImplementation(async (request) => {
      const response = await originalFetch(request);
      if (new URL((request as Request).url).pathname === "/api/stream/system/plugin/remove") {
        throw new Error("response lost");
      }
      return response;
    });
    const user = userEvent.setup();
    show({ reload: vi.fn(), restartInterval: 1 });
    await user.click(await screen.findByRole("button", { name: "Remove heinzel-clock" }));
    await choose(user, /Remove heinzel-clock\?/, "Remove");
    expect(await screen.findAllByText("response lost")).not.toHaveLength(0);
    // Trying again in the same dialog is the same confirmation: the lost removal is not sent again.
    await choose(user, /Removing heinzel-clock/, "Try again");
    expect(await screen.findAllByText(/The request result is unknown/)).not.toHaveLength(0);
    expect(calls.filter((call) => new URL(call.url).pathname === "/api/stream/system/plugin/remove")).toHaveLength(1);
    expect(calls.filter((call) => new URL(call.url).pathname === "/api/restart")).toHaveLength(0);
    // Reopening the still-present plugin is a new explicit choice after the invalidated list has been read.
    // The failed dialog's footer Close (the title row has one too).
    await user.click(
      within(await dialog(/Removing heinzel-clock/))
        .getAllByRole("button", { name: "Close" })
        .at(-1) as HTMLElement,
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: "Remove heinzel-clock" }));
    await choose(user, /Remove heinzel-clock\?/, "Remove");
    expect(await screen.findAllByText("response lost")).not.toHaveLength(0);
    expect(calls.filter((call) => new URL(call.url).pathname === "/api/stream/system/plugin/remove")).toHaveLength(2);
  });

  it("installs a first-party plugin from Discover by name and a community one by its spec", async () => {
    const entry = (name: string, community: boolean, install_spec: string, source?: string) => ({
      name: `heinzel-${name}`,
      short_name: name,
      description: `The ${name} plugin.`,
      source: source ?? (community ? "github" : "first-party"),
      community,
      install_spec,
      url: `https://example.org/${name}`,
      repository_url:
        source === "contrib"
          ? `https://github.com/helmut-hoffer-von-ankershoffen/heinzel-contrib/tree/main/plugins/heinzel-${name}`
          : !community
            ? `https://github.com/helmut-hoffer-von-ankershoffen/heinzel/tree/main/plugins/heinzel-${name}`
            : `https://github.com/acme-example/heinzel-${name}`,
      private_repository: false,
      stars: null,
      installed: false,
    });
    const git = "git+https://github.com/acme-example/heinzel-crm";
    // Each restart brings up a new server instance, so both installs can finish.
    let restarts = 0;
    const calls = serve((url) => {
      if (url.pathname === "/api/restart") restarts += 1;
      if (url.pathname === "/api/lifecycle")
        return { body: { instance: `instance-${restarts}`, version: "0.3.0", restartable: true } };
      if (url.pathname === "/api/lifecycle/verify")
        return { body: { instance: `instance-${restarts}`, version: "0.3.0", matches: true, mismatched: [] } };
      if (url.pathname === "/api/system/plugin/search") {
        return {
          body: {
            plugins: [
              entry("zoom", false, "zoom"),
              entry("crm", true, git),
              entry("weather", true, "w", "contrib"),
              {
                ...entry("reference", false, "reference"),
                repository_url: "https://github.com/helmut-hoffer-von-ankershoffen/heinzel-acme",
              },
              { ...entry("private-tools", true, "private"), private_repository: true },
              { ...entry("unknown", true, "unknown"), private_repository: null },
            ],
            warnings: [],
          },
        };
      }
      if (url.pathname === "/api/system/plugin/add" || url.pathname === "/api/stream/system/plugin/add") {
        const first =
          url.searchParams.get("spec") === "zoom" || url.searchParams.get("spec") === "heinzel-zoom @ git+x";
        return {
          body: change("add", url.searchParams.get("confirm") === "true", {
            candidate: {
              ...candidate,
              first_party: first,
              spec: url.searchParams.get("spec"),
              requirement: first ? "heinzel-zoom @ git+x" : PINNED,
            },
          }),
        };
      }
      return base(url);
    });
    const user = userEvent.setup();
    show({ reload: vi.fn(), restartInterval: 1 });
    await user.click(screen.getByRole("tab", { name: "Discover" }));
    const labels = (await screen.findAllByRole("listitem")).map((row) => row.textContent);
    expect(labels.some((text) => text?.includes("Community"))).toBe(true);
    expect(labels.some((text) => text?.includes("Custom"))).toBe(true);
    expect(labels.some((text) => text?.includes("First-party"))).toBe(true);
    const row = (name: string) => screen.getByText(name, { exact: true }).closest("li") as HTMLElement;
    expect(within(row("Reference")).getByText("Custom")).toBeInTheDocument();
    expect(within(row("Private Tools")).getByText("Private")).toBeInTheDocument();
    expect(within(row("Unknown")).getByText("source not reported yet")).toBeInTheDocument();
    const adds = () =>
      calls.filter((request) => {
        const path = new URL(request.url).pathname;
        return path === "/api/system/plugin/add" || path === "/api/stream/system/plugin/add";
      });
    const spec = (index: number) => new URL(adds()[index]?.url ?? "").searchParams.get("spec");

    const installs = await screen.findAllByRole("button", {
      name: "Install",
    });
    await user.click(installs[0] as HTMLElement);
    expect(spec(0)).toBe("zoom");
    await choose(user, /Install heinzel-crm/, "Install");
    await waitFor(() => expect(adds()).toHaveLength(2));
    expect(spec(1)).toBe("zoom");

    await choose(user, /Installed heinzel-crm/, "Done");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await user.click(screen.getByRole("tab", { name: "Discover" }));

    await user.click((await screen.findAllByRole("button", { name: "Install" }))[1] as HTMLElement);
    expect(spec(2)).toBe(git);
    await choose(user, /Install heinzel-crm/, "Install");
    await waitFor(() => expect(adds()).toHaveLength(4));
    expect(spec(3)).toBe(PINNED);
    // The second install runs to its end here: a run outlives the section, so it must not leak into the next test.
    await waitFor(() => expect(getRun().stage).toBe("done"));
    expect(screen.getByRole("dialog", { name: /Installed heinzel-crm/ })).toBeInTheDocument();
  });

  it("opens the confirmation for the clicked Discover row in the dialog, focused, one at a time, with provenance collapsed", async () => {
    const entry = (name: string) => ({
      name: `heinzel-${name}`,
      short_name: name,
      description: `The ${name} plugin.`,
      source: "github",
      community: true,
      install_spec: `heinzel-${name}`,
      url: `https://example.org/${name}`,
      repository_url: `https://github.com/acme-example/heinzel-${name}`,
      private_repository: false,
      stars: null,
      installed: false,
    });
    serve((url) => {
      if (url.pathname === "/api/system/plugin/search") {
        return { body: { plugins: ["aa", "bb", "cc"].map(entry), warnings: [] } };
      }
      if (url.pathname === "/api/system/plugin/add") return { body: change("add", false) };
      return base(url);
    });
    const user = userEvent.setup();
    show({ restartInterval: 1 });
    await user.click(screen.getByRole("tab", { name: "Discover" }));
    const rows = await screen.findAllByRole("listitem");
    expect(rows).toHaveLength(3);
    const row = rows[2] as HTMLElement;
    const install = within(row).getByRole("button", { name: "Install" });
    await user.click(install);
    const card = await dialog(/Install heinzel-crm/);
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
    expectNoOldConfirmation();
    expect(within(card).getByRole("button", { name: "Cancel" })).toHaveFocus();
    expect(within(row).getByRole("button", { name: "Install" })).toHaveAttribute("aria-expanded", "true");
    expect(card.querySelector("details")).not.toHaveAttribute("open");
    expect(screen.getByRole("tab", { name: "Installed" })).toBeDisabled();
    // Gallery rows retain the shared operation lock while another confirmation is open.
    expect(within(rows[0] as HTMLElement).getByRole("button", { name: "Screenshots for Aa" })).toBeInTheDocument();
    expect(within(rows[0] as HTMLElement).getByRole("button", { name: "Install" })).toBeDisabled();
    await user.click(within(rows[0] as HTMLElement).getByRole("button", { name: "Install" }));
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
    await user.click(within(card).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Installed" })).toBeEnabled();
  });

  it("refreshes Discover past the server's cache, and only there", async () => {
    window.history.replaceState(null, "", "/");
    const calls = serve((url) =>
      url.pathname === "/api/system/plugin/search" ? { body: { plugins: [], warnings: [] } } : base(url),
    );
    const user = userEvent.setup();
    show({ restartInterval: 1 });
    expect(screen.queryByRole("button", { name: "Refresh" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "Discover" }));
    const refresh = await screen.findByRole("button", { name: "Refresh" });
    expect(refresh).toHaveAttribute("title", "Refresh");
    const searches = () => calls.filter((call) => new URL(call.url).pathname === "/api/system/plugin/search");
    expect(searches().every((call) => !new URL(call.url).searchParams.has("refresh"))).toBe(true);
    await user.click(refresh);
    await waitFor(() =>
      expect(searches().some((call) => new URL(call.url).searchParams.get("refresh") === "true")).toBe(true),
    );
  });

  it("keeps a Discover refresh failure with the submitted search", async () => {
    window.history.replaceState(null, "", "/");
    serve((url) => {
      if (url.pathname !== "/api/system/plugin/search") return base(url);
      return url.searchParams.has("refresh")
        ? { status: 503, body: { error: "GitHub is unavailable" } }
        : { body: { plugins: [], warnings: [] } };
    });
    const user = userEvent.setup();
    show();
    await user.click(screen.getByRole("tab", { name: "Discover" }));
    const refresh = await screen.findByRole("button", { name: "Refresh" });
    await waitFor(() => expect(refresh).toBeEnabled());
    await user.click(refresh);
    expect(await screen.findByRole("button", { name: /Refresh.*failed/i })).toBeInTheDocument();
    // An uncached search can remain paused after connectivity drops.
    act(() => onlineManager.setOnline(false));
    try {
      await user.type(screen.getByRole("searchbox", { name: "Search plugins" }), "weather");
      expect(screen.getByRole("button", { name: "Refresh" })).toBeInTheDocument();
    } finally {
      act(() => onlineManager.setOnline(true));
    }
  });

  it("keeps the tab in the address so a reload returns to it", async () => {
    window.history.replaceState(null, "", "/");
    serve((url) =>
      url.pathname === "/api/system/plugin/search" ? { body: { plugins: [], warnings: [] } } : base(url),
    );
    const user = userEvent.setup();
    const first = show({ restartInterval: 1 });
    await user.click(screen.getByRole("tab", { name: "Discover" }));
    expect(window.location.search).toBe("?plugins=discover");
    first.unmount();
    show({ restartInterval: 1 });
    expect(screen.getByRole("tab", { name: "Discover" })).toHaveAttribute("aria-selected", "true");
    await user.click(screen.getByRole("tab", { name: "Installed" }));
    expect(window.location.search).toBe("");
  });

  it("says why a source is refused and installs nothing", async () => {
    const calls = serve((url) =>
      url.pathname === "/api/system/plugin/add"
        ? {
            status: 400,
            body: {
              error: "Can't add '/tmp/x': local paths aren't added, they are developed.",
            },
          }
        : base(url),
    );
    const user = userEvent.setup();
    show();
    await user.click(screen.getByRole("button", { name: "Add" }));
    await user.type(screen.getByLabelText(/A plugin's name/), "/tmp/x");
    await user.click(screen.getByRole("button", { name: "Install" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("local paths aren't added");
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(calls.filter((request) => new URL(request.url).searchParams.get("confirm"))).toHaveLength(0);
  });

  it("uses the shared confirmation before disabling and restarts through verified lifecycle", async () => {
    let restarted = false;
    const calls = serve((url) => {
      if (url.pathname === "/api/system/plugin/disable") return { body: change("disable", true) };
      if (url.pathname === "/api/restart") {
        restarted = true;
        return {
          status: 202,
          body: { restarting: true, instance: "old", message: "Restarting" },
        };
      }
      return base(url);
    });
    const reload = vi.fn();
    const user = userEvent.setup();
    show({ reload, restartInterval: 1 });
    await user.click(
      await screen.findByRole("button", {
        name: "Disable heinzel-clock",
      }),
    );
    const asked = await dialog(/Disable heinzel-clock/);
    expect(asked).toHaveTextContent("It stays installed, switched off.");
    expect(asked).toHaveTextContent("hz restarts and this page reloads itself.");
    expect(
      within(asked)
        .getAllByRole("button")
        .map((button) => button.getAttribute("aria-label") ?? button.textContent?.trim()),
    ).toEqual(["Close", "Cancel", "Disable"]);
    expect(calls.some((request) => new URL(request.url).pathname === "/api/system/plugin/disable")).toBe(false);
    await user.click(within(asked).getByRole("button", { name: "Disable" }));
    expectNoOldConfirmation();
    await waitFor(() =>
      expect(calls.some((request) => new URL(request.url).pathname === "/api/system/plugin/disable")).toBe(true),
    );
    const disabled = calls.find((request) => new URL(request.url).pathname === "/api/system/plugin/disable");
    expect(new URL(disabled?.url ?? "").searchParams.get("distribution")).toBe("heinzel-clock");

    await waitFor(() => expect(reload).toHaveBeenCalledTimes(1));
    expect(restarted).toBe(true);
  });

  it("offers Enable for a disabled plugin and links its source", async () => {
    serve((url) =>
      url.pathname === "/api/system/plugin/list" ? { body: [{ ...installed, enabled: false }] } : base(url),
    );
    show();
    expect(await screen.findByRole("button", { name: "Enable heinzel-clock" })).toBeInTheDocument();
    expect(screen.getByText("Disabled")).toBeInTheDocument();
    expect(
      screen.getByRole("link", {
        name: "Open github.com/helmut-hoffer-von-ankershoffen/heinzel",
      }),
    ).toHaveAttribute("href", installed.source_url);
  });
});

const GALLERY = {
  title: "Harbor",
  revision: "a".repeat(40),
  screenshots: [
    {
      surface: "ui",
      caption: "Harbor in the app",
      url: `https://raw.githubusercontent.com/fictional-lab/harbor/${"a".repeat(40)}/docs/ui.png`,
    },
    {
      surface: "cli",
      caption: "Harbor in the terminal",
      url: `https://raw.githubusercontent.com/fictional-lab/harbor/${"a".repeat(40)}/docs/cli.png`,
    },
  ],
  soundscapes: [{ title: "Harbor tide", url: "https://www.youtube.com/watch?v=abcdefghijk" }],
  notice: "Owner-declared previews",
};

describe("PluginGallery", () => {
  it("shows thumbnails immediately and opens screenshots in an in-app modal", async () => {
    const calls = serve((url) => (url.pathname === "/api/system/plugin/showcase" ? { body: GALLERY } : base(url)));
    const user = userEvent.setup();
    const { container } = render(
      <Providers client={queryClient()}>
        <PluginGallery spec="harbor" name="Harbor" privateSource={false} />
      </Providers>,
    );
    const gallery = screen.getByRole("region", { name: "Screenshot gallery: Harbor" });
    const screenshots = await within(gallery).findByRole("list", { name: "Choose a screenshot" });
    const screenshot = within(screenshots).getByRole("button", { name: "Open full size: Harbor in the terminal" });
    const thumbnail = screenshot.querySelector("img");
    if (!thumbnail) throw new Error("thumbnail missing");
    expect(thumbnail).toHaveAttribute("loading", "lazy");
    expect(calls).toHaveLength(1);
    expect(new URL(calls[0]?.url ?? "").searchParams.get("spec")).toBe("harbor");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    await user.click(thumbnail);
    const viewer = screen.getByRole("dialog", { name: "Harbor in the terminal" });
    expect(viewer).toHaveAttribute("open");
    expect(within(viewer).getByRole("img")).toHaveAttribute("src", GALLERY.screenshots[1]?.url);
    expect(within(viewer).queryByRole("link")).not.toBeInTheDocument();
    expect(within(viewer).getByRole("button", { name: "Close screenshot" })).toHaveFocus();
    fireEvent(viewer, new Event("cancel", { cancelable: true }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screenshot).toHaveFocus();

    await user.click(screenshot);
    await user.click(screen.getByRole("button", { name: "Close screenshot" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screenshot).toHaveFocus();
    expect(within(gallery).getByRole("link", { name: /Harbor tide/ })).toHaveAttribute(
      "href",
      GALLERY.soundscapes[0]?.url,
    );
    expect(container.querySelector("iframe")).toBeNull();
    await expectAccessible(container);
    await user.click(screen.getByRole("button", { name: "Screenshots for Harbor" }));
    expect(screen.queryByRole("region", { name: "Screenshot gallery: Harbor" })).not.toBeInTheDocument();
  });

  it("captions thumbnails, previews on hover and steps through the viewer", async () => {
    serve((url) => (url.pathname === "/api/system/plugin/showcase" ? { body: GALLERY } : base(url)));
    const user = userEvent.setup();
    const { container } = render(
      <Providers client={queryClient()}>
        <PluginGallery spec="harbor" name="Harbor" privateSource={false} />
      </Providers>,
    );
    const screenshots = await screen.findByRole("list", { name: "Choose a screenshot" });
    const terminal = within(screenshots).getByRole("button", { name: "Open full size: Harbor in the terminal" });
    expect(terminal).toHaveTextContent("Harbor in the terminal");
    expect(within(screenshots).queryByText("CLI")).not.toBeInTheDocument();
    const preview = container.querySelector<HTMLImageElement>("[data-plugin-gallery-preview] img");
    expect(preview).toHaveAttribute("src", GALLERY.screenshots[0]?.url);
    await user.hover(terminal);
    expect(preview).toHaveAttribute("src", GALLERY.screenshots[1]?.url);

    await user.click(terminal);
    const viewer = screen.getByRole("dialog", { name: "Harbor in the terminal" });
    await user.click(within(viewer).getByRole("button", { name: "Next screenshot" }));
    expect(screen.getByRole("dialog", { name: "Harbor in the app" })).toBe(viewer);
    expect(within(viewer).getByRole("img")).toHaveAttribute("src", GALLERY.screenshots[0]?.url);
    fireEvent.keyDown(viewer, { key: "ArrowLeft" });
    expect(viewer).toHaveAccessibleName("Harbor in the terminal");
    fireEvent.keyDown(viewer, { key: "ArrowRight" });
    expect(viewer).toHaveAccessibleName("Harbor in the app");
    await user.click(within(viewer).getByRole("button", { name: "Previous screenshot" }));
    expect(viewer).toHaveAccessibleName("Harbor in the terminal");
    fireEvent.touchStart(viewer, { touches: [{ clientX: 200 }] });
    fireEvent.touchEnd(viewer, { changedTouches: [{ clientX: 100 }] });
    expect(viewer).toHaveAccessibleName("Harbor in the app");
    expect(viewer).toHaveAttribute("open");
    expect(viewer).toContainElement(document.activeElement as HTMLElement);
    await user.click(within(viewer).getByRole("button", { name: "Close screenshot" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(terminal).toHaveFocus();
    await expectAccessible(container);
  });

  it("never fetches or displays public image URLs for a private source", async () => {
    const calls = serve(base);
    const { container } = render(
      <Providers client={queryClient()}>
        <PluginGallery spec="private" name="Harbor" privateSource />
      </Providers>,
    );
    expect(screen.getByText("Private previews stay in the plugin's repository.")).toBeInTheDocument();
    expect(calls).toHaveLength(0);
    expect(container.querySelectorAll("img,iframe")).toHaveLength(0);
  });

  it("does not fetch if a previously private source becomes unknown", () => {
    const calls = serve((url) => (url.pathname === "/api/system/plugin/showcase" ? { body: GALLERY } : base(url)));
    const view = render(
      <Providers client={queryClient()}>
        <PluginGallery spec="private" name="Harbor" privateSource />
      </Providers>,
    );
    view.rerender(
      <Providers client={queryClient()}>
        <PluginGallery spec="private" name="Harbor" privateSource={null} />
      </Providers>,
    );
    expect(calls).toHaveLength(0);
    expect(screen.queryByRole("region", { name: "Screenshot gallery: Harbor" })).not.toBeInTheDocument();
  });

  it("keeps a source with unknown visibility opt-in", async () => {
    const calls = serve((url) => (url.pathname === "/api/system/plugin/showcase" ? { body: GALLERY } : base(url)));
    const user = userEvent.setup();
    render(
      <Providers client={queryClient()}>
        <PluginGallery spec="harbor" name="Harbor" />
      </Providers>,
    );
    expect(calls).toHaveLength(0);
    expect(screen.queryByRole("region", { name: "Screenshot gallery: Harbor" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Screenshots for Harbor" }));
    const gallery = await screen.findByRole("region", { name: "Screenshot gallery: Harbor" });
    expect(await within(gallery).findByRole("img", { name: "Harbor in the app" })).toBeInTheDocument();
    expect(calls).toHaveLength(1);
  });

  it.each(["source change", "visibility round trip"] as const)(
    "requires fresh consent after a gallery %s",
    async (change) => {
      const calls = serve((url) => (url.pathname === "/api/system/plugin/showcase" ? { body: GALLERY } : base(url)));
      const user = userEvent.setup();
      const client = queryClient();
      const gallery = (spec: string, privateSource?: boolean) => (
        <Providers client={client}>
          <PluginGallery spec={spec} name="Harbor" privateSource={privateSource} />
        </Providers>
      );
      const view = render(gallery("harbor"));
      await user.click(screen.getByRole("button", { name: "Screenshots for Harbor" }));
      expect(await screen.findByRole("img", { name: "Harbor in the app" })).toBeInTheDocument();
      if (change === "visibility round trip") view.rerender(gallery("harbor", true));
      view.rerender(gallery(change === "source change" ? "different-source" : "harbor"));
      expect(screen.getByRole("button", { name: "Screenshots for Harbor" })).toHaveAttribute("aria-expanded", "false");
      expect(screen.queryByRole("region", { name: "Screenshot gallery: Harbor" })).not.toBeInTheDocument();
      expect(calls).toHaveLength(1);
    },
  );

  it("offers an installed plugin's exact Git source gallery without installing or changing it", async () => {
    const calls = serve((url) => {
      if (url.pathname === "/api/system/plugin/showcase") return { body: GALLERY };
      if (url.pathname === "/api/system/plugin/list") return { body: [{ ...installed, private_repository: false }] };
      return base(url);
    });
    show();
    await screen.findByRole("img", { name: "Harbor in the app" });
    const previews = calls.filter((call) => new URL(call.url).pathname.endsWith("/showcase"));
    expect(new URL(previews[0]?.url ?? "").searchParams.get("spec")).toBe(
      "heinzel-clock @ git+https://github.com/helmut-hoffer-von-ankershoffen/heinzel@v0.3.0#subdirectory=plugins/heinzel-clock",
    );
    expect(calls.some((call) => /\/(add|remove|disable|enable)$/.test(new URL(call.url).pathname))).toBe(false);
  });

  it("keeps the installed repository and pinned revision when a same-name catalog entry points elsewhere", async () => {
    const revision = "c".repeat(40);
    const catalogSpec = `heinzel-clock @ git+https://github.com/another-lab/plugins@${"d".repeat(40)}#subdirectory=plugins/heinzel-clock`;
    const calls = serve((url) => {
      if (url.pathname === "/api/system/plugin/list")
        return {
          body: [
            {
              ...installed,
              revision,
              source_url: `https://github.com/fictional-lab/own-clock/tree/${revision}/plugins/heinzel-clock`,
              private_repository: false,
            },
          ],
        };
      if (url.pathname === "/api/system/plugin/search")
        return {
          body: {
            plugins: [
              {
                name: "heinzel-clock",
                short_name: "clock",
                description: "Another clock implementation.",
                install_spec: catalogSpec,
                source: "github",
                community: true,
                installed: true,
                repository_url: "https://github.com/another-lab/plugins",
                private_repository: false,
                stars: 0,
              },
            ],
            warnings: [],
          },
        };
      return url.pathname === "/api/system/plugin/showcase" ? { body: GALLERY } : base(url);
    });
    show();
    await screen.findByRole("img", { name: "Harbor in the app" });
    const preview = calls.find((call) => new URL(call.url).pathname.endsWith("/showcase"));
    expect(new URL(preview?.url ?? "").searchParams.get("spec")).toBe(
      `heinzel-clock @ git+https://github.com/fictional-lab/own-clock@${revision}#subdirectory=plugins/heinzel-clock`,
    );
    expect(calls.some((call) => /\/(add|remove|disable|enable)$/.test(new URL(call.url).pathname))).toBe(false);
  });

  it("treats owner HTML captions as text", async () => {
    const caption = '<script>alert("no")</script>';
    serve(() => ({ body: { ...GALLERY, screenshots: [{ ...GALLERY.screenshots[0], caption }] } }));
    const { container } = render(
      <Providers client={queryClient()}>
        <PluginGallery spec="harbor" name="Harbor" privateSource={false} />
      </Providers>,
    );
    expect(await screen.findByRole("img", { name: caption })).toBeInTheDocument();
    expect(container.querySelector("script")).toBeNull();
  });

  it("shows a useful empty gallery without blocking installation", async () => {
    serve(() => ({ body: { ...GALLERY, screenshots: [], soundscapes: [], notice: "" } }));
    render(
      <Providers client={queryClient()}>
        <PluginGallery spec="harbor" name="Harbor" privateSource={false} />
      </Providers>,
    );
    expect(await screen.findByText("This plugin has not published screenshots yet.")).toBeInTheDocument();
  });

  it.each(["https://github.com.evil.example/a/b", "https://user:password@github.com/a/b", "https://other.example/a/b"])(
    "does not turn %s into a public GitHub source",
    (source_url) => {
      expect(installedGallerySpec({ ...installed, source_url })).toBeNull();
    },
  );
});

it("uses an installed immutable revision even when its source only names a branch", () => {
  const revision = "e".repeat(40);
  expect(installedGallerySpec({ ...installed, revision })).toBe(
    `heinzel-clock @ git+https://github.com/helmut-hoffer-von-ankershoffen/heinzel@${revision}#subdirectory=plugins/heinzel-clock`,
  );
  expect(installedGallerySpec({ ...installed, revision, source_url: "https://github.com/fictional-lab/clock" })).toBe(
    `heinzel-clock @ git+https://github.com/fictional-lab/clock@${revision}`,
  );
});

it("never resolves an unknown installed source through another same-name catalog entry", async () => {
  const calls = serve(base);
  const user = userEvent.setup();
  render(
    <Providers client={queryClient()}>
      <PluginGallery spec={null} name="Harbor" />
    </Providers>,
  );
  expect(screen.queryByText(/No public GitHub preview/)).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Screenshots for Harbor" }));
  expect(screen.getByText(/No public GitHub preview/)).toBeInTheDocument();
  expect(calls).toHaveLength(0);
  expect(screen.queryByRole("img")).not.toBeInTheDocument();
});

it("keeps partial discovery warnings visible while useful screenshots remain available", async () => {
  const notice = "Soundscape links could not be listed right now.";
  serve(() => ({ body: { ...GALLERY, notice, soundscapes: [] } }));
  render(
    <Providers client={queryClient()}>
      <PluginGallery spec="harbor" name="Harbor" privateSource={false} />
    </Providers>,
  );
  expect(await screen.findByRole("img", { name: "Harbor in the app" })).toBeInTheDocument();
  expect(screen.getByText(notice)).toBeInTheDocument();
});

it("reports a native media handoff failure beside its functional browser link", async () => {
  serve(() => ({ body: GALLERY }));
  render(
    <Providers client={queryClient()}>
      <PluginGallery spec="harbor" name="Harbor" privateSource={false} />
    </Providers>,
  );
  const link = await screen.findByRole("link", { name: /Harbor tide/ });
  expect(link).toHaveAttribute("data-hz-public-media");
  fireEvent(link, new CustomEvent("hz-public-media-result", { detail: false }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Copy its address");
  expect(link).toHaveAttribute("href", GALLERY.soundscapes[0]?.url);
});
