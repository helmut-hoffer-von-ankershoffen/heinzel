// The Heinzel's page at /heinzel/:id: every section in its order, focus on the heading, and the reviews the chat's old
// Details held, now here.
import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import { renderPage, sessionId, snapshot } from "@/test/heinzelPage";
import { heinzelJobs } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { HeinzelPage } from "./HeinzelPage";

afterEach(() => sessionStorage.clear());

const sessions = {
  sessions: [
    {
      session_id: sessionId,
      name: "Helmi",
      state: "awake",
      last_seq: 1,
      updated_at: "2026-11-14T09:00:00Z",
      waiting_count: 0,
      runs_last_hour: 0,
      queued_runs: 0,
      last_run_failed: false,
      last_approved_at: null,
      activity: "proud",
    },
  ],
};

describe("the Heinzel's page", () => {
  it("shows its sections in order and moves focus to its heading", async () => {
    mockApi({
      "/api/heinzel/session": snapshot,
      "/api/heinzel/sessions": sessions,
      "/api/heinzel/jobs": heinzelJobs(),
      "/api/heinzel/changes": { session_id: sessionId, changes: [], more: false },
    });
    const { container } = renderPage(<HeinzelPage />);
    const heading = await screen.findByRole("heading", { name: "Helmi, your Heinzel", level: 1 });
    await waitFor(() => expect(heading).toHaveFocus());
    expect(await screen.findByText("Done and proud", { selector: "h1 + p" })).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Jobs" })).toBeInTheDocument();
    const order = screen.getAllByRole("heading", { level: 2 }).map((item) => item.textContent);
    expect(order).toEqual([
      "What is Helmi there for?",
      "Jobs",
      "What it may use",
      "How it is doing",
      "Look and name",
      "Pause or retire",
      "Older arrangements",
      "Older records",
    ]);
    // The old Details view is gone: no disclosure called Details, and no cron text or hash anywhere.
    expect(screen.queryByText("Details", { exact: true })).not.toBeInTheDocument();
    expect(container).not.toHaveTextContent("c".repeat(16));
    await expectAccessible(container);
  });

  it("says nothing of terms and schedules to a Heinzel that never had them", async () => {
    mockApi({
      "/api/heinzel/session": { ...snapshot, schedule: null },
      "/api/heinzel/sessions": sessions,
      "/api/heinzel/jobs": heinzelJobs({ role: "" }),
      "/api/heinzel/changes": { session_id: sessionId, changes: [], more: false },
      "/api/heinzel/latest-scheduled-agent-proposal": null,
    });
    const { container } = renderPage(<HeinzelPage />);
    expect(await screen.findByText("No job yet. Helmi does something only when you write to it.")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: "Give it a job" })).toBeVisible());
    expect(screen.queryByText("Older arrangements")).not.toBeInTheDocument();
    expect(container).not.toHaveTextContent(/no schedule|use a tool you did not approve|no terms/i);
  });

  it("leaves the focus in a menu opened while the page loaded, so the menu stays open", async () => {
    mockApi({ "/api/heinzel/session": snapshot, "/api/heinzel/sessions": sessions });
    const menu = document.body.appendChild(document.createElement("div"));
    menu.setAttribute("role", "dialog");
    const item = menu.appendChild(document.createElement("button"));
    item.focus();
    renderPage(<HeinzelPage />);
    await screen.findByRole("heading", { name: "Helmi, your Heinzel", level: 1 });
    expect(await screen.findByText("Done and proud", { selector: "h1 + p" })).toBeInTheDocument();
    expect(item).toHaveFocus();
    menu.remove();
  });

  it("reads the lifecycle word while the list has not answered", async () => {
    mockApi({ "/api/heinzel/session": { ...snapshot, state: "paused" } });
    renderPage(<HeinzelPage />);
    expect(await screen.findByText("Paused", { selector: "h1 + p" })).toBeInTheDocument();
  });

  it("keeps the page, and a name half typed in it, while the Heinzel cannot be read", async () => {
    let there = true;
    mockApi({
      "/api/heinzel/session": () => (there ? snapshot : { status: 503, body: { error: "away" } }),
      "/api/heinzel/sessions": sessions,
    });
    const { client } = renderPage(<HeinzelPage />);
    const name = await screen.findByRole("textbox", { name: "Name" });
    await userEvent.type(name, " half writ");
    there = false;
    const read = ["heinzel", "session", sessionId];
    await act(async () => client.refetchQueries({ queryKey: read }));
    await waitFor(() => expect(client.getQueryState(read)?.status).toBe("error"));
    expect(screen.getByRole("textbox", { name: "Name" })).toBe(name);
    expect(name).toHaveValue("Helmi half writ");
  });

  it("says when the Heinzel cannot be loaded", async () => {
    mockApi({ "/api/heinzel/session": { status: 404, body: { error: "unknown" } } });
    renderPage(<HeinzelPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent("This Heinzel could not be loaded.");
  });

  it("asks nothing for an address that is not a Heinzel", () => {
    const { calls } = mockApi({});
    renderPage(<HeinzelPage />, "/heinzel/not-a-heinzel");
    expect(screen.getByRole("alert")).toHaveTextContent("This Heinzel could not be loaded.");
    expect(calls).toHaveLength(0);
  });

  it("refuses a snapshot of another Heinzel", async () => {
    mockApi({ "/api/heinzel/session": { ...snapshot, session_id: "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW" } });
    renderPage(<HeinzelPage />);
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });

  it("says Retired for a retired Heinzel and keeps only its records", async () => {
    mockApi({
      "/api/heinzel/session": { ...snapshot, state: "retired" },
      "/api/heinzel/sessions": {
        sessions: [{ ...sessions.sessions[0], state: "retired", activity: "waiting_for_you", waiting_count: 1 }],
      },
      "/api/heinzel/personal-artifacts": { session_id: sessionId, artifacts: [] },
    });
    renderPage(<HeinzelPage />);
    await screen.findByRole("heading", { level: 1 });
    await waitFor(() => expect(screen.getByText(/./, { selector: "h1 + p" })).toHaveTextContent("Retired"));
    expect(screen.getByRole("region", { name: "Records" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Older records" })).not.toBeInTheDocument();
    expect(screen.queryByText("Scheduled Heinzel terms")).not.toBeInTheDocument();
  });
});
