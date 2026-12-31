// What a late answer brings for one Heinzel never touches the address of another one, and waits where it belongs.
import { QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { createMemoryRouter, useLocation } from "react-router";
import { RouterProvider } from "react-router/dom";
import { beforeEach, expect, it } from "vitest";
import { keys } from "@/api/keys";
import { dropSessionToken } from "@/api/token";
import { queryClient } from "@/app/providers";
import { AgentContractAcceptance } from "@/chat/AgentContractAcceptance";
import { AgentScheduleReview } from "@/chat/AgentScheduleReview";
import { ConnectedReadReview } from "@/chat/ConnectedReadReview";
import { NotificationPanel } from "@/chat/NotificationPanel";
import { shell } from "@/test/fixtures";
import { ownComputer } from "@/test/ownComputer";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { useReviewLink } from "./address";

const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const fritz = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW";
const chat = {
  id: "0123456789abcdef",
  personal_session_id: helmi,
  title: "Check-in approval",
  messages: [],
  actions: [],
  costs: { spent_usd: 0, session_max_usd: 2, message_max_usd: 0.2 },
};

let respond: (() => void) | undefined;
async function answer() {
  await waitFor(() => expect(respond).toBeDefined());
  await act(async () => respond?.());
}
/** The answer hz gives when `answer` is called. */
const late = (value: object) => () =>
  new Promise((resolve) => {
    respond = () => resolve(value);
  });

type Router = ReturnType<typeof createMemoryRouter>;
const at = ({ state: { location } }: Router) => location.pathname + location.search;
const go = (router: Router, to: string) => act(async () => router.navigate(to));

beforeEach(() => {
  respond = undefined;
  ownComputer();
  localStorage.clear();
  sessionStorage.clear();
  sessionStorage.setItem("hz.token", "test-token");
});

it("keeps a late review of one Heinzel for its chat, and leaves the chat of another one alone", async () => {
  const schedule = {
    summary: "Five-minute check-in",
    cron: "*/5 * * * *",
    timezone: "Europe/Berlin",
    status: "proposed",
    contract_version: 1,
    revision: 1,
    preview_hash: "a".repeat(64),
  };
  mockApi({
    ...shell,
    "/api/heinzel/session": (request: Request) =>
      new URL(request.url).searchParams.get("session_id") === fritz
        ? { session_id: fritz, name: "Fritz", messages: [] }
        : { session_id: helmi, name: "Helmi", messages: [], schedule },
    "/api/system/runner/chat/propose-schedule-control": late(chat),
    "/api/system/runner/chat/show": chat,
  });
  const { router } = renderAt(`/heinzel?chat=${helmi}`);
  const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
  fireEvent.click(await panel.findByRole("button", { name: "Review activation in chat" }));
  await go(router, `/doctor?chat=${fritz}`);
  await screen.findByLabelText("Message Fritz");
  await answer();
  expect(at(router)).toBe(`/doctor?chat=${fritz}`);
  await go(router, `/doctor?chat=${helmi}`);
  await waitFor(() => expect(at(router)).toBe(`/doctor?chat=${helmi}&approval-chat=${chat.id}`));
});

it("does not lock the chat of another Heinzel with a late check-in, which waits in its own chat", async () => {
  const agentPending = { request_id: "stable-runner-request", message: "Notify me" };
  const draft = { version: 1, session_id: helmi, text: "Notify me", pending: null, agentPending, checkInRequest: null };
  localStorage.setItem(`hz.durable.composer.${helmi}`, JSON.stringify(draft));
  mockApi({
    ...shell,
    "/api/heinzel/session": (request: Request) => {
      const id = new URL(request.url).searchParams.get("session_id");
      return { session_id: id, name: id === fritz ? "Fritz" : "Helmi", messages: [] };
    },
    "/api/system/runner/chat/open-check-in": late(chat),
    "/api/system/runner/chat/show": chat,
  });
  const { router } = renderAt(`/heinzel?chat=${helmi}`);
  const retry = await screen.findByRole("button", { name: "Retry the same message" });
  await waitFor(() => expect(retry).toBeEnabled());
  fireEvent.click(retry);
  await go(router, `/heinzel?chat=${fritz}`);
  const field = await screen.findByLabelText("Message Fritz");
  await answer();
  fireEvent.change(field, { target: { value: "Hello" } });
  expect(at(router)).toBe(`/heinzel?chat=${fritz}`);
  const panel = within(screen.getByRole("complementary", { name: "Chat" }));
  expect(panel.getByRole("button", { name: "Send" })).toBeEnabled();
  await go(router, `/heinzel?chat=${helmi}`);
  await waitFor(() => expect(at(router)).toBe(`/heinzel?chat=${helmi}&agent-chat=${chat.id}`));
});

const terms = { session_id: helmi, request_id: "r1", title: "Morning digest" };
const notice = { ...terms, topic: "example", body: "A draft", status: "proposed", delivery: "local-notification" };
const review = { session: helmi, provider_scopes: [], fixed_arguments: {} };
const read = { request_id: "r1", revision: 1, capability: "example", method: "read", review };
const reviews = {
  terms: [
    <AgentContractAcceptance key="" sessionId={helmi} proposal={terms as never} />,
    "Review these terms",
    { "contract-chat": chat.id },
    {
      "/api/heinzel/agent-contract-review": { proposal: terms, accepted: false },
      "/api/system/runner/chat/propose-agent-contract": late(chat),
    },
  ],
  "a notice": [
    <NotificationPanel key="" sessionId={helmi} />,
    "Review notification",
    { "notification-chat": chat.id },
    {
      "/api/heinzel/notification-proposals": {
        session_id: helmi,
        items: [{ request_id: "r1", seq: 1 }],
        next_cursor: null,
      },
      "/api/heinzel/notification-proposal": () => ({ body: notice }),
      "/api/system/runner/chat/propose-agent-notification": late(chat),
    },
  ],
  "a schedule": [
    <AgentScheduleReview key="" sessionId={helmi} proposal={terms as never} />,
    "Review this schedule",
    { "schedule-chat": chat.id, "schedule-request": "r1" },
    {
      "/api/heinzel/agent-schedule": { binding: terms, status: "proposed" },
      "/api/system/runner/chat/propose-agent-schedule-review": late(chat),
    },
  ],
  "a source": [
    <ConnectedReadReview key="" sessionId={helmi} />,
    "Review access",
    { "connected-chat": chat.id },
    {
      "/api/heinzel/connected-read-options": [],
      "/api/heinzel/connected-read-state": { session_id: helmi, status: "proposed", proposal: read, descriptor: null },
      "/api/heinzel/connected-read-review": read,
      "/api/system/runner/chat/propose-connected-read-review": late(chat),
    },
  ],
} satisfies Record<string, [ReactNode, string, Record<string, string>, object]>;

/** The page of a Heinzel, whose tab "Done" shows `part` of Helmi. */
function Page({ part }: { part: ReactNode }) {
  const { pathname, search } = useLocation();
  return pathname === `/heinzel/${helmi}` && !search.includes("inside=now") ? part : "Elsewhere";
}
function show(element: ReactNode, path: string, client = queryClient()) {
  const router = createMemoryRouter([{ path: "*", element }], { initialEntries: [path] });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

for (const [what, [part, button, brings, routes]] of Object.entries(reviews))
  it.each([
    ["the page of another Heinzel", `/heinzel/${fritz}?inside=done`],
    ["another tab", `/heinzel/${helmi}?inside=now`],
  ])(`leaves %s alone when the review of ${what} comes late, and has it in "Done"`, async (_, elsewhere) => {
    mockApi({ "/api/system/runner/chat/show": chat, ...routes });
    const done = `/heinzel/${helmi}?inside=done`;
    const router = show(<Page part={part} />, done);
    await waitFor(() => expect(screen.getByRole("button", { name: button })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: button }));
    await go(router, elsewhere);
    await answer();
    expect(at(router)).toBe(elsewhere);
    await go(router, done);
    await waitFor(() => expect(at(router)).toBe(`${done}&${new URLSearchParams(brings)}`));
  });

it.each([
  ["away", "newer"],
  ["away", "earlier"],
  ["still here", "newer"],
  ["still here", "earlier"],
  ["signed out", "newer"],
])("keeps the most recently requested schedule review while %s, %s answer first", async (mode, first) => {
  const earlier = { ...terms, request_id: "earlier" };
  const newer = { ...terms, request_id: "newer", title: "Evening digest" };
  const pending = new Map<string, () => void>();
  const requestId = (request: Request) => new URL(request.url).searchParams.get("request_id") ?? "";
  mockApi({
    "/api/heinzel/agent-schedule": (request: Request) => ({
      binding: requestId(request) === earlier.request_id ? earlier : newer,
      status: "proposed",
    }),
    "/api/system/runner/chat/propose-agent-schedule-review": (request: Request) =>
      new Promise((resolve) => {
        const id = requestId(request);
        pending.set(id, () => resolve({ ...chat, id }));
      }),
    "/api/system/runner/chat/show": (request: Request) => ({
      ...chat,
      id: new URL(request.url).searchParams.get("session"),
    }),
  });
  const part = [earlier, newer].map((proposal) => (
    <AgentScheduleReview key={proposal.request_id} sessionId={helmi} proposal={proposal as never} />
  ));
  const done = `/heinzel/${helmi}?inside=done`;
  const router = show(<Page part={part} />, done);
  const buttons = await waitFor(() => {
    const rows = screen.getAllByRole("button", { name: "Review this schedule" });
    expect(rows).toHaveLength(2);
    return rows;
  });
  for (const [i, button] of buttons.entries()) {
    await waitFor(() => expect(button).toBeEnabled());
    fireEvent.click(button);
    await waitFor(() => expect(pending.size).toBe(i + 1));
  }
  if (mode === "away") await go(router, `/heinzel/${helmi}?inside=now`);
  if (mode === "signed out") await act(async () => dropSessionToken());
  for (const id of [first, first === "newer" ? "earlier" : "newer"]) {
    expect(pending.has(id)).toBe(true);
    await act(async () => pending.get(id)?.());
  }
  if (mode === "away") await go(router, done);
  expect(at(router)).toBe(mode === "signed out" ? done : `${done}&schedule-chat=newer&schedule-request=newer`);
});

it("keeps a newer review that was opened in the same Heinzel's Done tab", async () => {
  const [part, button, , routes] = reviews.terms;
  const newer = { ...chat, id: "fedcba9876543210" };
  mockApi({ "/api/system/runner/chat/show": newer, ...routes });
  const done = `/heinzel/${helmi}?inside=done`;
  const router = show(<Page part={part} />, done);
  await waitFor(() => expect(screen.getByRole("button", { name: button })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: button }));
  const next = `${done}&contract-chat=${newer.id}`;
  await go(router, next);
  await answer();
  expect(at(router)).toBe(next);
});

