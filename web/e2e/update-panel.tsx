// The real Updates pane on fixed facts, one state per `?state=`: every API call is answered here, nothing is
// installed. `open=1` opens the pane, `details=1` its details too. States A, B and C are the three an owner's Mac
// showed (bead c6dbr): 0.9.92 installed, 0.9.94 published without its safety-check verdict, 0.9.93 published but
// never accepted and replaced by 0.9.94. The clock stands at 15 Dec 2026, 07:05, so "fresh" and "today" hold.
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { Providers, queryClient } from "../src/app/providers";
import { OperationDialog } from "../src/components/OperationDialog";
import { UpdateStatus } from "../src/features/runtime/UpdateStatus";
import "../src/index.css";

const NOW = new Date(2026, 11, 15, 7, 5, 0).getTime();
const RealDate = Date;
// Only "now" is fixed; timers keep running.
globalThis.Date = class extends RealDate {
  constructor(...args: unknown[]) {
    if (args.length === 0) super(NOW);
    else super(...(args as [number]));
  }
} as DateConstructor;
const at = (hour: number, minute: number, day = 15) => new RealDate(2026, 11, day, hour, minute).toISOString();

const params = new URLSearchParams(window.location.search);
const state = params.get("state") ?? "A";

const status = {
  current: "0.9.92",
  latest: "0.9.94",
  installed_at: at(20, 12, 14),
  available: true,
  supported: true,
  checked_at: at(6, 55),
  last_ok_at: at(6, 55),
  check_failed: false,
  check_error: null,
  reason: null,
  installed: null,
  idle: true,
  desktop: null,
};
const auto = {
  enabled: true,
  reason: null,
  phase: "idle",
  version: "0.9.92",
  core: null as string | null,
  plugins: {} as Record<string, string>,
  seconds_left: null as number | null,
  apply_at: null as string | null,
  next_window_at: null as string | null,
  postponements: 0,
  message: "hz is up to date: 0.9.92, updated automatically." as string | null,
  development: null,
  held: null,
  by_hand: [],
  holds: [],
  plugins_held: [] as string[],
  checked_at: at(6, 57),
  core_checked: true,
  plugins_checked: true,
  core_held: "0.9.93" as string | null,
  error: null as string | null,
  last_failure: null as { at: string; reason: string } | null,
};
const current = (distribution: string, installed: string, migrates = false) => ({
  distribution,
  installed,
  target: null,
  action: "current",
  detail: migrates
    ? `Installed from git; moves to release ${installed} on PyPI, the files of its GitHub release, then it follows the package index. Its settings stay.`
    : "",
  moves_to: migrates ? `${distribution}>=${installed}` : null,
});
const plan = {
  current: "0.9.92",
  latest: "0.9.94",
  core: "hz 0.9.92 → 0.9.94.",
  desktop: true,
  desktop_running: true,
  desktop_variant: "native",
  daemon: true,
  token: "plan-0.9.94",
  plugins: [
    current("heinzel-clock", "0.9.17"),
    current("heinzel-resource", "0.1.9"),
    current("heinzel-tailscale", "0.9.12"),
    current("heinzel-theme", "0.1.7"),
    current("heinzel-google", "0.9.17", true),
    current("heinzel-sf", "0.1.1"),
    current("heinzel-example", "0.5.4", true),
    current("heinzel-weather", "0.7.1", true),
    { distribution: "heinzel-sm", installed: "0.4.4", target: "0.4.5", action: "update", detail: "", moves_to: null },
    current("heinzel-hm", "0.3.45"),
  ],
};
const nothingNewer = { ...plan, latest: "0.9.92", core: "hz 0.9.92 is up to date.", token: "plan-none" };
const upToDate = { ...status, latest: "0.9.92", available: false };
const idle = { ...auto, message: null, core_held: null };

