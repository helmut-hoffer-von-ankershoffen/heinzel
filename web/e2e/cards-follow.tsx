// The whole app on Today with made-up answers: a card with pages, two plain ones, a notice, the notifications, a meeting
// and a question that waits for a yes or a no. `?mode=dark` turns dark mode on. `window.hz` tells the walk what was
// asked, and `hz.refuse` makes the next hiding fail.
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createMemoryRouter, RouterProvider } from "react-router";
import { routes } from "../src/App";
import { Providers, queryClient } from "../src/app/providers";
import { FIXTURES } from "../src/calendar/fixtures";
import { grabStrips } from "../src/lib/grabStrips";
import { focusPressedButtons } from "../src/lib/pressFocus";
import { noTeam, shell } from "../src/test/fixtures";
import { ask, heinzelJobs, pip } from "../src/test/jobs";
import "../src/index.css";

sessionStorage.setItem("hz.token", "fixture-session");
localStorage.setItem("hz.onboarding", JSON.stringify({ step: "look", visited: ["look"], closed: true }));
const dark = new URLSearchParams(location.search).get("mode") === "dark";
document.documentElement.classList.toggle("dark", dark);
document.documentElement.style.colorScheme = dark ? "dark" : "light";

const hz = { asked: [] as string[], refuse: false };
Object.assign(globalThis, { hz });

const look = { age: "grown", build: "regular", accessories: ["scarf"], hat: "teal" };
const card = (id: string, widget: object, more: object = {}) => ({
  id: `made:${id}`,
  module: "made",
  plugin: "heinzel-made",
  order: 1,
  refresh: 300,
  slots: { today: true },
  problem: null,
  widget,
  ...more,
});
const page = (title: string, body: string) => ({ kind: "card", title, body });
const cards = [
  card("garden", page("The garden", "The plums are ripe. Water the beans in the evening, it stays dry until Friday.")),
  card("weather", page("Weather", "Clear, 18°"), {
    views: [
      { id: "now", label: "Now", widget: page("Weather", "Clear, 18°. A light wind from the west.") },
      { id: "days", label: "Days", widget: page("Weather", "Dry until Friday, then rain.") },
      { id: "wind", label: "Wind", widget: page("Weather", "Calm in the morning.") },
    ],
  }),
  card("library", page("The library", "Two books are due on Monday.")),
];
const at = new Date(Date.now() - 3_600_000).toISOString();
const notice = {
  id: "2026-1",
  kind: "failed",
  title: "The backup did not run",
  body: "The disk was not there at 03:00.",
  route: "/doctor",
  command: "hz system doctor",
  key: "backup",
  urgent: false,
  at,
  due: at,
  popup: true,
  held: null,
  delivered_by: null,
  delivered_at: null,
};
const session = {
  session_id: pip,
  heinzel_id: pip,
  kind: "heinzel",
  name: "Pip",
  appearance: look,
  profile_revision: 1,
  contract_version: null,
  state: "awake",
  last_seq: 1,
  messages: [],
  pending_actions: [],
  questions: [],
  contracts: [],
  attachments: [],
  costs: { spent_usd: 0, session_max_usd: 2, message_max_usd: 0.2, unknown_turns: 0 },
  schedule: null,
  has_more: false,
};

const hidden = new Set<string>();
const listed = () =>
  cards.map(({ id, module, widget }) => ({
    id,
    module,
    kind: "widget",
    title: (widget as { title: string }).title,
    slots: { today: !hidden.has(id) },
    defaults: { today: true },
  }));

const answers: Record<string, unknown | ((query: URLSearchParams) => unknown)> = {
  ...shell,
  "/api/team/show": noTeam,
  "/api/system/daemon/jobs": [],
  "/api/system/doctor": { status: "up", checks: {}, headline: null },
  "/api/org/meetings": FIXTURES["now-on-time-then"],
  "/api/system/notify/list": { notices: [notice] },
  "/api/system/ui/status": [],
  "/api/system/ui/actions": [],
  "/api/system/ui/widgets": (query: URLSearchParams) =>
    cards.filter(({ id }) => !hidden.has(id) && id === (query.get("item") ?? id)),
  "/api/system/ui/list": listed,
  "/api/system/ui/hide": (query: URLSearchParams) => {
    if (hz.refuse) return new Response(JSON.stringify({ error: "The settings can't be written" }), { status: 409 });
    hidden.add(query.get("item") ?? "");
    return listed();
  },
  "/api/system/ui/show": (query: URLSearchParams) => {
    hidden.delete(query.get("item") ?? "");
    return listed();
  },
  "/api/heinzel/sessions": {
    sessions: [
      {
        session_id: pip,
        name: "Pip",
        appearance: look,
        state: "awake",
        last_seq: 1,
        updated_at: at,
        waiting_count: 1,
        runs_last_hour: 0,
        queued_runs: 0,
        last_run_failed: false,
        last_approved_at: null,
        activity: "waiting_for_you",
      },
    ],
  },
  "/api/heinzel/session": session,
  "/api/heinzel/new-chat": session,
  "/api/heinzel/data-rights": {
    session_id: pip,
    ai: "Claude Code",
    allowed: [],
    questions: [],
    missed: [],
    kept_in: null,
  },
  "/api/heinzel/latest-scheduled-agent-proposal": null,
  "/api/heinzel/latest-profile-proposal": null,
  "/api/heinzel/latest-source-suggestion-view": null,
  "/api/heinzel/latest-source-set-suggestion-view": null,
  "/api/heinzel/latest-schedule-suggestion-view": null,
  "/api/heinzel/connected-read-set-proposal": null,
  "/api/heinzel/connected-read-state": { session_id: pip, status: "none", proposal: null },
  "/api/heinzel/connected-read-options": [],
  "/api/heinzel/release-draft-activity": [],
  "/api/system/runner/chat/heinzel-actions": [],
  "/api/heinzel/jobs": heinzelJobs({ asks: [ask()] }),
};

window.fetch = async (input, init) => {
  const request = input instanceof Request ? input : new Request(input, init);
  const url = new URL(request.url);
  if (!url.pathname.startsWith("/api/")) return new Response(null, { status: 404 });
  const path = url.pathname.replace("/api/stream/", "/api/");
  if (request.method === "POST") hz.asked.push(`${path}${url.search}`);
  const known = answers[path];
  const body = typeof known === "function" ? known(url.searchParams) : known;
  if (body instanceof Response) return body;
  return body === undefined
    ? Response.json({ error: `no answer for ${path}` }, { status: 404 })
    : Response.json(body, { status: 200 });
};

const root = document.getElementById("root");
if (!root) throw new Error("Missing fixture root");
grabStrips();
focusPressedButtons();
createRoot(root).render(
  <StrictMode>
    <Providers client={queryClient()}>
      <RouterProvider router={createMemoryRouter(routes, { initialEntries: ["/"] })} />
    </Providers>
  </StrictMode>,
);