it("leaves the source review of another Heinzel open when a proposal is recorded late", async () => {
  const option = { capability: "calendar", method: "events", provider: "example", window_parameter: null };
  mockApi({
    "/api/heinzel/connected-read-options": [option],
    "/api/heinzel/connected-read-state": { session_id: helmi, status: "none", proposal: null, descriptor: null },
    "/api/heinzel/latest-source-suggestion-view": () => null,
    "/api/heinzel/propose-connected-read": late(read),
  });
  const router = show(<Page part={<ConnectedReadReview sessionId={helmi} />} />, `/heinzel/${helmi}?inside=done`);
  fireEvent.change(await screen.findByLabelText("Read operation"), { target: { value: "calendar.events" } });
  fireEvent.click(screen.getByRole("button", { name: "Prepare review" }));
  const other = `/heinzel/${fritz}?connected-chat=of-fritz`;
  await go(router, other);
  await answer();
  expect(at(router)).toBe(other);
});

function Late() {
  const begin = useReviewLink(helmi, "agent-chat");
  return (
    <button type="button" onClick={() => begin()({ "agent-chat": "late" })}>
      Late
    </button>
  );
}
it.each([
  ["it is the usual one", [helmi], "?agent-chat=late"],
  ["another one is the usual one", [fritz, helmi], ""],
])("without a chat in the address, writes only when %s", async (_, [usual, ...others], search) => {
  const client = queryClient();
  const sessions = [...others, usual].map((session_id) => ({ session_id, state: "awake" }));
  client.setQueryData(keys.heinzel.sessions, { sessions });
  const router = show(<Late />, "/doctor", client);
  fireEvent.click(screen.getByRole("button", { name: "Late" }));
  await waitFor(() => expect(at(router)).toBe(`/doctor${search}`));
});

