// The older records of a Heinzel: one closed fold with only what holds something, and nothing at all without a record.
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it } from "vitest";
import { renderPage, sessionId, snapshot } from "@/test/heinzelPage";
import { expectAccessible, mockApi } from "@/test/render";
import { ReviewsSection } from "./ReviewsSection";

afterEach(() => sessionStorage.clear());

const nothing: Record<string, unknown> = {
  "/api/heinzel/latest-scheduled-agent-proposal": () => null,
  "/api/heinzel/personal-artifacts": { session_id: sessionId, artifacts: [] },
  "/api/heinzel/notification-proposals": { session_id: sessionId, items: [], next_cursor: null },
  "/api/heinzel/connected-read-options": () => [],
  "/api/heinzel/connected-read-state": { session_id: sessionId, status: "none", proposal: null },
  "/api/heinzel/latest-source-suggestion-view": () => null,
  "/api/heinzel/connected-read-set-proposal": () => null,
  "/api/heinzel/latest-source-set-suggestion-view": () => null,
  "/api/heinzel/skill-drafts": { session_id: sessionId, items: [], next_cursor: null },
  "/api/heinzel/agent-schedules": { session_id: sessionId, items: [], next_cursor: null },
  "/api/heinzel/latest-schedule-suggestion-view": () => null,
  "/api/heinzel/release-draft-activity": () => [],
};
const file = {
  session_id: sessionId,
  request_id: "file-1",
  provider: "google",
  provenance: "principal-submitted",
  kind: "document",
  ref: "https://docs.google.com/document/d/abcdefghijk/edit",
};
const show = (more: Record<string, unknown> = {}, path?: string) => {
  const api = mockApi({ ...nothing, ...more });
  const page = renderPage(<ReviewsSection snapshot={{ ...snapshot, contracts: [] }} busy={false} />, path);
  return { ...api, ...page };
};
const read = (calls: Request[], name: string) => calls.some((call) => new URL(call.url).pathname.endsWith(name));

it("is not there when no record holds anything", async () => {
  const { calls, container, client } = show();
  await waitFor(() => expect(read(calls, "/release-draft-activity")).toBe(true));
  await waitFor(() => expect(client.isFetching()).toBe(0));
  expect(container).toBeEmptyDOMElement();
});

it("is one closed fold, and inside stands only what holds something", async () => {
  const { container } = show({
    "/api/heinzel/personal-artifacts": { session_id: sessionId, artifacts: [file] },
  });
  const region = await screen.findByRole("region", { name: "Older records" });
  expect(region.querySelector("details")).not.toHaveAttribute("open");
  expect(within(region).queryByText("Associated files")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("heading", { name: "Older records" }));
  expect(await screen.findByRole("heading", { name: "Associated files" })).toBeInTheDocument();
  expect(await screen.findByRole("link", { name: "Google Doc · abcdefghijk" })).toBeInTheDocument();
  expect(region).not.toHaveTextContent(/could not|Notification drafts|Connected read|Skill draft|Recurring|Release/i);
  await expectAccessible(container);
});

it("opens for the review a link is about", async () => {
  show({}, `/heinzel/${sessionId}?connected-chat=chat-1`);
  const region = await screen.findByRole("region", { name: "Older records" });
  expect(region.querySelector("details")).toHaveAttribute("open");
  expect(await screen.findByRole("region", { name: "Connected read review" })).toBeInTheDocument();
});

it("does not hide a record because its read failed", async () => {
  show({ "/api/heinzel/personal-artifacts": { status: 500, body: { error: "away" } } });
  await userEvent.click(await screen.findByRole("heading", { name: "Older records" }));
  expect(await screen.findByText("Associations could not be loaded or validated.")).toBeInTheDocument();
});

it("keeps a request this tab has not finished in reach", async () => {
  sessionStorage.setItem(`hz.skill-draft.pending.${sessionId}`, "{}");
  show();
  await userEvent.click(await screen.findByRole("heading", { name: "Older records" }));
  expect(await screen.findByText("Skill draft")).toBeInTheDocument();
});