type Facts = { status: object; auto: object; plan: object | "never" | "unread" };
const STATES: Record<string, Facts> = {
  // The owner's Mac: collapsed (A), details while the plan is still read (B), details with the plan (C).
  A: { status, auto, plan },
  B: { status, auto, plan: "never" },
  C: { status, auto, plan },
  // The plan can't be read: words and a way to try again, never an endless wait.
  unread: { status, auto, plan: "unread" },
  // 0.9.94 passed its checks: it installs by itself, with the plugin, at a named time.
  ready: {
    status,
    auto: {
      ...idle,
      phase: "countdown",
      core: "0.9.94",
      plugins: { "heinzel-sm": "0.4.5" },
      seconds_left: 2400,
      apply_at: at(7, 45),
    },
    plan,
  },
  "ready-later": { status, auto: { ...idle, phase: "waiting", core: "0.9.94", next_window_at: at(9, 30) }, plan },
  current: {
    status: upToDate,
    auto: idle,
    plan: { ...nothingNewer, plugins: plan.plugins.map((p) => current(p.distribution, p.installed)) },
  },
  manual: {
    status,
    auto: { ...idle, enabled: false, phase: "off", reason: "Automatic updates are off.", checked_at: null },
    plan,
  },
  "auto-failed": {
    status,
    auto: {
      ...idle,
      phase: "waiting",
      core: "0.9.94",
      next_window_at: at(12, 40),
      last_failure: { at: at(6, 40), reason: "The new version did not start, so the old one was put back." },
    },
    plan,
  },
  unknown: {
    status: {
      ...upToDate,
      check_failed: true,
      check_error: "GitHub could not be reached.",
      last_ok_at: at(22, 10, 14),
    },
    auto: { ...idle, core_checked: false, plugins_checked: false, error: "GitHub could not be reached." },
    plan: "unread",
  },
};
const facts = STATES[state] ?? STATES.A;
if (!facts) throw new Error("Unknown fixture state");

const setting = (key: string, value: unknown) => ({
  section: "hz",
  key,
  value,
  default: value,
  source: "default",
  env: `HZ_${key.toUpperCase()}`,
  description: key,
});
const config = {
  files: [],
  can_reveal: false,
  file_manager: "Finder",
  settings: [
    setting("auto_update", state !== "manual"),
    setting("update_check", true),
    setting("update_channel", "stable"),
  ],
};
const sse = (event: string, data: unknown) =>
  new Response(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`, {
    headers: { "Content-Type": "text/event-stream" },
  });

window.fetch = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
  const request = input instanceof Request ? input : new Request(input, init);
  const url = new URL(request.url);
  if (url.pathname === "/api/update-status") return Response.json(facts.status);
  if (url.pathname.startsWith("/api/auto-update")) return Response.json(facts.auto);
  if (url.pathname === "/api/system/config/show") return Response.json(config);
  if (url.pathname === "/api/stream/system/update" && url.searchParams.get("preview") === "true") {
    if (facts.plan === "never")
      return new Promise<Response>((_resolve, reject) => {
        request.signal.addEventListener("abort", () => reject(request.signal.reason));
      });
    if (facts.plan === "unread") return sse("error", { error: "GitHub could not be reached." });
    return sse("result", {
      data: {
        before: "0.9.92",
        after: "0.9.92",
        latest: (facts.plan as typeof plan).latest,
        updated: false,
        previewed: true,
        message: "This was a preview; nothing was changed.",
        plan: facts.plan,
      },
    });
  }
  // Nothing here installs: every other call is refused.
  return Response.json({ error: `the fixture has no answer for ${url.pathname}` }, { status: 404 });
};

sessionStorage.setItem("hz.token", "fixture-session");
const root = document.getElementById("root");
if (!root) throw new Error("Missing fixture root");
createRoot(root).render(
  <Providers client={queryClient()}>
    <MemoryRouter>
      <div className="flex min-h-screen flex-col bg-background text-foreground">
        <main className="flex-1 p-3">
          <h1>Update panel: state {state}</h1>
        </main>
        <footer className="flex h-12 items-center justify-end gap-2 border-t-[0.5px] border-foreground/20 px-4 text-ui text-muted-foreground">
          <span className="mr-auto">v0.9.92</span>
          <UpdateStatus />
        </footer>
      </div>
      <OperationDialog />
    </MemoryRouter>
  </Providers>,
);

// Open the pane (a click pins it), then its details, the way a person would.
const until = async (find: () => HTMLElement | null | undefined) => {
  for (let tries = 0; tries < 100; tries++) {
    const found = find();
    if (found) return found;
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
  return null;
};
if (params.get("open") === "1")
  void (async () => {
    (await until(() => document.querySelector<HTMLElement>("footer button:not([disabled])")))?.click();
    if (params.get("details") !== "1") return;
    (await until(() => document.querySelector<HTMLElement>("[data-footer-pane] details > summary")))?.click();
    if (params.get("newest") === "1")
      (await until(() => document.querySelector<HTMLElement>("[data-footer-pane] details details > summary")))?.click();
  })();