it("forgets a waiting review when the person signs out", async () => {
  const router = show(<Late />, `/?chat=${fritz}`);
  fireEvent.click(screen.getByRole("button", { name: "Late" }));
  await act(async () => dropSessionToken());
  await go(router, `/?chat=${helmi}`);
  expect(at(router)).toBe(`/?chat=${helmi}`);
});

it("leaves alone the chat somebody has just gone to, though it is not drawn yet", async () => {
  const router = show(<Late />, `/?chat=${helmi}`);
  await act(async () => {
    void router.navigate(`/?chat=${fritz}`);
    fireEvent.click(screen.getByRole("button", { name: "Late" }));
  });
  expect(at(router)).toBe(`/?chat=${fritz}`);
});

it("makes a new Heinzel beside the chat somebody has just gone to, though it is not drawn yet", async () => {
  mockApi({
    ...shell,
    "/api/heinzel/session": (request: Request) => ({
      session_id: new URL(request.url).searchParams.get("session_id"),
      name: "Helmi",
      messages: [],
    }),
    "/api/heinzel/sessions": { sessions: [{ session_id: helmi, name: "Helmi", state: "awake" }] },
  });
  const { router } = renderAt(`/doctor?chat=${helmi}`);
  fireEvent.click(await screen.findByRole("button", { name: /^Helmi.*\. Switch Heinzel$/ }));
  const make = await screen.findByRole("button", { name: "New Heinzel" });
  await act(async () => {
    void router.navigate(`/doctor?chat=${fritz}`);
    fireEvent.click(make);
  });
  expect(at(router)).toBe(`/heinzel?chat=${fritz}&create=1`);
});
