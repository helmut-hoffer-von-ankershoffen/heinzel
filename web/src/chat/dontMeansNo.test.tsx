// "Don't" on the check-in card means no: the card is closed, the head waits for nobody, and nothing asks again after a
// reload. A no that could not be kept says so, and the question stays.
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it } from "vitest";
import { t } from "@/i18n";
import { shell } from "@/test/fixtures";
import { sessionId } from "@/test/heinzelPage";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const HASH = "a".repeat(64);
const schedule = {
  summary: "Five-minute check-in",
  cron: "*/5 * * * *",
  timezone: "Europe/Berlin",
  status: "proposed",
  contract_version: 1,
  revision: 1,
  preview_hash: HASH,
};
const action = {
  id: "a1",
  tool: "heinzel_schedule_control",
  module: "heinzel",
  operation: "schedule-control",
  command: "hz heinzel schedule-control",
  arguments: {
    session_id: sessionId,
    request_id: "approval-request",
    expected_revision: 1,
    action: "activate",
    expected_contract_version: 1,
    expected_preview_hash: HASH,
  },
  status: "pending",
  mcp_authorized: false,
};
const review = {
  id: "0123456789abcdef",
  personal_session_id: sessionId,
  title: "Check-in approval",
  messages: [],
  actions: [action],
  costs: { spent_usd: 0, session_max_usd: 2, message_max_usd: 0.2 },
};

/** A small hz that keeps the schedule and what became of the question; `decline` answers the press on "Don't". */
function hz(decline: (keep: () => object) => unknown) {
  let proposed: typeof schedule | null = null;
  let asked = review;
  return mockApi({
    ...shell,
    "/api/system/runner/chat/heinzel-actions": () => [],
    "/api/heinzel/session": () => ({ session_id: sessionId, name: "Helmi", messages: [], schedule: proposed }),
    "/api/heinzel/sessions": () => ({
      sessions: [
        {
          session_id: sessionId,
          name: "Helmi",
          state: "proposed",
          last_seq: 1,
          updated_at: "2026-12-25T09:00:00Z",
          activity: proposed ? "waiting_for_you" : "idle",
          waiting_count: proposed ? 1 : 0,
        },
      ],
    }),
    "/api/heinzel/propose-check-in": () => {
      proposed = schedule;
      return { session_id: sessionId, name: "Helmi", messages: [], schedule: proposed };
    },
    "/api/system/runner/chat/propose-schedule-control": () => asked,
    "/api/system/runner/chat/show": () => asked,
    "/api/system/runner/chat/decline": () =>
      decline(() => {
        proposed = null;
        asked = { ...review, actions: [{ ...action, status: "declined" }] };
        return asked;
      }),
  });
}

/** More, Five-minute check-in, Propose, Review: as a person comes to the question. */
async function ask() {
  const view = renderAt(`/heinzel?chat=${sessionId}`);
  fireEvent.click(await screen.findByRole("button", { name: "More: search, about, tools, check-in" }));
  const menu = within(await screen.findByRole("dialog", { name: "More" }));
  fireEvent.click(menu.getByRole("button", { name: "Five-minute check-in" }));
  fireEvent.click(await screen.findByRole("button", { name: "Propose check-in schedule" }));
  fireEvent.click(await screen.findByRole("button", { name: "Review activation in chat" }));
  await screen.findByRole("heading", { name: "Review this schedule change" });
  await screen.findByRole("button", { name: /^Helmi, Waiting for you\./ });
  return view;
}
const card = () => screen.queryByRole("region", { name: "Five-minute check-in" });

beforeEach(() => {
  localStorage.clear();
  sessionStorage.setItem("hz.token", "test-token");
});
afterEach(() => sessionStorage.clear());

it("closes the card on Don't, waits for nobody, and does not ask again after a reload", async () => {
  hz((keep) => keep());
  const { unmount } = await ask();
  fireEvent.click(screen.getByRole("button", { name: "Don’t" }));
  await waitFor(() => expect(card()).not.toBeInTheDocument());
  expect(await screen.findByRole("button", { name: /^Helmi, New\./ })).toBeInTheDocument();

  unmount();
  renderAt(`/heinzel?chat=${sessionId}`);
  await screen.findByRole("button", { name: /^Helmi, New\./ });
  expect(card()).not.toBeInTheDocument();
});

it("says when the no could not be kept, and leaves the question where it is", async () => {
  hz(() => ({ status: 400, body: { error: "The answer could not be saved" } }));
  await ask();
  fireEvent.click(screen.getByRole("button", { name: "Don’t" }));
  expect(await screen.findByText(t("durable.scheduleFailed"))).toBeInTheDocument();
  await waitFor(() => expect(screen.getByRole("button", { name: "Don’t" })).toBeEnabled());
  expect(card()).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /^Helmi, Waiting for you\./ })).toBeInTheDocument();
});
